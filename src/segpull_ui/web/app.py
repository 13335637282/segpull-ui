"""FastAPI application serving the segpull web UI and its JSON/SSE API."""

from __future__ import annotations

import argparse
import asyncio
import json
import queue
from pathlib import Path
from typing import Any, AsyncIterator, Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import segpull

from .. import __version__
from ..service import DownloadService, Job
from ..store import JobStore

STATIC_DIR = Path(__file__).with_name("static")
SSE_HEARTBEAT_SECONDS = 15.0


class JobCreate(BaseModel):
    """Validated request body for creating a download job."""

    url: str
    dest: str | None = None
    dest_is_dir: bool = True
    threads: int | None = Field(default=None, ge=1, le=64)
    thread_mode: Literal["fixed", "dynamic"] | None = None
    min_threads: int | None = Field(default=None, ge=1, le=64)
    max_threads: int | None = Field(default=None, ge=1, le=64)
    chunk_size: str | int | None = None
    rate_limit: str | int | None = None
    expected_hash: str | None = None
    max_retries: int | None = Field(default=None, ge=0, le=20)
    retry_limit_per_minute: int | None = Field(default=None, ge=0, le=600)
    timeout_ms: int | None = Field(default=None, ge=100, le=120_000)
    stall_timeout_ms: int | None = Field(default=None, ge=0, le=600_000)
    refresh_timeout_ms: int | None = Field(default=None, ge=0, le=600_000)
    low_speed_limit: str | int | None = None
    low_speed_time: float | None = Field(default=None, gt=0, le=3600)
    proxy: str | None = None
    headers: dict[str, str] | None = None
    reassign_at: float | None = Field(default=None, ge=0.0, le=1.0)
    plugin_strategy: str | None = None
    plugin_scheduler: str | None = None
    overwrite: bool | None = None
    verify: bool | None = None
    verify_tls: bool | None = None


def _job_payload(job: Job) -> dict[str, Any]:
    """
    Return a job snapshot for API responses.

    Args:
        job (Job): 下载任务对象。English: download job object.
    """
    return job.to_dict()


def _sse(event: str, data: dict[str, Any]) -> str:
    """
    Format one Server-Sent Events frame.

    Args:
        event (str): 事件对象。English: event object.
        data (dict[str, Any]): 配置字段字典。English: mapping of configuration fields.
    """
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n"


def create_app(service: DownloadService | None = None) -> FastAPI:
    """
    Build the application, optionally around an existing service.

    Args:
        service (DownloadService | None, optional): 下载服务实例。English: download service instance. 默认：``None``；default: ``None``.
    """
    app = FastAPI(title="segpull UI", version=__version__)
    app.state.service = service or DownloadService()

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Response:
        """
        Attach conservative browser security headers to every response.

        Args:
            request (Request): 当前请求。English: current request.
            call_next (Any): 下游处理函数。English: downstream handler.

        Returns:
            Response: 带安全响应头的响应。English: response with security headers.
        """
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=()",
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'none'; "
            "form-action 'self'",
        )
        return response

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        """Serve the single-page frontend."""
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        """Expose versions and the active downloader backend."""
        return {
            "status": "ok",
            "ui_version": __version__,
            "segpull_version": segpull.__version__,
            "backend": segpull.backend_name,
            "native": bool(segpull.HAS_NATIVE),
            "backend_info": segpull.backend_info(),
        }

    @app.get("/api/plugins")
    async def plugins() -> dict[str, Any]:
        """Return loaded extension points and panel descriptors."""
        return app.state.service.plugins.as_dict()

    @app.get("/api/jobs")
    async def list_jobs() -> dict[str, Any]:
        """Return all jobs and status counters."""
        current = app.state.service
        return {"jobs": current.snapshot(), "stats": current.stats()}

    @app.post("/api/jobs", status_code=201)
    async def create_job(body: JobCreate) -> dict[str, Any]:
        """
        Queue one HTTP(S) download.

        Args:
            body (JobCreate): 请求体对象。English: request body object.
        """
        options = body.model_dump(exclude_none=True)
        url = options.pop("url")
        dest = options.pop("dest", None)
        dest_is_dir = bool(options.pop("dest_is_dir", True))
        try:
            job = app.state.service.add_job(
                url, dest=dest, dest_is_dir=dest_is_dir, **options
            )
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"job": _job_payload(job)}

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str) -> dict[str, Any]:
        """
        Return one job.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        payload = app.state.service.job(job_id)
        if payload is None:
            raise HTTPException(status_code=404, detail="job not found")
        return {"job": payload}

    @app.get("/api/jobs/{job_id}/detail")
    async def job_detail(job_id: str) -> dict[str, Any]:
        """
        Return per-segment detail, redirects and retry counters.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        detail = app.state.service.detail(job_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="job not found or has no detail yet")
        return {"detail": detail}

    @app.post("/api/jobs/{job_id}/reassign")
    async def reassign_job(job_id: str) -> dict[str, Any]:
        """
        Manually redistribute a running job's remaining segments.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        if not app.state.service.reassign(job_id):
            raise HTTPException(status_code=409, detail="job is not running")
        return {"ok": True}

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str) -> dict[str, Any]:
        """
        Request cancellation.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        if not app.state.service.cancel(job_id):
            raise HTTPException(status_code=404, detail="job not found or finished")
        return {"ok": True}

    @app.post("/api/jobs/{job_id}/retry")
    async def retry_job(job_id: str) -> dict[str, Any]:
        """
        Requeue a finished job with the same options.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        job = app.state.service.retry(job_id)
        if job is None:
            raise HTTPException(status_code=409, detail="job is missing or still running")
        return {"job": _job_payload(job)}

    @app.delete("/api/jobs/{job_id}")
    async def remove_job(job_id: str) -> dict[str, Any]:
        """
        Remove a finished job from the UI state.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        if not app.state.service.remove(job_id):
            raise HTTPException(status_code=409, detail="job is missing or still running")
        return {"ok": True}

    @app.get("/api/events")
    async def events(request: Request) -> StreamingResponse:
        """
        Stream job updates as Server-Sent Events.

        Args:
            request (Request): HTTP 请求对象。English: HTTP request object.
        """
        current = app.state.service
        subscriber = current.events.subscribe()

        async def stream() -> AsyncIterator[str]:
            """Yield snapshots and live events until the client disconnects."""
            try:
                yield _sse(
                    "snapshot",
                    {"jobs": current.snapshot(), "stats": current.stats()},
                )
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event: dict[str, Any] = await asyncio.to_thread(
                            subscriber.get, True, SSE_HEARTBEAT_SECONDS
                        )
                    except queue.Empty:
                        yield ": keep-alive\n\n"
                        continue
                    yield _sse(str(event.get("type", "message")), event)
            finally:
                current.events.unsubscribe(subscriber)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return app


app = create_app()


def main() -> None:
    """Run the web UI with uvicorn."""
    parser = argparse.ArgumentParser(description="segpull Web UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()

    import uvicorn

    global app
    app = create_app(DownloadService(concurrency=args.concurrency, store=JobStore()))
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        print(
            "warning: the Web UI has no authentication; bind to 127.0.0.1 unless you trust the network",
            flush=True,
        )
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()

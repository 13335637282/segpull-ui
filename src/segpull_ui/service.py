"""Job queue and download orchestration shared by the web and Qt frontends."""

from __future__ import annotations

import os
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from segpull import (
    DownloadCancelled,
    DownloadConfig,
    Downloader,
    DownloadResult,
    PluginRegistry,
    ProgressInfo,
    ThreadProgressSnapshot,
    load_plugins,
)

from .events import EventBus
from .store import JobStore


class JobStatus(str, Enum):
    """Lifecycle states exposed to the frontends."""

    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def terminal(self) -> bool:
        """Return whether no more progress will arrive for this state."""
        return self in {
            JobStatus.COMPLETED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
        }


@dataclass
class Job:
    """One URL download and all state the UI needs to render it."""

    id: str
    url: str
    dest: Path | None
    config: DownloadConfig
    dest_is_dir: bool = False
    options: dict[str, Any] = field(default_factory=dict)
    status: JobStatus = JobStatus.QUEUED
    progress: ProgressInfo | None = None
    threads: ThreadProgressSnapshot | None = None
    result: DownloadResult | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    downloader: Downloader | None = field(default=None, repr=False)
    detail: dict[str, Any] | None = None
    reassignments: int = 0
    revision: int = 0

    @property
    def terminal(self) -> bool:
        """Return whether this job has finished in a terminal state."""
        return self.status.terminal

    def to_dict(self) -> dict[str, Any]:
        """Serialise the job for JSON, SSE and the Qt table."""
        result = None
        if self.result is not None:
            result = {
                "path": str(self.result.path) if self.result.path else None,
                "size": self.result.size,
                "elapsed": self.result.elapsed,
                "retries": self.result.retries,
                "skipped": self.result.skipped,
                "checksum": self.result.checksum,
                "hash_type": self.result.hash_type,
                "threads": self.result.threads,
                "success": self.result.success,
                "final_url": self.result.final_url,
                "redirects": list(self.result.redirects),
            }
        return {
            "id": self.id,
            "url": self.url,
            "dest": str(self.dest) if self.dest else None,
            "dest_is_dir": self.dest_is_dir,
            "status": self.status.value,
            "progress": self.progress.as_dict() if self.progress else None,
            "threads": self.threads.as_dict() if self.threads else None,
            "detail": self.detail,
            "reassignments": self.reassignments,
            "result": result,
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "revision": self.revision,
        }


class DownloadService:
    """Queue downloads and expose consistent, thread-safe snapshots.

    ``DownloadService`` deliberately owns one :class:`segpull.Downloader` per
    job instead of using :class:`segpull.DownloadManager`, because the latter
    does not expose per-job worker snapshots.  File-level concurrency is
    controlled by ``concurrency`` and each file still uses the core's own
    thread pool.
    """

    def __init__(
        self,
        config: DownloadConfig | None = None,
        concurrency: int = 3,
        *,
        events: EventBus | None = None,
        plugins: PluginRegistry | None = None,
        store: JobStore | None = None,
    ) -> None:
        """
        Create a service with an optional base config and batch width.

        Args:
            config (DownloadConfig | None, optional): 下载配置对象。English: download configuration object. 默认：``None``；default: ``None``.
            concurrency (int, optional): 同时下载的文件数量。English: number of files downloaded concurrently. 默认：``3``；default: ``3``.
            events (EventBus | None, optional): 事件总线实例。English: event bus instance. 默认：``None``；default: ``None``.
            store (JobStore | None, optional): 任务状态存储；为空时仅保存在内存。English: optional persistent job store; defaults to in-memory only. 默认：``None``；default: ``None``.
            plugins (PluginRegistry | None, optional): 插件注册表；为空时自动加载。English: plugin registry; empty loads automatically. 默认：``None``；default: ``None``.
        """
        if int(concurrency) < 1:
            raise ValueError("concurrency must be >= 1")
        self.config = config or DownloadConfig.load()
        self.concurrency = int(concurrency)
        self.events = events or EventBus()
        self.plugins = plugins or load_plugins()
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._futures: dict[str, Future[None]] = {}
        self._executor = ThreadPoolExecutor(
            max_workers=self.concurrency,
            thread_name_prefix="segpull-ui",
        )
        self._closed = False
        self.store = store
        self._last_persist = 0.0
        if self.store is not None:
            self._restore_jobs()

    def _restore_jobs(self) -> None:
        """Load persisted jobs and requeue work interrupted by a restart."""
        if self.store is None:
            return
        for record in self.store.load():
            try:
                options = dict(record.get("options") or {})
                config = self.config.copy(**options)
                status = JobStatus(str(record.get("status", "queued")))
                if not status.terminal:
                    status = JobStatus.QUEUED
                dest_text = record.get("dest")
                job = Job(
                    id=str(record["id"]),
                    url=str(record["url"]),
                    dest=Path(dest_text).expanduser() if dest_text else None,
                    config=config,
                    dest_is_dir=bool(record.get("dest_is_dir", False)),
                    options=options,
                    status=status,
                    error=record.get("error"),
                    created_at=float(record.get("created_at") or time.time()),
                    started_at=record.get("started_at"),
                    finished_at=record.get("finished_at"),
                )
                saved_result = record.get("result")
                if isinstance(saved_result, dict):
                    job.result = DownloadResult(
                        url=job.url,
                        path=Path(saved_result["path"]) if saved_result.get("path") else None,
                        size=int(saved_result.get("size") or 0),
                        elapsed=float(saved_result.get("elapsed") or 0.0),
                        retries=int(saved_result.get("retries") or 0),
                        skipped=bool(saved_result.get("skipped")),
                        checksum=saved_result.get("checksum"),
                        hash_type=saved_result.get("hash_type"),
                        threads=int(saved_result.get("threads") or 1),
                        final_url=str(saved_result.get("final_url") or ""),
                        redirects=tuple(saved_result.get("redirects") or ()),
                    )
                self._jobs[job.id] = job
                if not status.terminal:
                    self._futures[job.id] = self._executor.submit(self._run_job, job.id)
            except (TypeError, ValueError, KeyError, OSError):
                continue

    def _job_record(self, job: Job) -> dict[str, Any]:
        """
        Build a JSON-friendly record without live locks or downloader objects.

        Args:
            job (Job): 要序列化的任务对象。English: job object to serialise.
        """
        result: dict[str, Any] | None = None
        if job.result is not None:
            result = {
                "path": str(job.result.path) if job.result.path else None,
                "size": job.result.size,
                "elapsed": job.result.elapsed,
                "retries": job.result.retries,
                "skipped": job.result.skipped,
                "checksum": job.result.checksum,
                "hash_type": job.result.hash_type,
                "threads": job.result.threads,
                "success": job.result.success,
                "final_url": job.result.final_url,
                "redirects": list(job.result.redirects),
            }
        options = {
            key: value
            for key, value in job.options.items()
            if isinstance(value, (str, int, float, bool, type(None), list, dict))
        }
        return {
            "id": job.id,
            "url": job.url,
            "dest": str(job.dest) if job.dest else None,
            "dest_is_dir": job.dest_is_dir,
            "options": options,
            "status": job.status.value,
            "error": job.error,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
            "result": result,
        }

    def _persist(self, *, force: bool = False) -> None:
        """
        Write the queue to disk, throttled during high-frequency progress updates.

        Args:
            force (bool, optional): 是否跳过两秒节流立即写入。English: bypass the two-second throttle. 默认：``False``；default: ``False``.
        """
        if self.store is None:
            return
        now = time.time()
        if not force and now - self._last_persist < 2.0:
            return
        with self._lock:
            records = [self._job_record(job) for job in self._jobs.values()]
            self._last_persist = now
        try:
            self.store.save(records)
        except OSError:
            pass

    def add_job(
        self,
        url: str,
        *,
        dest: str | Path | None = None,
        dest_is_dir: bool = False,
        **overrides: Any,
    ) -> Job:
        """
        Create, enqueue and return a download job.

        ``overrides`` are applied to a copy of the service's base config, so a
        caller can set ``threads``, ``thread_mode``, ``chunk_size``,
        ``rate_limit``, ``expected_hash`` or ``verify_tls`` per download without
        mutating the shared config.

        Args:
            url (str): 下载地址。English: download URL.
            dest (str | Path | None, optional): 目标文件或目录；为空时使用默认目录。English: destination file or directory; defaults to the configured directory. 默认：``None``；default: ``None``.
            dest_is_dir (bool, optional): 是否把 dest 当作目录（即使目录尚不存在）。English: whether dest is a directory even when it does not exist yet. 默认：``False``；default: ``False``.
            **overrides (Any, optional): 覆盖 DownloadConfig 字段的额外参数。English: extra DownloadConfig field overrides. 默认：空字典；default: empty mapping.
        """
        url = str(url).strip()
        if not url.startswith(("http://", "https://")):
            raise ValueError("only http:// and https:// URLs are supported")
        if self._closed:
            raise RuntimeError("download service is shut down")

        strategy = str(overrides.pop("plugin_strategy", "") or "")
        scheduler = str(overrides.pop("plugin_scheduler", "") or "")
        try:
            config = self.config.copy(**overrides)
            config = self.plugins.apply_to(config, strategy=strategy, scheduler=scheduler)
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError(f"invalid download option: {exc}") from exc

        cancel_event = threading.Event()
        config = config.copy(cancel_event=cancel_event)
        job = Job(
            id=uuid.uuid4().hex[:12],
            url=url,
            dest=Path(dest).expanduser() if dest else None,
            config=config,
            dest_is_dir=bool(dest_is_dir),
            options=dict(overrides),
            cancel_event=cancel_event,
        )
        with self._lock:
            self._jobs[job.id] = job
            self._futures[job.id] = self._executor.submit(self._run_job, job.id)
        self._publish("job.created", job)
        self._persist(force=True)
        return job

    def add_jobs(
        self,
        urls: list[str],
        *,
        dest: str | Path | None = None,
        dest_is_dir: bool = False,
        **overrides: Any,
    ) -> list[Job]:
        """
        Add several URLs to the queue and return their jobs in input order.

        Args:
            urls (list[str]): 下载地址列表。English: list of download URLs.
            dest (str | Path | None, optional): 目标文件或目录；为空时使用默认目录。English: destination file or directory; defaults to the configured directory. 默认：``None``；default: ``None``.
            dest_is_dir (bool, optional): 是否把 dest 当作目录。English: whether dest is a directory. 默认：``False``；default: ``False``.
            **overrides (Any, optional): 覆盖 DownloadConfig 字段的额外参数。English: extra DownloadConfig field overrides. 默认：空字典；default: empty mapping.
        """
        return [
            self.add_job(url, dest=dest, dest_is_dir=dest_is_dir, **overrides)
            for url in urls
        ]

    def snapshot(self) -> list[dict[str, Any]]:
        """Return every job as JSON-friendly data, oldest first."""
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda job: job.created_at)
            return [job.to_dict() for job in jobs]

    def job(self, job_id: str) -> dict[str, Any] | None:
        """
        Return one job snapshot, or ``None`` when it no longer exists.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_dict() if job else None

    def cancel(self, job_id: str) -> bool:
        """
        Request cancellation of a queued or running job.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.terminal:
                return False
            job.cancel_event.set()
            future = self._futures.get(job_id)
            if job.status is JobStatus.QUEUED and future is not None and future.cancel():
                job.status = JobStatus.CANCELLED
                job.finished_at = time.time()
                job.revision += 1
            elif job.status is JobStatus.QUEUED:
                job.status = JobStatus.CANCELLING
                job.revision += 1
            elif job.status is JobStatus.RUNNING:
                job.status = JobStatus.CANCELLING
                job.revision += 1
        self._publish("job.updated", job)
        self._persist(force=True)
        return True

    def detail(self, job_id: str) -> dict[str, Any] | None:
        """
        Return the active download detail (segments, redirects, retries).

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            downloader = job.downloader if job is not None else None
            stored = job.detail if job is not None else None
        if downloader is None:
            return stored
        try:
            return downloader.detail()
        except Exception:  # noqa: BLE001 - telemetry must not break the request
            return None

    def reassign(self, job_id: str) -> bool:
        """
        Manually ask a running job to redistribute its remaining segments.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            downloader = job.downloader if job is not None else None
        return bool(downloader is not None and downloader.reassign())

    def retry(self, job_id: str) -> Job | None:
        """
        Create a new job with the same URL, destination and options.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        with self._lock:
            old = self._jobs.get(job_id)
            if old is None or not old.terminal:
                return None
            options = dict(old.options)
            dest = old.dest
            url = old.url
        return self.add_job(url, dest=dest, **options)

    def remove(self, job_id: str) -> bool:
        """
        Remove a terminal job from the UI state.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or not job.terminal:
                return False
            self._jobs.pop(job_id, None)
            self._futures.pop(job_id, None)
        self.events.publish({"type": "job.removed", "id": job_id})
        self._persist(force=True)
        return True

    def stats(self) -> dict[str, int]:
        """Return counts grouped by job status."""
        counts = {status.value: 0 for status in JobStatus}
        with self._lock:
            for job in self._jobs.values():
                counts[job.status.value] += 1
        counts["total"] = sum(counts.values())
        return counts

    def shutdown(self, *, cancel: bool = True, wait: bool = True) -> None:
        """
        Stop accepting jobs, cancel work and join the executor.

        Args:
            cancel (bool, optional): 是否取消正在运行的任务。English: whether to cancel running jobs. 默认：``True``；default: ``True``.
            wait (bool, optional): 是否等待后台任务结束。English: whether to wait for background work. 默认：``True``；default: ``True``.
        """
        with self._lock:
            if self._closed:
                return
            self._closed = True
            jobs = list(self._jobs.values())
        if cancel:
            for job in jobs:
                job.cancel_event.set()
        self._executor.shutdown(wait=wait, cancel_futures=True)
        self._persist(force=True)

    def _run_job(self, job_id: str) -> None:
        """
        Execute one job on the service's file-level executor.

        Args:
            job_id (str): 任务 ID。English: job identifier.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            if job.cancel_event.is_set():
                job.status = JobStatus.CANCELLED
                job.finished_at = time.time()
                job.revision += 1
                cancelled_before_start = True
            else:
                job.status = JobStatus.RUNNING
                job.started_at = time.time()
                job.revision += 1
                cancelled_before_start = False
        self._publish("job.updated", job)
        if cancelled_before_start:
            return
        with self._lock:
            if job.cancel_event.is_set():
                job.status = JobStatus.CANCELLED
                job.finished_at = time.time()
                job.revision += 1
                cancelled_before_start = True
        if cancelled_before_start:
            self._publish("job.updated", job)
            return

        downloader = Downloader(job.config)
        with self._lock:
            if job_id in self._jobs:
                job.downloader = downloader
        monitor_stop = threading.Event()

        def monitor() -> None:
            """Publish periodic per-worker progress while the download runs."""
            while not monitor_stop.wait(0.5):
                try:
                    snapshot = downloader.thread_progress()
                except Exception:  # noqa: BLE001 - telemetry must not break a download
                    continue
                with self._lock:
                    if job_id not in self._jobs:
                        return
                    job.threads = snapshot
                    job.detail = snapshot.as_dict()
                    job.reassignments = snapshot.reassignments
                    job.revision += 1
                self._publish("job.threads", job)

        monitor_thread = threading.Thread(
            target=monitor,
            name=f"segpull-ui-monitor-{job_id}",
            daemon=True,
        )
        monitor_thread.start()
        try:
            dest: str | Path | None = job.dest
            if dest is not None and job.dest_is_dir:
                dest = Path(dest)
                dest.mkdir(parents=True, exist_ok=True)
                dest = os.fspath(dest).rstrip("/\\") + os.sep
            result = downloader.download(
                job.url,
                dest,
                progress=lambda info: self._on_progress(job_id, info),
            )
            with self._lock:
                job.result = result
                job.status = (
                    JobStatus.COMPLETED if result.success else JobStatus.FAILED
                )
                if not result.success and result.error is not None:
                    job.error = str(result.error)
        except DownloadCancelled as exc:
            with self._lock:
                job.status = JobStatus.CANCELLED
                job.error = str(exc) or "cancelled"
        except Exception as exc:  # noqa: BLE001 - surfaced in the UI
            with self._lock:
                job.status = JobStatus.FAILED
                job.error = str(exc)
        finally:
            monitor_stop.set()
            monitor_thread.join(timeout=2.0)
            try:
                final_threads = downloader.thread_progress()
                final_detail = downloader.detail()
            except Exception:  # noqa: BLE001 - optional final telemetry
                final_threads = None
                final_detail = None
            with self._lock:
                if final_threads is not None:
                    job.threads = final_threads
                if final_detail is not None:
                    job.detail = final_detail
                job.reassignments = final_threads.reassignments if final_threads else job.reassignments
                job.downloader = None
                job.finished_at = time.time()
                job.revision += 1
            self._publish("job.updated", job)
            self._persist(force=True)

    def _on_progress(self, job_id: str, info: ProgressInfo) -> None:
        """
        Store a core progress callback update and notify subscribers.

        Args:
            job_id (str): 任务 ID。English: job identifier.
            info (ProgressInfo): 进度信息对象。English: progress information object.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.progress = info
            job.revision += 1
        self._publish("job.progress", job)
        self._persist()

    def _publish(self, event_type: str, job: Job) -> None:
        """
        Publish a job snapshot without holding the service lock.

        Args:
            event_type (str): 事件类型。English: event type.
            job (Job): 下载任务对象。English: download job object.
        """
        with self._lock:
            payload = job.to_dict()
        self.events.publish({"type": event_type, "job": payload})

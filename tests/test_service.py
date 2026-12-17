"""Tests for the shared download service."""

from __future__ import annotations

import os
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from segpull import DownloadCancelled, DownloadConfig, DownloadResult, ProgressInfo
from segpull.progress import ThreadProgressSnapshot

from segpull_ui.events import EventBus
from segpull_ui.service import DownloadService, JobStatus


class FakeDownloader:
    """A fast downloader double that does not touch the network."""

    instances: list[FakeDownloader] = []
    destinations: list[str] = []

    def __init__(self, config: DownloadConfig) -> None:
        """Store the config so tests can inspect per-job overrides."""
        self.config = config
        self.started = False
        type(self).instances.append(self)

    def thread_progress(self) -> ThreadProgressSnapshot:
        """Return a stable fake worker snapshot."""
        return ThreadProgressSnapshot(
            url="https://example.test/file.bin",
            filename="file.bin",
            status="running" if self.started else "idle",
            downloaded=50,
            total=100,
            threads=[],
        )

    def detail(self) -> dict:
        """Return a stable detail payload for the API tests."""
        return {
            "segments": [{"index": 0, "percent": 100.0, "retries": 0, "status": "done"}],
            "redirects": [],
            "final_url": "https://example.test/file.bin",
            "retries": 0,
            "reassignments": 0,
        }

    def reassign(self) -> bool:
        """Pretend a running fake accepted a reassignment request."""
        return self.started

    def download(
        self,
        url: str,
        dest: Path | None = None,
        *,
        progress: object = None,
    ) -> DownloadResult:
        """Emit progress and complete immediately."""
        self.started = True
        type(self).destinations.append(str(dest) if dest is not None else "")
        if callable(progress):
            progress(
                ProgressInfo(
                    url=url,
                    filename="file.bin",
                    status="running",
                    downloaded=50,
                    total=100,
                    speed=1024.0,
                    eta=0.1,
                    threads=2,
                )
            )
        return DownloadResult(
            url=url,
            path=Path(dest) if dest else Path("file.bin"),
            size=100,
            elapsed=0.01,
        )


class CancellableDownloader(FakeDownloader):
    """A downloader that blocks until the service signals cancellation."""

    started_event = threading.Event()

    def download(
        self,
        url: str,
        dest: Path | None = None,
        *,
        progress: object = None,
    ) -> DownloadResult:
        """Wait for cancellation, then raise the core cancellation error."""
        self.started = True
        type(self).started_event.set()
        if self.config.cancel_event is not None:
            self.config.cancel_event.wait(5.0)
        raise DownloadCancelled("cancelled by test")


def wait_for(
    service: DownloadService,
    predicate: object,
    timeout: float = 5.0,
) -> list[dict]:
    """Poll snapshots until ``predicate(jobs)`` is true."""
    deadline = time.time() + timeout
    last: list[dict] = []
    while time.time() < deadline:
        last = service.snapshot()
        if callable(predicate) and predicate(last):
            return last
        time.sleep(0.01)
    raise AssertionError(f"condition not met in {timeout}s: {last}")


class TestEventBus(unittest.TestCase):
    """Validate the SSE fan-out primitive."""

    def test_publish_and_unsubscribe(self) -> None:
        """Every subscriber receives an event until it unsubscribes."""
        bus = EventBus(max_queue=2)
        first = bus.subscribe()
        second = bus.subscribe()
        bus.publish({"type": "hello"})
        self.assertEqual(first.get_nowait()["type"], "hello")
        self.assertEqual(second.get_nowait()["type"], "hello")
        bus.unsubscribe(first)
        bus.publish({"type": "second"})
        self.assertTrue(first.empty())
        self.assertEqual(second.get_nowait()["type"], "second")


class TestDownloadService(unittest.TestCase):
    """Exercise job lifecycle, options and cancellation."""

    def setUp(self) -> None:
        """Create a service around the fake downloader."""
        FakeDownloader.instances = []
        CancellableDownloader.started_event.clear()
        self.patch = mock.patch("segpull_ui.service.Downloader", FakeDownloader)
        self.patch.start()
        self.tmp = TemporaryDirectory()
        self.service = DownloadService(
            DownloadConfig(threads=2, chunk_size=1024),
            concurrency=2,
        )

    def tearDown(self) -> None:
        """Stop workers and clean temporary files."""
        self.service.shutdown()
        self.patch.stop()
        self.tmp.cleanup()

    def test_add_job_completes_and_records_options(self) -> None:
        """A submitted job reaches COMPLETED with its result and progress."""
        dest = Path(self.tmp.name) / "file.bin"
        job = self.service.add_job(
            "https://example.test/file.bin",
            dest=dest,
            threads=4,
            rate_limit="1M",
        )
        jobs = wait_for(self.service, lambda rows: rows[0]["status"] == "completed")
        payload = jobs[0]
        self.assertEqual(payload["id"], job.id)
        self.assertEqual(payload["result"]["size"], 100)
        self.assertEqual(payload["progress"]["downloaded"], 50)
        self.assertEqual(payload["status"], "completed")
        self.assertEqual(FakeDownloader.instances[-1].config.threads, 4)
        self.assertIsNotNone(FakeDownloader.instances[-1].config.rate_limit)

    def test_dest_is_dir_passes_trailing_separator(self) -> None:
        dest = Path(self.tmp.name) / "new-output"
        self.service.add_job(
            "https://example.test/file.bin",
            dest=dest,
            dest_is_dir=True,
        )
        wait_for(self.service, lambda rows: rows[0]["status"] == "completed")
        self.assertTrue(FakeDownloader.destinations[-1].endswith(os.sep))

    def test_verify_tls_override(self) -> None:
        """TLS certificate verification can be disabled per job."""
        job = self.service.add_job(
            "https://example.test/self-signed.bin",
            verify_tls=False,
        )
        wait_for(
            self.service,
            lambda rows: rows[0]["id"] == job.id and rows[0]["status"] == "completed",
        )
        self.assertFalse(FakeDownloader.instances[-1].config.verify_tls)

    def test_detail_and_reassign_surface(self) -> None:
        """Completed jobs keep detail; a finished job cannot be reassigned."""
        job = self.service.add_job("https://example.test/file.bin")
        wait_for(self.service, lambda rows: rows[0]["status"] == "completed")
        detail = self.service.detail(job.id)
        self.assertIsNotNone(detail)
        assert detail is not None
        self.assertEqual(detail["segments"][0]["status"], "done")
        self.assertFalse(self.service.reassign(job.id))

    def test_dynamic_thread_bounds_are_passed_through(self) -> None:
        """UI min/max thread settings reach the core config."""
        self.service.add_job(
            "https://example.test/file.bin",
            thread_mode="dynamic",
            min_threads=2,
            max_threads=9,
        )
        wait_for(self.service, lambda rows: rows[0]["status"] == "completed")
        config = FakeDownloader.instances[-1].config
        self.assertEqual((config.thread_mode, config.min_threads, config.max_threads), ("dynamic", 2, 9))

    def test_invalid_url_is_rejected(self) -> None:
        """Only HTTP(S) URLs are accepted."""
        with self.assertRaises(ValueError):
            self.service.add_job("file:///etc/passwd")

    def test_invalid_option_is_rejected(self) -> None:
        """Unknown or invalid config overrides fail at submission."""
        with self.assertRaises(ValueError):
            self.service.add_job("https://example.test/x", threads=0)

    def test_batch_add(self) -> None:
        """add_jobs preserves input order."""
        jobs = self.service.add_jobs(
            ["https://example.test/a", "https://example.test/b"],
            dest=self.tmp.name,
        )
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].url, "https://example.test/a")
        self.assertEqual(jobs[1].url, "https://example.test/b")

    def test_cancel_running_job(self) -> None:
        """Cancellation reaches the downloader and yields CANCELLED."""
        with mock.patch("segpull_ui.service.Downloader", CancellableDownloader):
            service = DownloadService(DownloadConfig(), concurrency=1)
            try:
                job = service.add_job("https://example.test/slow", dest=self.tmp.name)
                self.assertTrue(CancellableDownloader.started_event.wait(3.0))
                self.assertTrue(service.cancel(job.id))
                rows = wait_for(service, lambda items: items[0]["status"] == "cancelled")
                self.assertEqual(rows[0]["status"], "cancelled")
            finally:
                service.shutdown()

    def test_retry_creates_new_job(self) -> None:
        """Retry clones URL/destination/options into a fresh job."""
        job = self.service.add_job("https://example.test/file.bin", threads=3)
        wait_for(self.service, lambda rows: rows[0]["status"] == "completed")
        retried = self.service.retry(job.id)
        self.assertIsNotNone(retried)
        assert retried is not None
        self.assertNotEqual(retried.id, job.id)
        rows = wait_for(self.service, lambda items: len(items) == 2 and all(
            item["status"] == "completed" for item in items
        ))
        self.assertEqual(len(rows), 2)
        self.assertEqual(retried.options["threads"], 3)

    def test_remove_and_stats(self) -> None:
        """Finished jobs can be removed and stats track totals."""
        job = self.service.add_job("https://example.test/file.bin")
        wait_for(self.service, lambda rows: rows[0]["status"] == "completed")
        stats = self.service.stats()
        self.assertEqual(stats["total"], 1)
        self.assertEqual(stats["completed"], 1)
        self.assertTrue(self.service.remove(job.id))
        self.assertIsNone(self.service.job(job.id))
        self.assertEqual(self.service.stats()["total"], 0)

    def test_remove_running_is_rejected(self) -> None:
        """A running/queued job cannot be removed."""
        with mock.patch("segpull_ui.service.Downloader", CancellableDownloader):
            service = DownloadService(DownloadConfig(), concurrency=1)
            try:
                job = service.add_job("https://example.test/slow")
                self.assertTrue(CancellableDownloader.started_event.wait(3.0))
                self.assertFalse(service.remove(job.id))
            finally:
                service.shutdown()

    def test_store_restores_interrupted_jobs(self) -> None:
        """A running job in the store is requeued when the service starts."""
        from segpull_ui.store import JobStore

        store_path = Path(self.tmp.name) / "jobs.json"
        JobStore(store_path).save(
            [
                {
                    "id": "restored-job",
                    "url": "https://example.test/restored.bin",
                    "dest": None,
                    "options": {"threads": 3},
                    "status": "running",
                    "error": None,
                    "created_at": time.time(),
                    "started_at": None,
                    "finished_at": None,
                    "result": None,
                }
            ]
        )
        service = DownloadService(
            DownloadConfig(threads=2),
            concurrency=1,
            store=JobStore(store_path),
        )
        try:
            rows = wait_for(
                service,
                lambda items: items and items[0]["status"] == "completed",
            )
            self.assertEqual(rows[0]["id"], "restored-job")
            self.assertEqual(FakeDownloader.instances[-1].config.threads, 3)
        finally:
            service.shutdown()

    def test_job_store_is_optional(self) -> None:
        """A service without a store still works entirely in memory."""
        self.assertIsNone(self.service.store)


if __name__ == "__main__":
    unittest.main()

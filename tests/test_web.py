"""HTTP tests for the FastAPI frontend."""

from __future__ import annotations

import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from fastapi.testclient import TestClient

from segpull import DownloadConfig
from segpull_ui.service import DownloadService
from segpull_ui.web.app import create_app

try:  # unittest discover imports test modules as top-level modules.
    from .test_service import FakeDownloader
except ImportError:  # pragma: no cover - discovery fallback
    from test_service import FakeDownloader


class TestWebAPI(unittest.TestCase):
    """Validate the JSON and HTML surface without a real network."""

    def setUp(self) -> None:
        """Build an app around the fake downloader."""
        self.patch = mock.patch("segpull_ui.service.Downloader", FakeDownloader)
        self.patch.start()
        self.tmp = TemporaryDirectory()
        self.service = DownloadService(DownloadConfig(threads=2), concurrency=1)
        self.app = create_app(self.service)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        """Close the client, service and patcher."""
        self.client.close()
        self.service.shutdown()
        self.patch.stop()
        self.tmp.cleanup()

    def _wait_completed(self, job_id: str) -> dict:
        """Poll the service until the job is finished."""
        deadline = time.time() + 5.0
        while time.time() < deadline:
            payload = self.service.job(job_id)
            if payload and payload["status"] in {"completed", "failed", "cancelled"}:
                return payload
            time.sleep(0.01)
        self.fail("job did not finish")

    def test_index_and_health(self) -> None:
        """The SPA shell and health endpoint are served."""
        index = self.client.get("/")
        self.assertEqual(index.status_code, 200)
        self.assertIn("segpull", index.text)
        self.assertEqual(index.headers["x-content-type-options"], "nosniff")
        self.assertEqual(index.headers["x-frame-options"], "DENY")
        self.assertIn("content-security-policy", index.headers)
        self.assertIn('id="job-search"', index.text)
        self.assertIn('id="retry-failed"', index.text)
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")
        self.assertIn("backend", health.json())
        self.assertIn("segpull_version", health.json())

    def test_create_validation(self) -> None:
        """Non-HTTP URLs are rejected with 400."""
        response = self.client.post("/api/jobs", json={"url": "file:///etc/passwd"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("http", response.json()["detail"])

    def test_create_list_and_get(self) -> None:
        """A created job appears in list/get and reaches completion."""
        response = self.client.post(
            "/api/jobs",
            json={
                "url": "https://example.test/file.bin",
                "dest": self.tmp.name,
                "threads": 4,
                "rate_limit": "1M",
                "retry_limit_per_minute": 7,
            },
        )
        self.assertEqual(response.status_code, 201)
        job_id = response.json()["job"]["id"]
        completed = self._wait_completed(job_id)
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["result"]["size"], 100)
        self.assertEqual(FakeDownloader.instances[-1].config.retry_limit_per_minute, 7)

        listing = self.client.get("/api/jobs")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["stats"]["total"], 1)
        one = self.client.get(f"/api/jobs/{job_id}")
        self.assertEqual(one.json()["job"]["id"], job_id)

    def test_low_speed_and_headers_reach_config(self) -> None:
        """Low-speed and request-header overrides reach the core config."""
        response = self.client.post(
            "/api/jobs",
            json={
                "url": "https://example.test/network.bin",
                "low_speed_limit": "50K",
                "low_speed_time": 4,
                "proxy": "http://127.0.0.1:9",
                "headers": {"X-Test": "yes"},
            },
        )
        self.assertEqual(response.status_code, 201)
        job_id = response.json()["job"]["id"]
        self._wait_completed(job_id)
        config = FakeDownloader.instances[-1].config
        self.assertEqual(config.low_speed_limit, 50 * 1024)
        self.assertEqual(config.low_speed_time, 4.0)
        self.assertEqual(config.proxy, "http://127.0.0.1:9")
        self.assertEqual(config.headers["X-Test"], "yes")

    def test_create_with_tls_verification_disabled(self) -> None:
        """The API accepts verify_tls=false for self-signed endpoints."""
        response = self.client.post(
            "/api/jobs",
            json={
                "url": "https://example.test/self-signed.bin",
                "verify_tls": False,
            },
        )
        self.assertEqual(response.status_code, 201)
        job_id = response.json()["job"]["id"]
        completed = self._wait_completed(job_id)
        self.assertEqual(completed["status"], "completed")
        self.assertFalse(FakeDownloader.instances[-1].config.verify_tls)

    def test_retry_and_delete(self) -> None:
        """Finished jobs can be retried and removed."""
        created = self.client.post(
            "/api/jobs",
            json={"url": "https://example.test/file.bin"},
        ).json()["job"]
        self._wait_completed(created["id"])

        retried = self.client.post(f"/api/jobs/{created['id']}/retry")
        self.assertEqual(retried.status_code, 200)
        new_id = retried.json()["job"]["id"]
        self.assertNotEqual(new_id, created["id"])
        self._wait_completed(new_id)

        deleted = self.client.delete(f"/api/jobs/{created['id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get(f"/api/jobs/{created['id']}").status_code, 404)

    def test_detail_plugins_and_reassign_endpoints(self) -> None:
        """Detail, plugin catalogue and reassign endpoints are reachable."""
        created = self.client.post(
            "/api/jobs",
            json={"url": "https://example.test/file.bin"},
        ).json()["job"]
        self._wait_completed(created["id"])
        detail = self.client.get(f"/api/jobs/{created['id']}/detail")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("segments", detail.json()["detail"])
        plugins = self.client.get("/api/plugins")
        self.assertEqual(plugins.status_code, 200)
        self.assertIn("strategies", plugins.json())
        reassign = self.client.post(f"/api/jobs/{created['id']}/reassign")
        self.assertEqual(reassign.status_code, 409)

    def test_missing_job_returns_404(self) -> None:
        """Unknown job ids are reported consistently."""
        self.assertEqual(self.client.get("/api/jobs/nope").status_code, 404)
        self.assertEqual(self.client.post("/api/jobs/nope/cancel").status_code, 404)
        self.assertEqual(self.client.delete("/api/jobs/nope").status_code, 409)

    def test_static_assets(self) -> None:
        """CSS and JS are reachable through the mounted static directory."""
        css = self.client.get("/static/styles.css")
        js = self.client.get("/static/app.js")
        self.assertEqual(css.status_code, 200)
        self.assertEqual(js.status_code, 200)
        self.assertIn("--accent", css.text)
        self.assertIn("EventSource", js.text)
        self.assertIn('id="verify-tls"', self.client.get("/").text)
        self.assertIn('id="refresh-timeout-ms"', self.client.get("/").text)
        self.assertIn('id="plugin-panels"', self.client.get("/").text)
        self.assertIn("verify_tls", js.text)
        self.assertIn("renderPluginPanels", js.text)
        self.assertIn("matchesFilter", js.text)
        self.assertIn("retryAllFailed", js.text)
        self.assertIn('addEventListener("drop"', js.text)


class TestStaticPaths(unittest.TestCase):
    """Keep the static directory layout stable for packaging."""

    def test_static_directory_exists(self) -> None:
        """index.html lives next to app.py."""
        static = Path(__file__).parents[1] / "src" / "segpull_ui" / "web" / "static"
        self.assertTrue((static / "index.html").is_file())
        self.assertTrue((static / "app.js").is_file())
        self.assertTrue((static / "styles.css").is_file())


if __name__ == "__main__":
    unittest.main()

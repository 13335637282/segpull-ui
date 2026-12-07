"""Small, dependency-free JSON store for the UI job queue.

The store is deliberately separate from :mod:`segpull_ui.service` so the
service can run in memory for tests while the web and Qt frontends opt into
persistence.  Records contain only JSON-friendly values: live downloader
objects, events and locks are rebuilt when the service starts.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any


def default_state_path() -> Path:
    """Return the per-user state file used by the desktop and web UIs."""
    override = os.environ.get("SEGPULL_UI_STATE")
    if override:
        return Path(override).expanduser()
    base = Path(os.environ.get("APPDATA", Path.home())) / "segpull-ui"
    return base / "jobs.json"


class JobStore:
    """Persist job records atomically as a versioned JSON document."""

    VERSION = 1

    def __init__(self, path: str | Path | None = None) -> None:
        """
        Create a store bound to one JSON file.

        Args:
            path (str | Path | None, optional): 状态文件路径；为空时使用用户目录。English: state file path; defaults to the per-user location. 默认：``None``；default: ``None``.
        """
        self.path = Path(path).expanduser() if path else default_state_path()
        self._lock = threading.Lock()

    def load(self) -> list[dict[str, Any]]:
        """Return saved job records, or an empty list when the file is absent/corrupt."""
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(raw, dict) or raw.get("version") != self.VERSION:
            return []
        jobs = raw.get("jobs")
        if not isinstance(jobs, list):
            return []
        return [job for job in jobs if isinstance(job, dict) and isinstance(job.get("id"), str)]

    def save(self, jobs: list[dict[str, Any]]) -> None:
        """
        Atomically replace the stored job list.

        Args:
            jobs (list[dict[str, Any]]): 要持久化的任务记录。English: JSON-friendly job records to persist.
        """
        payload = {"version": self.VERSION, "jobs": jobs}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.tmp")
        with self._lock:
            text = json.dumps(payload, ensure_ascii=False, indent=2)
            temporary.write_text(text, encoding="utf-8")
            os.replace(temporary, self.path)

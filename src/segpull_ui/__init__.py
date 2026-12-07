"""Web and Qt user interfaces for the :mod:`segpull` downloader.

The package is intentionally thin: all download behaviour lives in
``segpull``.  ``DownloadService`` adds a job queue, cancellation, retry and a
thread-safe snapshot API that both frontends consume.
"""

from __future__ import annotations

from .events import EventBus
from .service import DownloadService, Job, JobStatus
from .store import JobStore, default_state_path

__version__ = "0.2.1"

__all__ = [
    "__version__",
    "DownloadService",
    "EventBus",
    "Job",
    "JobStatus",
    "JobStore",
    "default_state_path",
]

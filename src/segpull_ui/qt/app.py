"""Console entry point for the PySide6 frontend."""

from __future__ import annotations

import argparse
import sys

from PySide6.QtWidgets import QApplication

from ..service import DownloadService
from ..store import JobStore
from .main_window import MainWindow


def main() -> None:
    """Start the desktop application."""
    parser = argparse.ArgumentParser(description="segpull Qt UI")
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("segpull")
    app.setOrganizationName("segpull")
    service = DownloadService(concurrency=max(1, args.concurrency), store=JobStore())
    window = MainWindow(service)
    window.show()
    raise SystemExit(app.exec())


if __name__ == "__main__":
    main()

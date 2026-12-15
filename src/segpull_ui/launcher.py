"""Single entry point for the packaged Web and Qt applications."""

from __future__ import annotations

import multiprocessing
import sys

from segpull_ui import __version__

USAGE = """segpull-ui - unified desktop and Web launcher

Usage:
  segpull-ui [qt] [--concurrency N]
  segpull-ui web [--host HOST] [--port PORT] [--concurrency N]
  segpull-ui --version
  segpull-ui --help

Without a subcommand the Qt desktop window is started.
Running the Web UI without a subcommand is available as:
  segpull-web
"""


def main() -> None:
    """Dispatch to the Qt window or the FastAPI Web server.

    Args:
        None.
    """
    multiprocessing.freeze_support()
    args = sys.argv[1:]
    if args and args[0] == "--version":
        print(__version__)
        return
    if not args or args[0] in {"-h", "--help"}:
        print(USAGE)
        return

    if args[0] in {"web", "qt"}:
        mode = args[0]
        rest = args[1:]
    else:
        mode = "qt"
        rest = args

    sys.argv = [sys.argv[0], *rest]
    if mode == "web":
        from segpull_ui.web.app import main as web_main

        web_main()
    else:
        from segpull_ui.qt.app import main as qt_main

        qt_main()


if __name__ == "__main__":
    main()

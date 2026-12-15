"""Tests for the unified Web/Qt launcher."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

from segpull_ui import __version__

SRC = Path(__file__).resolve().parents[1] / "src"


class LauncherTest(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(SRC), env.get("PYTHONPATH", "")) if part
        )
        return subprocess.run(
            [sys.executable, "-m", "segpull_ui.launcher", *args],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )

    def test_version(self) -> None:
        result = self._run("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), __version__)

    def test_help_lists_both_modes(self) -> None:
        result = self._run("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("segpull-ui web", result.stdout)
        self.assertIn("segpull-ui [qt]", result.stdout)

    def test_web_help_is_forwarded(self) -> None:
        result = self._run("web", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--port", result.stdout)
        self.assertIn("--concurrency", result.stdout)


if __name__ == "__main__":
    unittest.main()

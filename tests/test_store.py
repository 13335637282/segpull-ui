"""Tests for the persistent job store."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from segpull_ui.store import JobStore, default_state_path


class TestJobStore(unittest.TestCase):
    """Validate JSON persistence and corruption handling."""

    def setUp(self) -> None:
        """Create an isolated state directory."""
        self.tmp = TemporaryDirectory()
        self.path = Path(self.tmp.name) / "jobs.json"

    def tearDown(self) -> None:
        """Remove the temporary state directory."""
        self.tmp.cleanup()

    def test_roundtrip(self) -> None:
        """Records survive a save/load cycle without live objects."""
        store = JobStore(self.path)
        records = [
            {"id": "a", "url": "https://example.test/a", "status": "queued"},
            {"id": "b", "url": "https://example.test/b", "status": "completed"},
        ]
        store.save(records)
        self.assertEqual(JobStore(self.path).load(), records)

    def test_missing_and_corrupt_files_are_empty(self) -> None:
        """Missing or malformed state is treated as an empty queue."""
        self.assertEqual(JobStore(self.path).load(), [])
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(JobStore(self.path).load(), [])

    def test_environment_override(self) -> None:
        """SEGPULL_UI_STATE selects an explicit state file."""
        import os
        from unittest import mock

        target = Path(self.tmp.name) / "custom.json"
        with mock.patch.dict(os.environ, {"SEGPULL_UI_STATE": str(target)}):
            self.assertEqual(default_state_path(), target)

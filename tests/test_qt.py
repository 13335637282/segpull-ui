"""Smoke tests for the PySide6 download dialog."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:  # PySide6 is an optional dependency.
    from PySide6.QtWidgets import QApplication

    from segpull_ui.qt.main_window import AddDownloadDialog

    HAS_QT = True
except ImportError:  # pragma: no cover - depends on optional extra
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 extra is not installed")
class TestAddDownloadDialog(unittest.TestCase):
    """Validate the Qt form's option mapping."""

    app: object

    @classmethod
    def setUpClass(cls) -> None:
        """Create one offscreen application for all dialog tests."""
        cls.app = QApplication.instance() or QApplication([])

    def test_tls_verification_is_enabled_by_default(self) -> None:
        """The SSL checkbox defaults to on and maps to verify_tls."""
        dialog = AddDownloadDialog()
        try:
            values = dialog.values()
            self.assertTrue(values["options"]["verify_tls"])
            dialog.verify_tls.setChecked(False)
            values = dialog.values()
            self.assertFalse(values["options"]["verify_tls"])
            self.assertEqual(values["options"]["retry_limit_per_minute"], 30)
            dialog.retry_limit_per_minute.setValue(0)
            self.assertEqual(dialog.values()["options"]["retry_limit_per_minute"], 0)
        finally:
            dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()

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

    def test_network_options_are_mapped(self) -> None:
        """Low-speed, proxy and header fields reach the service options."""
        dialog = AddDownloadDialog()
        try:
            dialog.low_speed_limit.setText("10K")
            dialog.low_speed_time.setValue(4)
            dialog.proxy.setText("http://127.0.0.1:7890")
            dialog.headers.setPlainText('{"Authorization": "Bearer x"}')
            options = dialog.values()["options"]
            self.assertEqual(options["low_speed_limit"], "10K")
            self.assertEqual(options["low_speed_time"], 4)
            self.assertEqual(options["proxy"], "http://127.0.0.1:7890")
            self.assertEqual(options["headers"], {"Authorization": "Bearer x"})
        finally:
            dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()

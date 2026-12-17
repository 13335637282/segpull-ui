"""Main window for the PySide6 frontend."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ..service import DownloadService

STATUS_LABELS = {
    "queued": "排队中",
    "running": "下载中",
    "cancelling": "取消中",
    "completed": "已完成",
    "failed": "失败",
    "cancelled": "已取消",
}
STATUS_COLORS = {
    "queued": "#7db8ff",
    "running": "#ffb45a",
    "cancelling": "#8b97a8",
    "completed": "#6ee7a8",
    "failed": "#ff6b78",
    "cancelled": "#8b97a8",
}


def _format_bytes(value: float | int | None) -> str:
    """
    Format a byte count for the table.

    Args:
        value (float | int | None): 待解析或格式化的值。English: value to parse or format.
    """
    if not value or value <= 0:
        return "0 B"
    units = ["B", "KiB", "MiB", "GiB", "TiB"]
    size = float(value)
    index = 0
    while size >= 1024 and index < len(units) - 1:
        size /= 1024
        index += 1
    return f"{size:.1f} {units[index]}"


class AddDownloadDialog(QDialog):
    """Collect one or more URLs and per-download options."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Build the dialog.

        Args:
            parent (QWidget | None, optional): 父级 Qt 窗口。English: parent Qt widget. 默认：``None``；default: ``None``.
        """
        super().__init__(parent)
        self.setWindowTitle("新建下载")
        self.resize(560, 430)

        self.urls = QPlainTextEdit()
        self.urls.setPlaceholderText("每行一个 URL，例如：\nhttps://example.com/file.zip")
        self.dest = QLineEdit()
        self.dest.setPlaceholderText("留空使用当前目录")
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._browse)
        dest_row = QHBoxLayout()
        dest_row.addWidget(self.dest, 1)
        dest_row.addWidget(browse)

        self.threads = QSpinBox()
        self.threads.setRange(1, 64)
        self.threads.setValue(8)
        self.mode = QComboBox()
        self.mode.addItems(["fixed", "dynamic"])
        self.min_threads = QSpinBox()
        self.min_threads.setRange(1, 64)
        self.min_threads.setValue(2)
        self.max_threads = QSpinBox()
        self.max_threads.setRange(1, 64)
        self.max_threads.setValue(16)
        self.rate_limit = QLineEdit()
        self.rate_limit.setPlaceholderText("如 2M，留空不限")
        self.chunk_size = QLineEdit()
        self.chunk_size.setPlaceholderText("如 4M")
        self.max_retries = QSpinBox()
        self.max_retries.setRange(0, 20)
        self.max_retries.setValue(5)
        self.max_retries.setSpecialValueText("不限")
        self.retry_limit_per_minute = QSpinBox()
        self.retry_limit_per_minute.setRange(0, 600)
        self.retry_limit_per_minute.setValue(30)
        self.retry_limit_per_minute.setSpecialValueText("不限")
        self.retry_limit_per_minute.setToolTip("滑动 60 秒窗口内的重试次数上限；0 表示不限。")
        self.low_speed_limit = QLineEdit()
        self.low_speed_limit.setPlaceholderText("如 10K，留空关闭")
        self.low_speed_time = QSpinBox()
        self.low_speed_time.setRange(1, 3600)
        self.low_speed_time.setValue(10)
        self.low_speed_time.setSuffix(" 秒")
        self.proxy = QLineEdit()
        self.proxy.setPlaceholderText("http://127.0.0.1:7890，留空直连")
        self.headers = QPlainTextEdit()
        self.headers.setPlaceholderText('{"Authorization": "Bearer ..."}')
        self.headers.setFixedHeight(64)
        self.expected_hash = QLineEdit()
        self.expected_hash.setPlaceholderText("可选，SHA-256")
        self.verify_tls = QCheckBox("校验 SSL 证书")
        self.verify_tls.setChecked(True)
        self.verify_tls.setToolTip("关闭后接受自签名或过期证书，仅建议在可信内网使用。")

        form = QFormLayout()
        form.addRow("下载链接", self.urls)
        form.addRow("保存目录", dest_row)
        form.addRow("线程数", self.threads)
        form.addRow("线程模式", self.mode)
        form.addRow("最小线程", self.min_threads)
        form.addRow("最大线程", self.max_threads)
        form.addRow("限速", self.rate_limit)
        form.addRow("分片大小", self.chunk_size)
        form.addRow("最大重试", self.max_retries)
        form.addRow("每分钟重试", self.retry_limit_per_minute)
        form.addRow("低速阈值", self.low_speed_limit)
        form.addRow("低速持续", self.low_speed_time)
        form.addRow("代理", self.proxy)
        form.addRow("请求头", self.headers)
        form.addRow("期望哈希", self.expected_hash)
        form.addRow("SSL", self.verify_tls)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _browse(self) -> None:
        """Choose a destination directory."""
        chosen = QFileDialog.getExistingDirectory(self, "选择保存目录")
        if chosen:
            self.dest.setText(chosen)

    def _headers_value(self) -> dict[str, str]:
        """Parse request headers from the JSON textarea."""
        text = self.headers.toPlainText().strip()
        if not text:
            return {}
        try:
            value = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"请求头不是合法 JSON：{exc}") from exc
        if not isinstance(value, dict) or not all(
            isinstance(key, str) and isinstance(item, str) for key, item in value.items()
        ):
            raise ValueError("请求头必须是 JSON 对象，且键和值都是字符串")
        return value

    def _validate(self) -> None:
        """Reject empty input before closing."""
        if not self.urls.toPlainText().strip():
            QMessageBox.warning(self, "缺少链接", "请至少输入一个下载链接。")
            return
        try:
            self._headers_value()
        except ValueError as exc:
            QMessageBox.warning(self, "请求头格式错误", str(exc))
            return
        self.accept()

    def values(self) -> dict[str, Any]:
        """Return the dialog values in the service's keyword format."""
        urls = [line.strip() for line in self.urls.toPlainText().splitlines() if line.strip()]
        options: dict[str, Any] = {
            "threads": self.threads.value(),
            "thread_mode": self.mode.currentText(),
            "min_threads": self.min_threads.value(),
            "max_threads": self.max_threads.value(),
            "max_retries": self.max_retries.value(),
            "retry_limit_per_minute": self.retry_limit_per_minute.value(),
            "verify_tls": self.verify_tls.isChecked(),
        }
        if self.dest.text().strip():
            options["dest"] = self.dest.text().strip()
        if self.rate_limit.text().strip():
            options["rate_limit"] = self.rate_limit.text().strip()
        if self.chunk_size.text().strip():
            options["chunk_size"] = self.chunk_size.text().strip()
        if self.low_speed_limit.text().strip():
            options["low_speed_limit"] = self.low_speed_limit.text().strip()
            options["low_speed_time"] = self.low_speed_time.value()
        if self.proxy.text().strip():
            options["proxy"] = self.proxy.text().strip()
        headers = self._headers_value()
        if headers:
            options["headers"] = headers
        if self.expected_hash.text().strip():
            options["expected_hash"] = self.expected_hash.text().strip()
        return {"urls": urls, "options": options}


class DetailDialog(QDialog):
    """Show per-segment progress, redirects and retry counters."""

    def __init__(self, job: dict[str, Any], detail: dict[str, Any], parent: QWidget | None = None) -> None:
        """
        Build the read-only detail view.

        Args:
            job (dict[str, Any]): 下载任务对象。English: download job object.
            detail (dict[str, Any]): 任务详情字典。English: job detail mapping.
            parent (QWidget | None, optional): 父级 Qt 窗口。English: parent Qt widget. 默认：``None``；default: ``None``.
        """
        super().__init__(parent)
        self.setWindowTitle("任务详情")
        self.resize(760, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(str((job.get("progress") or {}).get("filename") or job.get("url", ""))))
        info = QLabel(
            f"状态: {STATUS_LABELS.get(str(job.get('status')), job.get('status'))}  ·  "
            f"已用: {float(detail.get('elapsed') or 0):.1f}s  ·  "
            f"重试: {detail.get('retries', 0)}  ·  "
            f"续传: {_format_bytes(detail.get('resume_bytes'))}  ·  "
            f"重分配: {detail.get('reassignments', 0)}"
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        final_url = str(detail.get("final_url") or "")
        if final_url:
            chain = QLabel("最终 URL: " + final_url + "\n重定向: " + " → ".join(detail.get("redirects") or []))
            chain.setWordWrap(True)
            layout.addWidget(chain)
        table = QTableWidget(0, 6)
        table.setHorizontalHeaderLabels(["#", "起点", "终点", "进度", "重试", "状态"])
        segments = detail.get("segments") or []
        table.setRowCount(len(segments))
        for row, segment in enumerate(segments):
            table.setItem(row, 0, QTableWidgetItem(str(int(segment.get("index", row)) + 1)))
            table.setItem(row, 1, QTableWidgetItem(_format_bytes(segment.get("start"))))
            table.setItem(row, 2, QTableWidgetItem(_format_bytes(int(segment.get("end") or 0) + 1)))
            table.setItem(row, 3, QTableWidgetItem(f"{float(segment.get('percent') or 0):.1f}%"))
            table.setItem(row, 4, QTableWidgetItem(str(segment.get("retries", 0))))
            table.setItem(row, 5, QTableWidgetItem(str(segment.get("status", ""))))
        layout.addWidget(table, 1)
        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        layout.addWidget(close)


class MainWindow(QMainWindow):
    """Display the queue and expose the common job actions."""

    columns = ["状态", "文件", "进度", "大小", "速度", "剩余", "线程", "保存位置", "错误", "已用"]

    def __init__(self, service: DownloadService) -> None:
        """
        Create the window around a shared download service.

        Args:
            service (DownloadService): 下载服务实例。English: download service instance.
        """
        super().__init__()
        self.service = service
        self.setWindowTitle("segpull UI")
        self.resize(1180, 680)
        self._build_ui()

        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def _build_ui(self) -> None:
        """Create the toolbar, table and status bar."""
        toolbar = QToolBar("任务")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        add_action = toolbar.addAction("新建下载")
        add_action.triggered.connect(self._add_download)
        self.cancel_action = toolbar.addAction("取消")
        self.cancel_action.triggered.connect(self._cancel_selected)
        self.retry_action = toolbar.addAction("重试")
        self.retry_action.triggered.connect(self._retry_selected)
        self.reassign_action = toolbar.addAction("重新分配")
        self.reassign_action.triggered.connect(self._reassign_selected)
        self.detail_action = toolbar.addAction("详情")
        self.detail_action.triggered.connect(self._show_detail)
        self.remove_action = toolbar.addAction("移除")
        self.remove_action.triggered.connect(self._remove_selected)
        open_action = toolbar.addAction("打开目录")
        open_action.triggered.connect(self._open_folder)

        self.table = QTableWidget(0, len(self.columns))
        self.table.setHorizontalHeaderLabels(self.columns)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(True)
        for index in (0, 4, 5, 6):
            self.table.setColumnWidth(index, 86)
        self.table.setColumnWidth(1, 250)
        self.table.setColumnWidth(2, 170)
        self.table.setColumnWidth(7, 260)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.addWidget(self.table)
        self.setCentralWidget(central)

        self.status_label = QLabel()
        self.statusBar().addWidget(self.status_label)

    def _add_download(self) -> None:
        """Open the add dialog and enqueue each URL."""
        dialog = AddDownloadDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        added = 0
        errors: list[str] = []
        for url in values["urls"]:
            try:
                self.service.add_job(url, dest_is_dir=True, **values["options"])
                added += 1
            except Exception as exc:  # noqa: BLE001 - shown to the user
                errors.append(f"{url}: {exc}")
        if errors:
            QMessageBox.warning(self, "部分任务未创建", "\n".join(errors[:8]))
        if added:
            self.refresh()

    def _selected_job_id(self) -> str | None:
        """Return the selected job id, if any."""
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(256) if item else None  # Qt.UserRole == 256

    def _cancel_selected(self) -> None:
        """Cancel the current job."""
        job_id = self._selected_job_id()
        if job_id:
            self.service.cancel(job_id)
            self.refresh()

    def _retry_selected(self) -> None:
        """Retry the current finished job."""
        job_id = self._selected_job_id()
        if job_id:
            self.service.retry(job_id)
            self.refresh()

    def _reassign_selected(self) -> None:
        """Manually redistribute the selected running job."""
        job_id = self._selected_job_id()
        if job_id and not self.service.reassign(job_id):
            QMessageBox.information(self, "无法重新分配", "任务未在运行，或当前不支持分片调度。")
            return
        self.refresh()

    def _show_detail(self) -> None:
        """Open the detail dialog for the selected job."""
        job_id = self._selected_job_id()
        if not job_id:
            return
        job = self.service.job(job_id)
        if not job:
            return
        detail = self.service.detail(job_id) or {}
        DetailDialog(job, detail, self).exec()

    def _remove_selected(self) -> None:
        """Remove the current finished job from the table."""
        job_id = self._selected_job_id()
        if job_id:
            self.service.remove(job_id)
            self.refresh()

    def _open_folder(self) -> None:
        """Open the destination folder of the current job."""
        job_id = self._selected_job_id()
        if not job_id:
            return
        payload = self.service.job(job_id)
        if not payload:
            return
        result = payload.get("result") or {}
        target = result.get("path") or payload.get("dest")
        if not target:
            return
        path = Path(target)
        folder = path if path.is_dir() else path.parent
        if folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        else:
            QMessageBox.information(self, "目录不存在", f"目录尚不存在：\n{folder}")

    def refresh(self) -> None:
        """Pull a snapshot from the service and rebuild the table."""
        jobs = self.service.snapshot()
        stats = self.service.stats()
        selected = self._selected_job_id()
        self.table.setRowCount(len(jobs))
        for row, job in enumerate(jobs):
            status = str(job.get("status", ""))
            status_item = QTableWidgetItem(STATUS_LABELS.get(status, status))
            status_item.setData(256, job.get("id"))
            status_item.setForeground(QColor(STATUS_COLORS.get(status, "#eef2f7")))
            self.table.setItem(row, 0, status_item)

            filename = (job.get("progress") or {}).get("filename") or Path(
                (job.get("result") or {}).get("path") or job.get("url", "")
            ).name
            self.table.setItem(row, 1, QTableWidgetItem(filename or "—"))

            progress = job.get("progress") or {}
            percent = float(progress.get("percent") or (100.0 if status == "completed" else 0.0))
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(max(0, min(100, percent))))
            bar.setFormat(f"{percent:.1f}%")
            bar.setTextVisible(True)
            self.table.setCellWidget(row, 2, bar)

            self.table.setItem(row, 3, QTableWidgetItem(_format_bytes(progress.get("total"))))
            self.table.setItem(
                row, 4, QTableWidgetItem(f"{_format_bytes(progress.get('speed'))}/s")
            )
            eta = progress.get("eta")
            self.table.setItem(row, 5, QTableWidgetItem("—" if eta is None else f"{eta:.0f}s"))
            thread_count = progress.get("threads") or job.get("result", {}).get("threads") or 0
            self.table.setItem(row, 6, QTableWidgetItem(str(thread_count)))
            result = job.get("result") or {}
            self.table.setItem(
                row,
                7,
                QTableWidgetItem(str(result.get("path") or job.get("dest") or "默认目录")),
            )
            self.table.setItem(row, 8, QTableWidgetItem(str(job.get("error") or "")))
            elapsed = float((job.get("threads") or {}).get("elapsed") or 0.0)
            self.table.setItem(row, 9, QTableWidgetItem(f"{elapsed:.0f}s" if elapsed else "—"))

            if selected and job.get("id") == selected:
                self.table.selectRow(row)

        self.status_label.setText(
            f"共 {stats.get('total', 0)} 个任务 · "
            f"进行中 {stats.get('running', 0)} · "
            f"完成 {stats.get('completed', 0)} · "
            f"失败 {stats.get('failed', 0)}"
        )

    def closeEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        """
        Stop timers and cancel work before closing.

        Args:
            event (Any): 事件对象。English: event object.
        """
        self.timer.stop()
        self.service.shutdown(cancel=True, wait=False)
        super().closeEvent(event)


def run(service: DownloadService | None = None) -> int:
    """
    Create the Qt application and show the main window.

    Args:
        service (DownloadService | None, optional): 下载服务实例。English: download service instance. 默认：``None``；default: ``None``.
    """
    app = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow(service or DownloadService())
    window.show()
    return app.exec()

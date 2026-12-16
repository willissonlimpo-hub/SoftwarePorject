"""Account dialogs and personal project management using the existing glass UI."""

import json
from functools import wraps
from pathlib import Path

from PIL import ImageFilter
from PyQt5.QtCore import QRectF, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLayout,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from PyQt5.QtWidgets import QTableWidgetItem as TableWidgetItem
from qfluentwidgets import (
    ComboBox,
    FluentIcon,
    InfoBar,
    LineEdit,
    MessageBox,
    MessageBoxBase,
    PasswordLineEdit,
    PrimaryPushButton,
    PushButton,
    TableWidget,
    isDarkTheme,
)

from videocaptioner.config import RESOURCE_PATH
from videocaptioner.core.data.common import DataError
from videocaptioner.core.data.session import current_user
from videocaptioner.core.utils.video_files import (
    validate_video_file,
    video_file_dialog_filter,
)
from videocaptioner.ui.common.atrium_material import (
    backdrop_image,
    continuous_rect,
    to_pillow,
    to_qimage,
)
from videocaptioner.ui.common.branding import application_icon, render_logo_pixmap
from videocaptioner.ui.common.project_covers import (
    cached_project_cover,
    project_cover_path,
)
from videocaptioner.ui.common.studio_theme import (
    GlassBackdrop,
    GlassPanel,
    colors,
    label,
    polish_controls,
    polish_dialog,
    shell_styles,
    studio_icon,
)
from videocaptioner.ui.thread.project_thumbnail_thread import ProjectThumbnailWorker


class Worker(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, action, parent):
        super().__init__(parent)
        self.action = action

    def run(self):
        try:
            self.succeeded.emit(self.action())
        except Exception as error:
            import logging

            if not isinstance(error, (DataError, OSError)):
                logging.getLogger(__name__).exception("账户操作失败")
            self.failed.emit(
                str(error)
                if isinstance(error, (DataError, OSError))
                else "操作失败，请查看运行日志后重试。"
            )


def notify(parent, text, error=False):
    (InfoBar.error if error else InfoBar.success)(
        "操作失败" if error else "已完成", text, parent=parent, duration=4000
    )


def handle_service_errors(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        try:
            # QPushButton.clicked may include its optional checked flag.
            if len(args) == 1 and isinstance(args[0], bool):
                return method(self)
            return method(self, *args, **kwargs)
        except DataError as error:
            notify(self, str(error), True)

    return guarded


def confirm(parent, title, text):
    dialog = MessageBox(title, text, parent)
    polish_dialog(dialog)
    dialog.yesButton.setText("确定")
    dialog.cancelButton.setText("取消")
    return bool(dialog.exec())


def warn(parent, title, text):
    dialog = MessageBox(title, text, parent)
    polish_dialog(dialog)
    dialog.yesButton.setText("知道了")
    dialog.cancelButton.hide()
    dialog.exec()


def page_layout(page):
    layout = QVBoxLayout(page)
    layout.setContentsMargins(24, 16, 24, 24)
    layout.setSpacing(16)
    return layout


class LoginBackdrop(GlassBackdrop):
    def _prepare_images(self):
        key = (self.width(), self.height(), isDarkTheme())
        if self._material_key == key or min(key[:2]) <= 0:
            return
        # Soften the full-size workspace ribbons on the compact sign-in surface.
        image = backdrop_image(*key).copy()
        painter = QPainter(image)
        painter.fillRect(image.rect(), QColor(16, 23, 44, 108) if key[2] else QColor(241, 246, 255, 114))
        painter.end()
        self._source = to_pillow(image).filter(ImageFilter.GaussianBlur(28))
        self._wallpaper = self._material = to_qimage(self._source)
        self._material_key = key

    def paintEvent(self, event):
        self._prepare_images()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setClipPath(continuous_rect(QRectF(self.rect()), 32))
        painter.drawImage(0, 0, self._wallpaper)


class LoginDialog(QDialog):
    def __init__(self, api, parent=None):
        super().__init__(parent)
        self.api = api
        self.user = None
        self.registering = False
        self.recovering = False
        self.worker = None
        self.setWindowTitle("智幕 · 登录")
        self.setWindowIcon(application_icon())
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowMinimizeButtonHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSizeConstraint(QLayout.SetFixedSize)
        backdrop = LoginBackdrop(self)
        backdrop.setFixedWidth(432)
        outer.addWidget(backdrop)
        surround = QVBoxLayout(backdrop)
        surround.setContentsMargins(20, 12, 20, 20)
        surround.setSpacing(10)
        header = QHBoxLayout()
        header.setSpacing(4)
        header.addStretch()
        self.minimize_button = self._window_button(FluentIcon.REMOVE, "最小化", self.showMinimized)
        self.close_button = self._window_button(FluentIcon.CLOSE, "关闭", self.close)
        header.addWidget(self.minimize_button)
        header.addWidget(self.close_button)
        surround.addLayout(header)

        panel = GlassPanel(backdrop, radius=28)
        surround.addWidget(panel)
        form = QVBoxLayout(panel)
        form.setContentsMargins(30, 24, 30, 20)
        form.setSpacing(14)
        mark = label("")
        mark.setPixmap(render_logo_pixmap(76, self.devicePixelRatioF()))
        mark.setFixedSize(76, 76)
        form.addWidget(mark, 0, Qt.AlignHCenter)
        self.title = label("智幕", "brand")
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setWordWrap(False)
        form.addWidget(self.title)
        form.addSpacing(4)
        self.username = LineEdit(panel)
        self.code = PasswordLineEdit(panel)
        self.password = PasswordLineEdit(panel)
        self.confirmation = PasswordLineEdit(panel)
        for field, name in (
            (self.username, "用户名"),
            (self.code, "一次性恢复码"),
            (self.password, "密码"),
            (self.confirmation, "确认密码"),
        ):
            field.setPlaceholderText(name)
            field.setAccessibleName(name)
            field.setMaxLength(32 if field is self.username else 128)
            form.addWidget(field)
        self.code.hide()
        self.confirmation.hide()
        self.receipt = LineEdit(panel)
        self.receipt.setAccessibleName("一次性恢复码")
        self.receipt.setReadOnly(True)
        self.receipt.hide()
        form.addWidget(self.receipt)
        self.error = label("", "muted")
        self.error.setAlignment(Qt.AlignCenter)
        self.error.hide()
        form.addWidget(self.error)
        self.submit_button = PrimaryPushButton("登录", panel)
        self.submit_button.setDefault(True)
        self.submit_button.clicked.connect(self.submit)
        form.addSpacing(2)
        form.addWidget(self.submit_button)
        self.switch_button = QToolButton(panel)
        self.switch_button.setText("注册账户")
        self.switch_button.clicked.connect(self.toggle_mode)
        self.forgot_button = QToolButton(panel)
        self.forgot_button.setText("找回密码")
        self.forgot_button.clicked.connect(lambda: self.set_mode("recover"))
        row = QHBoxLayout()
        for button in (self.switch_button, self.forgot_button):
            button.setObjectName("loginLink")
            button.setFixedSize(84, 32)
            button.setCursor(Qt.PointingHandCursor)
        row.addWidget(self.switch_button)
        row.addStretch()
        row.addWidget(self.forgot_button)
        form.addLayout(row)
        self.setStyleSheet(shell_styles())
        polish_controls(self)
        for field in (self.username, self.password, self.confirmation, self.code, self.receipt):
            field.setStyleSheet(field.styleSheet() + "QLineEdit { min-height: 44px; max-height: 44px; }")
        self.submit_button.setFixedHeight(46)
        c = colors()
        for button in (self.switch_button, self.forgot_button, self.minimize_button, self.close_button):
            button.setStyleSheet(f"""
                QToolButton#{button.objectName()} {{ background: transparent; border: none;
                    border-radius: 16px; color: {c['text']}; font-size: 13px; }}
                QToolButton#{button.objectName()}:hover {{ background: {c['hover']}; }}
                QToolButton#{button.objectName()}:pressed {{ background: {c['pressed']}; }}
                QToolButton#{button.objectName()}:focus {{ border: 1px solid {c['focus']}; }}
            """)
        self.username.setFocus()

    def _window_button(self, icon, name, callback):
        button = QToolButton(self)
        button.setObjectName("windowAction")
        button.setFixedSize(32, 32)
        button.setIcon(studio_icon(icon, 18))
        button.setIconSize(QSize(18, 18))
        button.setAccessibleName(name)
        button.setToolTip(name)
        button.setFocusPolicy(Qt.NoFocus)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(callback)
        return button

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.windowHandle():
            if self.windowHandle().startSystemMove():
                event.accept()
                return
        super().mousePressEvent(event)

    def _show_error(self, message):
        self.error.setText(message)
        self.error.setVisible(bool(message))

    def toggle_mode(self):
        self.set_mode("login" if self.registering or self.recovering else "register")

    def set_mode(self, mode):
        self.registering = mode == "register"
        self.recovering = mode == "recover"
        self.title.setText(
            {"register": "创建账户", "login": "智幕", "recover": "找回密码"}[mode]
        )
        self.code.setVisible(self.recovering)
        self.confirmation.setVisible(mode != "login")
        self.password.setPlaceholderText(
            "新密码（至少 8 位）" if self.recovering else "密码（至少 8 位）" if self.registering else "密码"
        )
        self.submit_button.setText(
            {"register": "创建并登录", "login": "登录", "recover": "重置密码并登录"}[mode]
        )
        self.switch_button.setText("返回登录" if mode != "login" else "注册账户")
        self.forgot_button.setVisible(mode == "login")
        self._show_error("")
        for field in (self.code, self.password, self.confirmation):
            field.clear()
        self.username.setFocus()

    def submit(self):
        if self.user and self.receipt.isVisible():
            self.receipt.clear()
            self.accept()
            return
        if not self.submit_button.isEnabled():
            return
        username, password, confirmation = (
            self.username.text(),
            self.password.text(),
            self.confirmation.text(),
        )
        if not username.strip() or not password:
            self._show_error("请输入用户名和密码")
            return
        self.submit_button.setEnabled(False)
        self.switch_button.setEnabled(False)
        self.forgot_button.setEnabled(False)
        self.submit_button.setText("正在处理…")
        self._show_error("")
        code = self.code.text().strip()
        registering, recovering = self.registering, self.recovering

        def action():
            if recovering:
                return self.api.reset_password(username, code, password, confirmation)
            if registering:
                return self.api.register(username, password, confirmation)
            return self.api.authenticate(username, password)

        self.worker = Worker(action, self)
        self.worker.succeeded.connect(self._success)
        self.worker.failed.connect(self._show_error)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def _success(self, user):
        self.user = user
        # Wait for QThread.finished before allowing the dialog to be destroyed.

    def _finished(self):
        self.submit_button.setEnabled(True)
        self.switch_button.setEnabled(True)
        self.forgot_button.setEnabled(True)
        self.submit_button.setText(
            "重置密码并登录" if self.recovering else "创建并登录" if self.registering else "登录"
        )
        self.code.clear()
        self.worker.action = None
        self.password.clear()
        self.confirmation.clear()
        if self.user and self.user.recovery_code:
            for control in (
                self.username,
                self.code,
                self.password,
                self.confirmation,
                self.switch_button,
                self.forgot_button,
            ):
                control.hide()
            self.title.setText("一次性恢复码")
            self.receipt.setToolTip("仅显示一次，用于找回密码")
            self.receipt.setText(self.user.recovery_code)
            self.user.recovery_code = None
            self.receipt.show()
            self.receipt.setFocus()
            self.receipt.selectAll()
            self.submit_button.setText("已保存，进入工作台")
        elif self.user:
            self.accept()

    def reject(self):
        if not self.submit_button.isEnabled():
            return
        super().reject()

    def closeEvent(self, event):
        if not self.submit_button.isEnabled():
            event.ignore()
        else:
            super().closeEvent(event)


STATUS = {
    "pending": "待处理",
    "running": "处理中",
    "success": "完成",
    "error": "失败",
    "skipped": "已跳过",
    "interrupted": "已中断",
}
KINDS = {
    "draft": "字幕草稿",
    "input": "输入文件",
    "transcribe": "转录字幕",
    "subtitle": "处理字幕",
    "synthesis": "合成视频",
    "export": "导出字幕",
}


class ProjectsInterface(QWidget):
    openRequested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("projectsInterface")
        self.rows = []
        self._cover_workers = []
        self._cover_refresh_pending = False
        self.main_layout = page_layout(self)
        tools = QHBoxLayout()
        tools.setSpacing(12)
        self.search = LineEdit(self)
        self.search.setPlaceholderText("搜索项目名或原视频路径")
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(300)
        self.search_timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda *_: self.search_timer.start())
        tools.addWidget(self.search, 1)
        for text, action in [("新建项目", self.create_project), ("刷新", self.refresh)]:
            button = PushButton(text, self)
            button.clicked.connect(action)
            tools.addWidget(button)
        self.main_layout.addLayout(tools)
        self.table = TableWidget(self)
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(
            ["封面", "项目", "原视频", "完成视频", "最近状态", "更新时间"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setIconSize(QSize(112, 63))
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(76)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 132)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for column in range(2, 6):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self.show_details)
        self.table.doubleClicked.connect(self.open_source_folder)
        self.main_layout.addWidget(self.table, 3)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.project_buttons = []
        for text, callback in [
            ("继续编辑", self.open_project),
            ("任务详情", self.task_details),
            ("重命名", self.rename_project),
            ("字幕版本", self.restore_version),
            ("删除项目", self.delete_project),
        ]:
            button = PushButton(text, self)
            button.clicked.connect(callback)
            actions.addWidget(button)
            self.project_buttons.append(button)
        actions.addStretch()
        self.main_layout.addLayout(actions)
        details = GlassPanel(self)
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(16, 12, 16, 12)
        details_layout.setSpacing(10)
        original_row = QHBoxLayout()
        original_row.setSpacing(10)
        original_row.addWidget(label("原视频", "caption"))
        self.source_file = LineEdit(details)
        self.source_file.setReadOnly(True)
        self.source_file.setPlaceholderText("未选择项目")
        self.source_file.setAccessibleName("原视频路径")
        original_row.addWidget(self.source_file, 1)
        self.open_source_button = PushButton(FluentIcon.PLAY, "打开视频", details)
        self.open_source_folder_button = PushButton(FluentIcon.FOLDER, "打开目录", details)
        self.open_source_button.clicked.connect(self.open_source_video)
        self.open_source_folder_button.clicked.connect(self.open_source_folder)
        original_row.addWidget(self.open_source_button)
        original_row.addWidget(self.open_source_folder_button)
        details_layout.addLayout(original_row)
        output_row = QHBoxLayout()
        output_row.setSpacing(10)
        output_row.addWidget(label("处理完成的视频", "caption"))
        self.outputs = ComboBox(details)
        self.outputs.setMinimumWidth(220)
        self.outputs.currentIndexChanged.connect(self._output_selection_changed)
        output_row.addWidget(self.outputs, 1)
        self.open_output_button = PushButton(FluentIcon.PLAY, "打开完成视频", details)
        self.open_output_folder_button = PushButton(FluentIcon.FOLDER, "打开目录", details)
        self.open_output_button.clicked.connect(self.open_output_video)
        self.open_output_folder_button.clicked.connect(self.open_output_folder)
        output_row.addWidget(self.open_output_button)
        output_row.addWidget(self.open_output_folder_button)
        details_layout.addLayout(output_row)
        self.main_layout.addWidget(details)
        self.empty = label("暂无视频项目", "muted")
        self.main_layout.addWidget(self.empty)
        about_to_quit = getattr(QApplication.instance(), "aboutToQuit", None)
        if about_to_quit is not None:
            about_to_quit.connect(self._stop_cover_workers)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def selected(self):
        row = self.table.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) else None

    @handle_service_errors
    def refresh(self, *args):
        selected = self.selected()
        requested_id = next(
            (arg for arg in args if isinstance(arg, str)),
            None,
        )
        self.rows = current_user().projects(self.search.text())
        user_id = current_user().user_id
        cover_jobs = []
        fallback_icon = QIcon(self._cover_pixmap(None))
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        for row, project in enumerate(self.rows):
            source_path = project["source_path"]
            cover = cached_project_cover(user_id, project["id"], source_path)
            cover_item = TableWidgetItem("")
            cover_item.setTextAlignment(Qt.AlignCenter)
            cover_item.setToolTip(source_path)
            if cover is not None:
                cover_item.setIcon(QIcon(self._cover_pixmap(cover)))
            else:
                cover_item.setIcon(fallback_icon)
                if Path(source_path).is_file():
                    cover_jobs.append((project["id"], source_path))
            self.table.setItem(row, 0, cover_item)
            processed_count = project["processed_count"]
            values = [
                project["name"],
                Path(source_path).name,
                f"{processed_count} 个" if processed_count else "暂无",
                STATUS.get(project["status"], "未开始"),
                project["updated_at"],
            ]
            for col, value in enumerate(values):
                item = TableWidgetItem(str(value))
                item.setToolTip(source_path if col == 0 else str(value))
                self.table.setItem(row, col + 1, item)
            target_id = requested_id or (selected["id"] if selected else None)
            if target_id and project["id"] == target_id:
                self.table.selectRow(row)
        self.table.blockSignals(False)
        if self.rows and self.table.currentRow() < 0:
            self.table.selectRow(0)
        self.empty.setVisible(not self.rows)
        self.show_details()
        self._start_cover_worker(cover_jobs)

    @handle_service_errors
    def show_details(self):
        selected = self.selected()
        for button in self.project_buttons:
            button.setEnabled(selected is not None)
        self.source_file.setText(selected["source_path"] if selected else "")
        self.source_file.setCursorPosition(0)
        self.source_file.setToolTip(selected["source_path"] if selected else "")
        self.open_source_button.setEnabled(selected is not None)
        self.open_source_folder_button.setEnabled(selected is not None)
        self.outputs.blockSignals(True)
        self.outputs.clear()
        if selected:
            for video in current_user().project(selected["id"]).get("output_videos", []):
                path = video["path"]
                exists = Path(path).is_file()
                text = Path(path).name + (
                    "" if exists else "（文件已移动）"
                )
                self.outputs.addItem(text, userData=path)
        if not self.outputs.count():
            self.outputs.addItem("暂无处理完成的视频", userData=None)
        self.outputs.blockSignals(False)
        self._output_selection_changed()

    def _output_selection_changed(self, *args):
        enabled = self.outputs.currentData() is not None
        self.open_output_button.setEnabled(enabled)
        self.open_output_folder_button.setEnabled(enabled)
        self.outputs.setToolTip(self.outputs.currentData() or "")

    def _cover_pixmap(self, path):
        pixmap = QPixmap(str(path)) if path is not None else QPixmap()
        if pixmap.isNull():
            pixmap = QPixmap(str(RESOURCE_PATH / "assets" / "default_thumbnail.jpg"))
        if pixmap.isNull():
            return QPixmap(112, 63)
        scaled = pixmap.scaled(
            112,
            63,
            Qt.KeepAspectRatioByExpanding,
            Qt.SmoothTransformation,
        )
        x = max(0, (scaled.width() - 112) // 2)
        y = max(0, (scaled.height() - 63) // 2)
        return scaled.copy(x, y, 112, 63)

    def _cover_ready(self, project_id, cover_path):
        for row, project in enumerate(self.rows):
            if project["id"] != project_id:
                continue
            item = self.table.item(row, 0)
            if item is not None:
                item.setIcon(QIcon(self._cover_pixmap(cover_path)))
            return

    def _start_cover_worker(self, jobs):
        if not jobs:
            return
        if any(worker.isRunning() for worker in self._cover_workers):
            self._cover_refresh_pending = True
            return
        user = current_user()
        if not user:
            return
        worker = ProjectThumbnailWorker(jobs, user.user_id, self)
        worker.coverReady.connect(self._cover_ready)
        worker.finished.connect(lambda: self._cover_worker_finished(worker))
        self._cover_workers.append(worker)
        worker.start()

    def _cover_worker_finished(self, worker):
        if worker in self._cover_workers:
            self._cover_workers.remove(worker)
        worker.deleteLater()
        if self._cover_refresh_pending:
            self._cover_refresh_pending = False
            self.refresh()

    def _stop_cover_workers(self):
        workers = list(self._cover_workers)
        for worker in workers:
            worker.cancel()
        for worker in workers:
            worker.wait(5000)

    @handle_service_errors
    def create_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入视频创建项目",
            "",
            video_file_dialog_filter(),
        )
        if not path:
            return
        error = validate_video_file(path)
        if error:
            warn(self, "无法创建项目", error)
            return
        result = current_user().create_project(path)
        self.refresh(result["id"])
        if not result["created"]:
            warn(
                self,
                "项目已存在",
                "该视频已经创建过项目，已为你选中原来的项目。",
            )

    def open_project(self, *args):
        if self.selected():
            self.openRequested.emit(self.selected()["id"])

    def open_source_video(self, *args):
        selected = self.selected()
        if selected:
            self._open_path(selected["source_path"], folder=False)

    def open_source_folder(self, *args):
        selected = self.selected()
        if selected:
            self._open_path(selected["source_path"], folder=True)

    def open_output_video(self, *args):
        path = self.outputs.currentData()
        if path:
            self._open_path(path, folder=False)

    def open_output_folder(self, *args):
        path = self.outputs.currentData()
        if path:
            self._open_path(path, folder=True)

    def _open_path(self, path, folder=False):
        target = Path(path)
        if folder:
            target = target.parent
        if not target.exists():
            notify(self, "文件或目录不存在，可能已经被移动。", True)
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            notify(self, "系统未能打开该文件或目录。", True)

    @handle_service_errors
    def task_details(self):
        selected = self.selected()
        if not selected:
            return
        from videocaptioner.core.llm.log_metrics import STAGES

        dialog = MessageBoxBase(self.window())
        dialog.widget.setMinimumWidth(760)
        dialog.viewLayout.addWidget(label(selected["name"], "section"))
        table = TableWidget(dialog)
        table.setColumnCount(4)
        table.setHorizontalHeaderLabels(["功能", "状态", "更新时间", "失败原因"])
        table.setWordWrap(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        tasks = current_user().project(selected["id"])["tasks"]
        table.setRowCount(len(tasks))
        for row, task in enumerate(tasks):
            for col, text in enumerate(
                (
                    STAGES.get(task["stage"], task["stage"]),
                    STATUS.get(task["status"], task["status"]),
                    task["updated_at"],
                    task["error"] or "—",
                )
            ):
                item = TableWidgetItem(text)
                item.setToolTip(text)
                table.setItem(row, col, item)
        table.setMinimumHeight(240)
        dialog.viewLayout.addWidget(table)
        if not tasks:
            dialog.viewLayout.addWidget(label("暂无任务", "muted"))
        dialog.yesButton.setText("关闭")
        dialog.cancelButton.hide()
        polish_dialog(dialog)
        dialog.exec()

    def rename_project(self):
        selected = self.selected()
        if selected:
            text, ok = QInputDialog.getText(self, "项目名称", "名称", text=selected["name"])
            if ok:
                try:
                    current_user().rename_project(selected["id"], text)
                    self.refresh()
                except DataError as error:
                    notify(self, str(error), True)

    @handle_service_errors
    def delete_project(self):
        selected = self.selected()
        if selected and confirm(
            self,
            "删除项目",
            "删除项目记录、完成视频索引、任务、字幕版本和运行记录。磁盘上的原视频、完成视频与字幕文件会保留。",
        ):
            if self.window().has_active_tasks():
                notify(self, "请等待处理任务完成后再删除项目。", True)
                return
            user = current_user()
            user.delete_project(selected["id"])
            project_cover_path(user.user_id, selected["id"]).unlink(missing_ok=True)
            self.window().forget_project(selected["id"])
            self.refresh()

    @handle_service_errors
    def restore_version(self):
        if not self.selected():
            return
        versions = current_user().versions(self.selected()["id"])
        if not versions:
            notify(self, "此项目还没有保存字幕版本。", True)
            return
        options = [
            f"{i + 1} · {v['created_at']} · {len(json.loads(v['data']))} 条字幕"
            for i, v in enumerate(versions)
        ]
        choice, ok = QInputDialog.getItem(self, "恢复字幕版本", "选择一个版本", options, 0, False)
        if ok and confirm(
            self, "恢复字幕版本", "将所选版本保存为当前草稿，现有版本仍可在历史中找到。"
        ):
            if self.window().has_active_tasks():
                notify(self, "请等待处理任务完成后再恢复版本。", True)
                return
            self.window().flush_user_data()
            current_user().save_draft(
                self.selected()["id"], json.loads(versions[options.index(choice)]["data"])
            )
            self.openRequested.emit(self.selected()["id"])


class AccountInterface(QWidget):
    logoutRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("accountInterface")
        self.worker = None
        layout = page_layout(self)
        profile = current_user().profile()
        panel = GlassPanel(self)
        form = QVBoxLayout(panel)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(12)
        form.addWidget(label(f"账户：{profile['username']}", "section"))
        form.addWidget(label(f"创建于 {profile['created_at']}", "muted"))
        row = QHBoxLayout()
        row.setSpacing(12)
        self.display_name = LineEdit(self)
        self.display_name.setText(profile["display_name"])
        self.display_name.setMaxLength(32)
        self.display_name.setPlaceholderText("显示名称")
        row.addWidget(self.display_name, 1)
        save = PushButton("保存资料", self)
        save.clicked.connect(self.save_profile)
        row.addWidget(save)
        form.addLayout(row)
        layout.addWidget(panel)
        password_panel = GlassPanel(self)
        password_layout = QVBoxLayout(password_panel)
        password_layout.setContentsMargins(24, 20, 24, 20)
        password_layout.setSpacing(12)
        password_layout.addWidget(label("修改密码", "section"))
        self.old_password, self.new_password, self.confirm_password = [
            PasswordLineEdit(self) for _ in range(3)
        ]
        row = QHBoxLayout()
        row.setSpacing(12)
        for field, text in zip(
            (self.old_password, self.new_password, self.confirm_password),
            ("当前密码", "新密码（至少 8 位）", "确认新密码"),
        ):
            field.setPlaceholderText(text)
            field.setAccessibleName(text)
            field.setMaxLength(128)
            field.setMinimumHeight(40)
            row.addWidget(field)
        password_layout.addLayout(row)
        self.password_button = PushButton("更新密码", self)
        self.password_button.clicked.connect(self.change_password)
        password_layout.addWidget(self.password_button, 0, Qt.AlignRight)
        layout.addWidget(password_panel)
        data_panel = GlassPanel(self)
        data_layout = QVBoxLayout(data_panel)
        data_layout.setContentsMargins(24, 20, 24, 20)
        data_layout.setSpacing(12)
        data_layout.addWidget(label("数据管理", "section"))
        row = QHBoxLayout()
        row.setSpacing(12)
        self.data_buttons = []
        for text, action in [
            ("导出备份", self.backup),
            ("导入备份", self.restore),
            ("导入旧运行记录", self.import_logs),
        ]:
            button = PushButton(text, self)
            button.clicked.connect(action)
            if action == self.backup:
                button.setToolTip("含项目、字幕版本、运行记录与设置，不含密码、API 密钥及媒体文件")
            row.addWidget(button)
            self.data_buttons.append(button)
        row.addStretch()
        data_layout.addLayout(row)
        layout.addWidget(data_panel)
        row = QHBoxLayout()
        row.addStretch()
        self.logout_button = PushButton("退出登录", self)
        self.logout_button.clicked.connect(self.logout)
        row.addWidget(self.logout_button)
        layout.addLayout(row)
        layout.addStretch(1)

    def save_profile(self):
        try:
            current_user().update_profile(self.display_name.text())
            self.window().update_account_name()
            notify(self, "个人资料已保存。")
        except DataError as error:
            notify(self, str(error), True)

    def run_action(self, action, success):
        if self.worker and self.worker.isRunning():
            return
        for button in self.data_buttons + [self.password_button, self.logout_button]:
            button.setEnabled(False)
        self.worker = Worker(action, self)
        self.worker.succeeded.connect(success)
        self.worker.failed.connect(lambda text: notify(self, text, True))
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def _finished(self):
        self.worker.action = None
        for button in self.data_buttons + [self.password_button, self.logout_button]:
            button.setEnabled(True)

    def change_password(self):
        old, new, confirmation = (
            self.old_password.text(),
            self.new_password.text(),
            self.confirm_password.text(),
        )

        def done(_):
            for field in (self.old_password, self.new_password, self.confirm_password):
                field.clear()
            notify(self, "密码已更新，下次登录请使用新密码。")

        self.run_action(lambda: current_user().change_password(old, new, confirmation), done)

    @handle_service_errors
    def backup(self):
        self.window().flush_user_data()
        path, _ = QFileDialog.getSaveFileName(
            self, "导出当前用户数据", "智幕_个人数据备份.json", "智幕数据备份 (*.json)"
        )
        if path:
            self.run_action(
                lambda: current_user().backup(path), lambda _: notify(self, "用户数据备份已导出。")
            )

    @handle_service_errors
    def restore(self):
        if self.window().has_active_tasks():
            notify(self, "请等待处理任务完成后再导入备份。", True)
            return
        path, _ = QFileDialog.getOpenFileName(self, "导入用户数据", "", "智幕数据备份 (*.json)")
        if path and confirm(
            self,
            "导入用户数据",
            "项目与记录将合并到当前账户，匹配的项目保留。备份中的设置将在下次登录时生效。媒体文件需要自行复制。",
        ):
            self.window().flush_user_data()
            self.run_action(lambda: current_user().restore(path), self._restored)

    @handle_service_errors
    def _restored(self, count):
        self.window().settings_restored = True
        self.window().projectsInterface.refresh()
        self.window().llmLogsInterface._load_logs()
        notify(self, f"已导入 {count} 个项目，设置将在下次登录时生效。")

    def import_logs(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择旧版运行记录", "", "运行记录 (*.jsonl *.old);;所有文件 (*)"
        )
        if path and confirm(
            self, "导入旧运行记录", "所选文件中的运行记录将归入当前账户，请确认这些记录属于你。"
        ):
            self.run_action(lambda: current_user().import_logs(path), self._logs_imported)

    def _logs_imported(self, count):
        self.window().llmLogsInterface._load_logs()
        notify(self, f"已读取 {count} 条运行记录，重复记录自动跳过。")

    def logout(self):
        if self.window().has_active_tasks():
            notify(self, "请等待处理任务完成后再退出登录。", True)
            return
        if confirm(self, "退出登录", "字幕草稿与个人设置将保存，随后返回登录界面。"):
            self.logoutRequested.emit()

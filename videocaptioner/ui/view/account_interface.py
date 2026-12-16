"""Account dialogs and personal project management using the existing glass UI."""

import json
from functools import wraps
from pathlib import Path

from PIL import ImageFilter
from PyQt5.QtCore import QRectF, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QColor, QDesktopServices, QPainter
from PyQt5.QtWidgets import (
    QAbstractItemView,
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

from videocaptioner.core.data.common import DataError
from videocaptioner.core.data.session import current_user
from videocaptioner.ui.common.atrium_material import backdrop_image, continuous_rect, to_pillow, to_qimage
from videocaptioner.ui.common.branding import application_icon, render_logo_pixmap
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
        self.main_layout = page_layout(self)
        tools = QHBoxLayout()
        tools.setSpacing(12)
        self.search = LineEdit(self)
        self.search.setPlaceholderText("搜索项目或文件路径")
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
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(
            ["项目", "最近状态", "输出文件", "字幕版本", "更新时间"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for column in range(1, 5):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self.show_files)
        self.table.doubleClicked.connect(self.open_project)
        self.main_layout.addWidget(self.table, 3)
        self.files = ComboBox(self)
        self.files.setMinimumWidth(200)
        self.files.currentIndexChanged.connect(
            lambda *_: self.files.setToolTip(self.files.currentData() or "")
        )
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
        output = QHBoxLayout()
        output.setSpacing(12)
        output.addWidget(self.files, 1)
        for text, callback in [("打开文件", self.open_file), ("打开目录", self.open_folder)]:
            button = PushButton(text, self)
            button.clicked.connect(callback)
            output.addWidget(button)
        self.main_layout.addLayout(output)
        self.empty = label("暂无项目", "muted")
        self.main_layout.addWidget(self.empty)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def selected(self):
        row = self.table.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) else None

    @handle_service_errors
    def refresh(self, *args):
        selected = self.selected()
        self.rows = current_user().projects(self.search.text())
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        for row, project in enumerate(self.rows):
            values = [
                project["name"],
                STATUS.get(project["status"], "未开始"),
                project["output_count"],
                project["version_count"],
                project["updated_at"],
            ]
            for col, value in enumerate(values):
                item = TableWidgetItem(str(value))
                item.setToolTip(project["source_path"] if col == 0 else str(value))
                self.table.setItem(row, col, item)
            if selected and project["id"] == selected["id"]:
                self.table.selectRow(row)
        self.table.blockSignals(False)
        if self.rows and self.table.currentRow() < 0:
            self.table.selectRow(0)
        self.empty.setVisible(not self.rows)
        self.show_files()

    @handle_service_errors
    def show_files(self):
        self.files.clear()
        selected = self.selected()
        for button in self.project_buttons:
            button.setEnabled(selected is not None)
        if selected:
            for file in current_user().project(selected["id"])["files"]:
                exists = Path(file["path"]).is_file()
                text = f"{KINDS.get(file['kind'], file['kind'])} · {Path(file['path']).name}" + (
                    "" if exists else "（文件已移动）"
                )
                self.files.addItem(text, userData=file["path"])
        if not self.files.count():
            self.files.addItem("暂无关联文件", userData=None)

    @handle_service_errors
    def create_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择媒体或字幕文件",
            "",
            "媒体与字幕 (*.mp4 *.mkv *.mov *.avi *.mp3 *.wav *.m4a *.srt *.ass *.vtt);;所有文件 (*)",
        )
        if path:
            user = current_user()
            project = user.ensure_project(path)
            user.add_file(project, path, "input")
            self.refresh()

    def open_project(self, *args):
        if self.selected():
            self.openRequested.emit(self.selected()["id"])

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
            "删除本项目的任务、字幕版本和运行记录。磁盘上的原始文件与导出文件会保留。",
        ):
            if self.window().has_active_tasks():
                notify(self, "请等待处理任务完成后再删除项目。", True)
                return
            current_user().delete_project(selected["id"])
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

    def open_file(self):
        self._open(False)

    def open_folder(self):
        self._open(True)

    def _open(self, folder):
        path = self.files.currentData()
        if not path:
            return
        path = Path(path).parent if folder else Path(path)
        if not path.exists():
            notify(self, "文件或目录不存在，可能已经被移动。", True)
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            notify(self, "系统未能打开该文件。", True)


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

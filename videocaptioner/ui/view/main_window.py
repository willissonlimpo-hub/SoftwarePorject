import atexit
import os
import shutil
from functools import lru_cache
from pathlib import Path

import psutil
from PyQt5.QtCore import QRectF, QSize, Qt, QThread, QTimer
from PyQt5.QtGui import QColor, QIcon, QKeySequence, QPainter, QPixmap
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QShortcut,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import FluentIcon as FIF
from qfluentwidgets import InfoBar, InfoBarPosition, qconfig, setThemeColor
from qframelesswindow import FramelessMainWindow, StandardTitleBar

from videocaptioner.config import APP_DISPLAY_NAME, ASSETS_PATH
from videocaptioner.core.constant import INFOBAR_DURATION_FOREVER
from videocaptioner.core.data.session import current_user
from videocaptioner.ui.common.studio_theme import (
    GlassBackdrop,
    GlassPanel,
    colors,
    initialize_fonts,
    label,
    polish_controls,
    shell_styles,
    studio_font,
    studio_icon,
)
from videocaptioner.ui.view.account_interface import (
    AccountInterface,
    ProjectsInterface,
    Worker,
    confirm,
    handle_service_errors,
    notify,
)
from videocaptioner.ui.view.batch_process_interface import BatchProcessInterface
from videocaptioner.ui.view.home_interface import HomeInterface
from videocaptioner.ui.view.llm_logs_interface import LLMLogsInterface
from videocaptioner.ui.view.setting_interface import SettingInterface
from videocaptioner.ui.view.subtitle_style_interface import SubtitleStyleInterface


def _render_logo_pixmap(size, pixel_ratio=1.0):
    """Render the vector mark at physical resolution so small UI icons stay sharp."""
    side = max(1, round(size * max(1.0, pixel_ratio)))
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    renderer = QSvgRenderer(str(ASSETS_PATH / "logo.svg"))
    if renderer.isValid():
        renderer.render(painter, QRectF(0, 0, side, side))
    else:
        fallback = QPixmap(str(ASSETS_PATH / "logo.png"))
        painter.drawPixmap(QRectF(0, 0, side, side), fallback, QRectF(fallback.rect()))
    painter.end()
    pixmap.setDevicePixelRatio(max(1.0, pixel_ratio))
    return pixmap


@lru_cache(maxsize=1)
def _application_icon():
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(_render_logo_pixmap(size))
    return icon


class MainWindow(FramelessMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setWindowIcon(_application_icon())
        self.resize(1240, 860)
        self.setMinimumSize(1080, 760)
        initialize_fonts()
        self.setTitleBar(StandardTitleBar(self))
        self.titleBar.setFixedHeight(40)
        self.titleBar.setObjectName("studioTitleBar")
        self.titleBar.setTitle(self.windowTitle())
        self.titleBar.setIcon(self.windowIcon())
        self.titleBar.minBtn.setAccessibleName("最小化")
        self.titleBar.maxBtn.setAccessibleName("最大化或还原")
        self.titleBar.closeBtn.setAccessibleName("关闭")
        setThemeColor(colors()["accent"], save=False)
        self._build_shell()

        self.homeInterface = HomeInterface(self)
        self.settingInterface = SettingInterface(self)
        self.subtitleStyleInterface = SubtitleStyleInterface(self)
        self.batchProcessInterface = BatchProcessInterface(self)
        self.llmLogsInterface = LLMLogsInterface(self)
        self.projectsInterface = ProjectsInterface(self)
        self.accountInterface = AccountInterface(self)
        self.projectsInterface.openRequested.connect(self.open_project)
        self.accountInterface.logoutRequested.connect(self.logout)
        self.settings_restored = False
        self.logout_requested = False
        self.initNavigation()
        self.session_timer=QTimer(self)
        self.session_timer.timeout.connect(self.check_session)
        self.session_timer.start(1000)
        self.session_probe=None
        self.probe_ticks=0
        self.preferences_timer = QTimer(self)
        self.preferences_timer.setSingleShot(True)
        self.preferences_timer.setInterval(600)
        self.preferences_timer.timeout.connect(self.save_preferences)
        from qfluentwidgets import ConfigItem

        from videocaptioner.ui.common.config import cfg
        for key in dir(type(cfg)):
            item = getattr(cfg, key, None)
            if isinstance(item, ConfigItem):
                item.valueChanged.connect(lambda *args: self.preferences_timer.start())
        self._saved_preferences=self._preference_values()
        self.update_account_name()
        polish_controls(self)
        self.apply_theme()
        qconfig.themeChangedFinished.connect(self.apply_theme)
        qconfig.themeColorChanged.connect(self.apply_theme)
        self._check_ffmpeg()
        atexit.register(self.stop)

        desktop = QApplication.desktop().availableGeometry(self)
        self.resize(min(self.width(), desktop.width()), min(self.height(), desktop.height() - 40))
        self.move(desktop.center() - self.rect().center())

    def _build_shell(self):
        root = GlassBackdrop(self)
        root.setObjectName("studioRoot")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(16, 48, 16, 16)
        layout.setSpacing(12)

        self.sidebar = GlassPanel(root)
        self.sidebar.setObjectName("studioSidebar")
        self.sidebar.setFixedWidth(160)
        self.sidebar_layout = QVBoxLayout(self.sidebar)
        self.sidebar_layout.setContentsMargins(12, 12, 12, 12)
        self.sidebar_layout.setSpacing(8)

        mark = label("")
        screen = QApplication.primaryScreen()
        pixel_ratio = screen.devicePixelRatio() if screen is not None else 1.0
        mark.setPixmap(_render_logo_pixmap(42, pixel_ratio))
        mark.setAlignment(Qt.AlignCenter)
        mark.setFixedSize(48, 48)
        mark.setToolTip("智幕")
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(2, 4, 0, 12)
        brand_row.setSpacing(8)
        brand_row.addWidget(mark)
        brand_row.addWidget(label("智幕", "brand"))
        brand_row.addStretch()
        self.sidebar_layout.addLayout(brand_row)
        self.sidebar_layout.addSpacing(4)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_items = []
        layout.addWidget(self.sidebar)

        content = QWidget(root)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        header = QWidget(content)
        header.setObjectName("studioHeader")
        header.setFixedHeight(56)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(24, 8, 24, 8)
        self.page_title = label("工作台", "pageTitle")
        header_layout.addWidget(self.page_title)
        header_layout.addStretch(1)
        self.account_label = label('', 'muted')
        header_layout.addWidget(self.account_label)
        content_layout.addWidget(header)
        self.stackedWidget = QStackedWidget(content)
        self.stackedWidget.setObjectName("workspace")
        content_layout.addWidget(self.stackedWidget, 1)
        layout.addWidget(content, 1)

    def initNavigation(self):
        self._add_navigation(
            self.homeInterface,
            FIF.HOME,
            "字幕工作台",
            "导入、转录、编辑与合成，在一个工作空间完成。",
        )
        self._add_navigation(
            self.batchProcessInterface,
            FIF.VIDEO,
            "批量处理",
            "将多个媒体文件加入队列，统一安排处理。",
        )
        self._add_navigation(
            self.subtitleStyleInterface,
            FIF.FONT,
            "字幕样式",
            "调整字体、配色与排布，实时预览字幕效果。",
        )
        self._add_navigation(
            self.llmLogsInterface, FIF.HISTORY, "运行记录", "查看各功能耗时、模型用量与请求详情。"
        )
        self._add_navigation(self.projectsInterface, FIF.FOLDER, "我的项目", "继续编辑与查找处理文件。")
        self.sidebar_layout.addStretch(1)
        self._add_navigation(self.accountInterface, FIF.PEOPLE, "账户与数据", "个人资料、账户密码与数据备份。")
        self._add_navigation(
            self.settingInterface, FIF.SETTING, "偏好设置", "管理识别模型、翻译服务与输出选项。"
        )

        self.switchTo(self.homeInterface)

        for index in range(4):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self)
            shortcut.activated.connect(lambda i=index: self.show_stage(i))
        QShortcut(QKeySequence("Ctrl+N"), self).activated.connect(self.show_import)
        QShortcut(QKeySequence("Ctrl+,"), self).activated.connect(
            lambda: self.switchTo(self.settingInterface)
        )

    def _add_navigation(self, page, icon, title, description):
        self.stackedWidget.addWidget(page)
        button = QToolButton(self.sidebar)
        button.setProperty("studioNav", True)
        button.setText("  " + title)
        button.setToolTip(title)
        button.setAccessibleName(title)
        button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        button.setIconSize(QSize(28, 28))
        button.setFixedSize(136, 46)
        button.setCheckable(True)
        button.setCursor(Qt.PointingHandCursor)
        self.nav_group.addButton(button)
        button.clicked.connect(lambda: self.switchTo(page))
        self.sidebar_layout.addWidget(button)
        self.nav_items.append((page, button, icon, title, description))

    def switchTo(self, interface):
        current = self.stackedWidget.currentWidget()
        if current is not None and current is not interface:
            for message in current.findChildren(InfoBar):
                message.close()
        self.stackedWidget.setCurrentWidget(interface)
        for page, button, icon, title, description in self.nav_items:
            if page is interface:
                button.setChecked(True)
                self.page_title.setText("工作台" if page is self.homeInterface else title)
        self._refresh_icons()

    def show_import(self):
        self.show_stage(0)

    def show_stage(self, index):
        self.switchTo(self.homeInterface)
        self.homeInterface.stackedWidget.setCurrentIndex(index)

    def _refresh_icons(self):
        for page, button, icon, title, description in self.nav_items:
            button._studio_icon = icon
            button.setIcon(studio_icon(icon, size=28, selected=button.isChecked(), widget=button))

    def apply_theme(self, *args):
        polish_controls(self)
        self.setStyleSheet(shell_styles())
        self._refresh_icons()
        self.homeInterface.refresh_theme()
        self.titleBar.titleLabel.setFont(studio_font(12))
        self.titleBar.titleLabel.setStyleSheet("background: transparent; padding: 0 4px;")
        for button in (self.titleBar.minBtn, self.titleBar.maxBtn, self.titleBar.closeBtn):
            button.setNormalColor(colors()["text"])
        for button in (self.titleBar.minBtn, self.titleBar.maxBtn, self.titleBar.closeBtn):
            button.setHoverBackgroundColor(QColor(255, 255, 255, 45))
            button.setPressedBackgroundColor(QColor(255, 255, 255, 70))
            button.setHoverColor(colors()["text"])
            button.setPressedColor(colors()["text"])
        self.titleBar.raise_()
        self.centralWidget().update()

    def check_session(self):
        self.probe_ticks+=1
        if self.probe_ticks%60==0 and current_user() and not current_user().expired and not self.has_active_tasks():
            self.session_probe=Worker(current_user().profile,self)
            self.session_probe.start()
        if current_user() and current_user().expired:
            self.session_timer.stop()
            self.preferences_timer.stop()
            self.logout_requested=True
            notify(self,'登录已失效，无法继续同步。请导出未保存的字幕后重新登录。',True)
            self.account_label.setText('登录已失效')

    def closeEvent(self, event):
        if self.has_active_tasks():
            notify(self, "请等待当前任务完成后再关闭软件。", True)
            event.ignore()
            return
        try:
            self.flush_user_data()
        except Exception as error:
            if not confirm(self,'未同步的更改',f'{error} 未同步的修改将丢失，仍要退出吗？'):
                event.ignore()
                return
        batch = self.batchProcessInterface.batch_thread
        batch.is_running = False
        batch.wait(1000)
        super().closeEvent(event)
        QApplication.quit()

    def has_active_tasks(self):
        batch = self.batchProcessInterface.batch_thread
        if not batch.task_queue.empty():
            return True
        for thread in list(batch.threads):
            try:
                if thread.isRunning():
                    return True
            except RuntimeError:
                pass
        for widget in [self, *self.findChildren(QWidget)]:
            for value in vars(widget).values():
                if isinstance(value, QThread) and value is not batch:
                    try:
                        if value.isRunning():
                            return True
                    except RuntimeError:
                        pass
        return False

    @staticmethod
    def _preference_values():
        from videocaptioner.core.data.common import clean_settings
        from videocaptioner.ui.common.config import cfg
        values=clean_settings(cfg.toDict())
        # Machine-specific paths should never override another device's paths.
        values.pop('Save',None)
        if isinstance(values.get('FasterWhisper'),dict):
            values['FasterWhisper'].pop('ModelDir',None)
        return values

    def _save_preferences(self):
        if not self.settings_restored:
            from videocaptioner.ui.common.config import cfg
            values=self._preference_values()
            changes={}
            for section,value in values.items():
                previous=self._saved_preferences.get(section)
                if value!=previous:
                    changes[section]=({k:v for k,v in value.items() if previous.get(k)!=v}
                        if isinstance(value,dict) and isinstance(previous,dict) else value)
            if changes:
                current_user().patch_preferences(changes)
                self._saved_preferences=values
            import json

            from videocaptioner.config import GLOBAL_APPDATA_PATH
            (GLOBAL_APPDATA_PATH / "display.json").write_text(
                json.dumps({"scale": cfg.dpiScale.value}), encoding="utf-8")

    def save_preferences(self):
        try:
            self._save_preferences()
        except Exception as error:
            notify(self, f"设置保存失败：{error}", True)

    def flush_user_data(self):
        self.homeInterface.subtitle_optimization_interface.flush_draft()
        self._save_preferences()

    def update_account_name(self):
        self.account_label.setText(current_user().profile()['display_name'])

    def logout(self):
        if self.has_active_tasks():
            notify(self, "请等待当前任务完成后再退出登录。", True)
            return
        self.logout_requested = True
        self.close()
        if self.isVisible():
            self.logout_requested = False

    def forget_project(self, project_id):
        editor = self.homeInterface.subtitle_optimization_interface
        if editor._project_id == project_id:
            editor._draft_timer.stop()
            editor._project_id = None
            editor.model._data = {}
            editor.model.layoutChanged.emit()
            editor.subtitle_path = None
            editor.task = None

    @handle_service_errors
    def open_project(self, project_id):
        if self.has_active_tasks():
            notify(self, "请等待当前任务完成后再切换项目。", True)
            return
        user = current_user()
        project = user.project(project_id)
        editor = self.homeInterface.subtitle_optimization_interface
        editor.flush_draft()
        versions = user.versions(project_id)
        subtitles = [f['path'] for f in project['files'] if Path(f['path']).suffix.lower() in ('.srt', '.ass', '.vtt', '.json') and Path(f['path']).is_file()]
        if versions or subtitles:
            editor.load_project(project, versions, subtitles)
            self.show_stage(2)
        elif Path(project['source_path']).is_file():
            self.homeInterface.task_creation_interface.search_input.setText(project['source_path'])
            self.show_stage(0)
        else:
            notify(self, "项目文件已移动；有字幕草稿的项目仍可继续编辑。", True)

    def stop(self):
        process = psutil.Process(os.getpid())
        for child in process.children(recursive=True):
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass

    def _check_ffmpeg(self):
        if shutil.which("ffmpeg") is None:
            InfoBar.warning(
                self.tr("FFmpeg 未安装"),
                self.tr("软件处理音视频文件时需要 FFmpeg，请先安装"),
                duration=INFOBAR_DURATION_FOREVER,
                position=InfoBarPosition.BOTTOM,
                parent=self,
            )

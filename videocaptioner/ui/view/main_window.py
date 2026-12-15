import atexit
import os
import shutil
from functools import lru_cache

import psutil
from PyQt5.QtCore import QRectF, QSize, Qt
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
        self.initNavigation()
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
        self.sidebar_layout.addStretch(1)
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

    def closeEvent(self, event):
        super().closeEvent(event)
        QApplication.quit()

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

# -*- coding: utf-8 -*-

import os
import sys
from pathlib import Path

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QDropEvent
from PyQt5.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    Action,
    ComboBox,
    CommandBar,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    PrimaryPushButton,
    ProgressBar,
    PushButton,
    RoundMenu,
    ToolTipFilter,
    ToolTipPosition,
    TransparentDropDownPushButton,
)
from qfluentwidgets import FluentIcon as FIF

from videocaptioner.core.constant import (
    INFOBAR_DURATION_ERROR,
    INFOBAR_DURATION_SUCCESS,
    INFOBAR_DURATION_WARNING,
)
from videocaptioner.core.entities import (
    SubtitleRenderModeEnum,
    SupportedSubtitleFormats,
    SupportedVideoFormats,
    SynthesisTask,
    VideoQualityEnum,
)
from videocaptioner.core.utils.platform_utils import open_folder
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.signal_bus import signalBus
from videocaptioner.ui.common.studio_theme import label
from videocaptioner.ui.components.ConfigToggleAction import ConfigToggleAction
from videocaptioner.ui.components.OverwriteConfirmDialog import confirm_overwrite
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.video_synthesis_thread import VideoSynthesisThread


class VideoSynthesisInterface(QWidget):
    finished = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("VideoSynthesisInterface")
        self.setAttribute(Qt.WA_StyledBackground, True)  # type: ignore
        self.setAcceptDrops(True)  # 启用拖放功能
        self.setup_ui()
        self.setup_style()
        self.set_value()
        self.setup_signals()
        self.task = None

        self.installEventFilter(ToolTipFilter(self, 100, ToolTipPosition.BOTTOM))

    def setup_ui(self):
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(20)

        self.config_card = QWidget(self)
        self.config_card.setProperty("panel", True)
        self.config_card.setAttribute(Qt.WA_StyledBackground)
        self.config_layout = QVBoxLayout(self.config_card)
        self.config_layout.setContentsMargins(24, 24, 24, 24)
        self.config_layout.setSpacing(12)
        self.config_layout.addWidget(label("合成素材", "cardTitle"))
        self.config_layout.addSpacing(8)

        self.video_label = label("视频文件", "field")
        self.config_layout.addWidget(self.video_label)
        self.video_layout = QHBoxLayout()
        self.video_layout.setSpacing(12)
        self.video_input = LineEdit(self)
        self.video_input.setPlaceholderText("选择视频文件")
        self.video_input.setAccessibleName("视频文件路径")
        self.video_input.setAcceptDrops(True)
        self.video_input.setFixedHeight(44)
        self.video_button = PushButton(FIF.FOLDER, "选择视频", self)
        self.video_button.setFixedHeight(44)
        self.video_layout.addWidget(self.video_input, 1)
        self.video_layout.addWidget(self.video_button)
        self.config_layout.addLayout(self.video_layout)
        self.config_layout.addSpacing(8)

        self.subtitle_label = label("字幕文件", "field")
        self.config_layout.addWidget(self.subtitle_label)
        self.subtitle_layout = QHBoxLayout()
        self.subtitle_layout.setSpacing(12)
        self.subtitle_input = LineEdit(self)
        self.subtitle_input.setPlaceholderText("选择字幕文件")
        self.subtitle_input.setAccessibleName("字幕文件路径")
        self.subtitle_input.setAcceptDrops(True)
        self.subtitle_input.setFixedHeight(44)
        self.subtitle_button = PushButton(FIF.DOCUMENT, "选择字幕", self)
        self.subtitle_button.setFixedHeight(44)
        self.subtitle_layout.addWidget(self.subtitle_input, 1)
        self.subtitle_layout.addWidget(self.subtitle_button)
        self.config_layout.addLayout(self.subtitle_layout)
        self.main_layout.addWidget(self.config_card)

        self.config_layout.addSpacing(16)
        self.config_layout.addWidget(label("导出选项", "field"))
        self.command_bar = CommandBar(self)
        self.command_bar.setObjectName("synthesis_command_bar")
        self.command_bar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._setup_command_bar()
        self.command_container = QWidget(self)
        self.command_container.setObjectName("synthesis_command_container")
        command_layout = QHBoxLayout(self.command_container)
        command_layout.setContentsMargins(10, 8, 10, 8)
        command_layout.addWidget(self.command_bar)
        self.config_layout.addWidget(self.command_container)

        self.bottom_layout = QHBoxLayout()
        self.bottom_layout.setSpacing(16)
        self.status_label = label("等待选择素材", "muted")
        self.progress_bar = ProgressBar(self)
        self.progress_bar.setValue(0)
        self.progress_bar.hide()
        self.bottom_layout.addStretch(1)
        self.synthesize_button = PrimaryPushButton(FIF.PLAY, "开始合成", self)
        self.synthesize_button.setFixedHeight(44)
        self.synthesize_button.setMinimumWidth(136)
        self.bottom_layout.addWidget(self.status_label)
        self.bottom_layout.addWidget(self.progress_bar, 1)
        self.bottom_layout.addWidget(self.output_mode)
        self.bottom_layout.addWidget(self.synthesize_button)
        self.config_layout.addSpacing(12)
        self.config_layout.addLayout(self.bottom_layout)
        self.main_layout.addStretch(1)

    def _setup_command_bar(self):
        """设置顶部命令栏"""
        # 添加软字幕选项
        self.soft_subtitle_toggle = ConfigToggleAction(
            FIF.FONT,
            self.tr("软字幕"),
            cfg.soft_subtitle,
            parent=self,
            tooltip=self.tr("使用软字幕嵌入视频"),
            on_triggered=self.on_soft_subtitle_action_triggered,
        ).add_to(self.command_bar)

        # 添加分隔符
        self.command_bar.addSeparator()

        # 添加使用样式开关
        self.use_style_toggle = ConfigToggleAction(
            FIF.PALETTE,
            self.tr("使用样式"),
            cfg.use_subtitle_style,
            parent=self,
            tooltip=self.tr("启用字幕样式渲染"),
            on_changed=self.on_use_style_changed,
            on_triggered=self.on_use_style_action_triggered,
        ).add_to(self.command_bar)

        self.command_bar.addSeparator()

        # 添加渲染模式下拉按钮
        self.render_mode_button = TransparentDropDownPushButton(
            self.tr("渲染模式"), self, FIF.FONT_SIZE
        )
        self.render_mode_button.setFixedHeight(34)
        self.render_mode_button.setMinimumWidth(140)
        self.render_mode_menu = RoundMenu(parent=self)
        for mode in SubtitleRenderModeEnum:
            action = Action(text=mode.value)
            action.triggered.connect(lambda checked, m=mode.value: self.on_render_mode_changed(m))
            self.render_mode_menu.addAction(action)
        self.render_mode_button.setMenu(self.render_mode_menu)
        self.command_bar.addWidget(self.render_mode_button)

        self.command_bar.addSeparator()

        # 添加视频质量选择下拉按钮
        self.video_quality_button = TransparentDropDownPushButton(
            self.tr("视频质量"), self, FIF.SPEED_HIGH
        )
        self.video_quality_button.setFixedHeight(34)
        self.video_quality_button.setMinimumWidth(125)
        self.video_quality_menu = RoundMenu(parent=self)
        for quality in VideoQualityEnum:
            action = Action(text=quality.value)
            action.triggered.connect(
                lambda checked, q=quality.value: self.on_video_quality_action_changed(q)
            )
            self.video_quality_menu.addAction(action)
        self.video_quality_button.setMenu(self.video_quality_menu)
        self.command_bar.addWidget(self.video_quality_button)

        # 添加分隔符
        self.command_bar.addSeparator()

        self.output_mode = ComboBox(self)
        self.output_mode.setAccessibleName("输出内容")
        self.output_mode.setMinimumWidth(156)
        self.output_mode.addItems(["视频与字幕", "仅字幕"])
        self.output_mode.currentIndexChanged.connect(
            lambda index: self.on_need_video_action_triggered(index == 0)
        )

        # 添加打开文件夹按钮
        folder_action = Action(FIF.FOLDER, "", triggered=self.open_video_folder)
        folder_action.setToolTip(self.tr("打开输出文件夹"))
        self.command_bar.addAction(folder_action)

    def setup_style(self):
        self.command_container.setAttribute(Qt.WA_StyledBackground)

    def setup_signals(self):
        cfg.need_video.valueChanged.connect(self.on_need_video_changed)
        # 文件选择相关信号
        self.subtitle_button.clicked.connect(self.choose_subtitle_file)
        self.video_button.clicked.connect(self.choose_video_file)

        # 合成和文件夹相关信号
        self.synthesize_button.clicked.connect(
            lambda: self.start_video_synthesis(need_create_task=True)
        )

        # 全局 signalBus
        signalBus.need_video_changed.connect(self.on_need_video_changed)
        signalBus.video_quality_changed.connect(self.on_video_quality_changed)
        signalBus.subtitle_render_mode_changed.connect(self.on_render_mode_changed_external)

    def set_value(self):
        """设置初始值"""
        self.on_need_video_changed(cfg.need_video.value)
        self.video_quality_button.setText(cfg.video_quality.value.value)

        # 设置样式相关初始值
        self.render_mode_button.setText(cfg.subtitle_render_mode.value.value)
        self._update_synthesis_controls_state()

    def on_soft_subtitle_action_triggered(self, checked: bool):
        """处理软字幕按钮点击"""
        if checked and self.use_style_toggle.is_checked():
            self.use_style_toggle.set_checked(False)

    def on_need_video_action_triggered(self, checked: bool):
        """处理视频合成按钮点击（更新配置+显示InfoBar）"""
        cfg.set(cfg.need_video, checked)
        self._update_synthesis_controls_state()

    def on_need_video_changed(self, checked: bool):
        """处理外部视频合成配置变更（仅更新UI状态）"""
        self.output_mode.blockSignals(True)
        self.output_mode.setCurrentIndex(0 if checked else 1)
        self.output_mode.blockSignals(False)
        self._update_synthesis_controls_state()

    def on_video_quality_action_changed(self, quality_text: str):
        """处理质量选择"""
        # 根据文本找到对应的枚举
        quality_enum = None
        for e in VideoQualityEnum:
            if e.value == quality_text:
                quality_enum = e
                break

        if quality_enum is None:
            return

        cfg.set(cfg.video_quality, quality_enum)
        self.video_quality_button.setText(quality_text)

    def on_video_quality_changed(self, quality_text: str):
        """处理外部质量配置变更（仅更新UI状态）"""
        self.video_quality_button.setText(quality_text)

    def on_use_style_action_triggered(self, checked: bool):
        """处理使用样式开关点击"""
        if checked and self.soft_subtitle_toggle.is_checked():
            self.soft_subtitle_toggle.set_checked(False)

    def on_use_style_changed(self, _checked: bool):
        """处理使用样式配置变更（更新依赖控件）"""
        self._update_style_controls_state()

    def on_render_mode_changed(self, mode_text: str):
        """处理渲染模式选择（本界面触发）"""
        mode_enum = None
        for e in SubtitleRenderModeEnum:
            if e.value == mode_text:
                mode_enum = e
                break
        if mode_enum:
            cfg.set(cfg.subtitle_render_mode, mode_enum)
            self.render_mode_button.setText(mode_text)
            signalBus.subtitle_render_mode_changed.emit(mode_text)

    def on_render_mode_changed_external(self, mode_text: str):
        """处理外部渲染模式变更（仅更新 UI）"""
        self.render_mode_button.setText(mode_text)

    def _update_synthesis_controls_state(self):
        """更新所有合成相关控件的启用/禁用状态"""
        need_video = cfg.need_video.value

        # 合成视频关闭时，禁用所有相关选项
        self.soft_subtitle_toggle.set_enabled(need_video)
        self.use_style_toggle.set_enabled(need_video)
        self.video_quality_button.setEnabled(need_video)

        # 渲染模式按钮需要同时满足：合成视频开启 且 使用样式开启
        self._update_style_controls_state()

    def _update_style_controls_state(self):
        """更新样式相关控件的启用/禁用状态"""
        need_video = cfg.need_video.value
        use_style = self.use_style_toggle.is_checked()
        # 渲染模式按钮：需要合成视频开启 且 使用样式开启
        self.render_mode_button.setEnabled(need_video and use_style)

    def choose_subtitle_file(self):
        # 构建文件过滤器
        subtitle_formats = " ".join(f"*.{fmt.value}" for fmt in SupportedSubtitleFormats)
        filter_str = f"{self.tr('字幕文件')} ({subtitle_formats})"

        file_path, _ = QFileDialog.getOpenFileName(self, self.tr("选择字幕文件"), "", filter_str)
        if file_path:
            self.subtitle_input.setText(file_path)

    def choose_video_file(self):
        # 构建文件过滤器
        video_formats = " ".join(f"*.{fmt.value}" for fmt in SupportedVideoFormats)
        filter_str = f"{self.tr('视频文件')} ({video_formats})"

        file_path, _ = QFileDialog.getOpenFileName(self, self.tr("选择视频文件"), "", filter_str)
        if file_path:
            self.video_input.setText(file_path)

    def create_task(self):
        subtitle_file = self.subtitle_input.text()
        video_file = self.video_input.text()
        if not subtitle_file or not video_file:
            InfoBar.error(
                self.tr("错误"),
                self.tr("请选择字幕文件和视频文件"),
                duration=INFOBAR_DURATION_ERROR,
                position=InfoBarPosition.TOP,
                parent=self,
            )
            return None
        return TaskFactory.create_synthesis_task(video_file, subtitle_file)

    def set_task(self, task: SynthesisTask):
        self.task = task
        self.update_info()

    def update_info(self):
        if self.task:
            self.video_input.setText(self.task.video_path)
            self.subtitle_input.setText(self.task.subtitle_path)

    def _confirm_overwrite(self, task: SynthesisTask) -> tuple[bool, bool]:
        config = task.synthesis_config
        if not config or not config.need_video or not task.output_path:
            return True, False
        if not Path(task.output_path).exists():
            return True, False
        if not confirm_overwrite(self, [task.output_path]):
            return False, False
        return True, True

    def start_video_synthesis(self, need_create_task=True):
        if need_create_task:
            self.task = self.create_task()
        if not self.task:
            self.synthesize_button.setEnabled(True)
            return

        can_start, overwrite_existing = self._confirm_overwrite(self.task)
        if not can_start:
            self.synthesize_button.setEnabled(True)
            self.status_label.setText(self.tr("已取消合成，现有文件未修改"))
            return

        self.synthesize_button.setEnabled(False)
        self.progress_bar.show()
        self.progress_bar.resume()
        self.progress_bar.reset()
        self.video_synthesis_thread = VideoSynthesisThread(
            self.task, overwrite_existing=overwrite_existing
        )
        self.video_synthesis_thread.finished.connect(self.on_video_synthesis_finished)
        self.video_synthesis_thread.progress.connect(self.on_video_synthesis_progress)
        self.video_synthesis_thread.error.connect(self.on_video_synthesis_error)
        self.video_synthesis_thread.start()

    def process(self):
        self.start_video_synthesis(need_create_task=False)

    def on_video_synthesis_finished(self, task):
        self.synthesize_button.setEnabled(True)
        self.progress_bar.setValue(100)
        self.open_video_folder()
        InfoBar.success(
            self.tr("成功"),
            self.tr("视频合成已完成"),
            duration=INFOBAR_DURATION_SUCCESS,
            position=InfoBarPosition.TOP,
            parent=self,
        )

    def on_video_synthesis_progress(self, progress, message):
        self.progress_bar.setValue(progress)
        self.status_label.setText(message)

    def on_video_synthesis_error(self, error):
        self.synthesize_button.setEnabled(True)
        self.progress_bar.error()
        InfoBar.error(
            self.tr("错误"),
            str(error),
            duration=INFOBAR_DURATION_ERROR,
            position=InfoBarPosition.TOP,
            parent=self,
        )

    def open_video_folder(self):
        if self.task and self.task.output_path:
            file_path = Path(self.task.output_path)
            target_dir = str(
                file_path.parent
                if file_path.exists()
                else (
                    Path(str(self.task.video_path)).parent
                    if self.task.video_path
                    else file_path.parent
                )
            )
            # Cross-platform folder opening
            open_folder(target_dir)
        else:
            InfoBar.warning(
                self.tr("警告"),
                self.tr("没有可用的视频文件夹"),
                duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP,
                parent=self,
            )

    def dragEnterEvent(self, event):
        """拖拽进入事件处理"""
        event.accept() if event.mimeData().hasUrls() else event.ignore()

    def dropEvent(self, event: QDropEvent):
        """拖拽放下事件处理"""
        files = [u.toLocalFile() for u in event.mimeData().urls()]
        for file_path in files:
            if not os.path.isfile(file_path):
                continue

            file_ext = os.path.splitext(file_path)[1][1:].lower()

            # 检查文件格式是否支持
            if file_ext in {fmt.value for fmt in SupportedSubtitleFormats}:
                self.subtitle_input.setText(file_path)
                InfoBar.success(
                    self.tr("导入成功"),
                    self.tr("字幕文件已放入输入框"),
                    duration=INFOBAR_DURATION_SUCCESS,
                    parent=self,
                )
                break
            elif file_ext in {fmt.value for fmt in SupportedVideoFormats}:
                self.video_input.setText(file_path)
                InfoBar.success(
                    self.tr("导入成功"),
                    self.tr("视频文件已输入框"),
                    duration=INFOBAR_DURATION_SUCCESS,
                    parent=self,
                )
                break
            else:
                InfoBar.error(
                    self.tr("格式错误") + file_ext,
                    self.tr("请拖入视频或者字幕文件"),
                    duration=INFOBAR_DURATION_ERROR,
                    parent=self,
                )


if __name__ == "__main__":
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)  # type: ignore
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)  # type: ignore

    app = QApplication(sys.argv)
    window = VideoSynthesisInterface()
    window.resize(600, 400)  # 设置窗口大小
    window.show()
    sys.exit(app.exec_())

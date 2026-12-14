# -*- coding: utf-8 -*-
import os
import sys
from urllib.parse import urlparse

from PyQt5.QtCore import QStandardPaths, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    FluentIcon,
    InfoBar,
    LineEdit,
    PrimaryPushButton,
    ProgressBar,
    PushButton,
    ScrollArea,
)

from videocaptioner.config import APPDATA_PATH
from videocaptioner.core.constant import (
    INFOBAR_DURATION_ERROR,
    INFOBAR_DURATION_INFO,
    INFOBAR_DURATION_WARNING,
)
from videocaptioner.core.entities import (
    SupportedAudioFormats,
    SupportedVideoFormats,
    get_transcribe_model_display_name,
)
from videocaptioner.core.utils.platform_utils import get_available_transcribe_models
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import (
    absolute_path,
    subtitle_outputs,
    transcription_outputs,
)
from videocaptioner.ui.common.studio_theme import GlassPanel, label, studio_icon
from videocaptioner.ui.components.file_location_panel import FileLocationPanel
from videocaptioner.ui.components.option_controls import ConfigCheckBox, ConfigCombo, option_field
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.video_download_thread import VideoDownloadThread
from videocaptioner.ui.view.log_window import LogWindow


class TaskCreationInterface(QWidget):
    """
    任务创建界面类，用于创建和配置任务。
    """

    stageRequested = pyqtSignal(int)
    finished = pyqtSignal(str)  # 该信号用于在任务创建完成后通知主窗口

    def __init__(self, parent=None):
        super().__init__(parent)
        self.task = None
        self.log_window = None
        self._busy = False

        self.setObjectName("TaskCreationInterface")
        self.setAttribute(Qt.WA_StyledBackground, True)  # type: ignore
        self.setAcceptDrops(True)

        self.setup_ui()
        self.setup_values()
        self.setup_signals()

    def setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = ScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.content = QWidget()
        scroll.setAlignment(Qt.AlignHCenter)
        scroll.setWidget(self.content)
        outer.addWidget(scroll)
        self.main_layout = QVBoxLayout(self.content)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(16)
        self.main_layout.addStretch(1)
        self.setup_search_layout()
        self.locations = FileLocationPanel(self)
        self.main_layout.addWidget(self.locations)
        cfg.output_dir.valueChanged.connect(self.refresh_locations)
        cfg.work_dir.valueChanged.connect(self.refresh_locations)
        cfg.need_translate.valueChanged.connect(self.refresh_locations)
        cfg.translator_service.valueChanged.connect(self.refresh_locations)
        cfg.transcribe_output_format.valueChanged.connect(self.refresh_locations)
        cfg.need_video.valueChanged.connect(self.refresh_locations)
        self.setup_status_layout()
        self.setup_info_label()
        self.main_layout.addStretch(1)

    def setup_search_layout(self):
        self.upload_card = GlassPanel(self.content, radius=20)
        card_layout = QVBoxLayout(self.upload_card)
        card_layout.setContentsMargins(20, 20, 20, 20)
        card_layout.setSpacing(16)
        self.upload_card.setMinimumHeight(184)
        self.upload_card.setMaximumHeight(220)
        self.upload_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        card_layout.addStretch(1)
        heading = QHBoxLayout()
        self.drop_icon = QLabel(self.upload_card)
        self.drop_icon.setObjectName('dropIcon')
        self.drop_icon.setFixedSize(36, 36)
        heading.addStretch()
        heading.addWidget(self.drop_icon)
        self.drop_label = label('导入素材', 'cardTitle')
        heading.addWidget(self.drop_label)
        heading.addStretch()
        self.browse_button = PushButton(FluentIcon.FOLDER_ADD, '选择文件', self)
        card_layout.addLayout(heading)
        self.search_input = LineEdit(self)
        self.search_input.setAccessibleName('文件路径或在线视频链接')
        self.search_input.setPlaceholderText('拖入音视频，或粘贴文件路径 / 视频链接')
        self.search_input.setToolTip('支持本地音视频和在线视频链接')
        self.search_input.setFixedHeight(40)
        self.search_input.setClearButtonEnabled(True)
        card_layout.addStretch(1)
        source_row = QHBoxLayout()
        source_row.setSpacing(10)
        source_row.addWidget(self.search_input, 1)
        source_row.addWidget(self.browse_button)
        card_layout.addLayout(source_row)
        self.main_layout.addWidget(self.upload_card, 1)
        self.options_card = GlassPanel(self.content, radius=20)
        options = QVBoxLayout(self.options_card)
        options.setContentsMargins(20, 16, 20, 16)
        options.setSpacing(16)
        top = QHBoxLayout()
        self.flow_mode = ConfigCombo(cfg.workflow_mode, [('逐步确认', 'review'), ('自动完成', 'auto')], self)
        self.flow_mode.setToolTip('逐步确认：转录后编辑字幕，再导出。自动完成：连续执行全部步骤。')
        self.output_mode = ConfigCombo(cfg.need_video, [('字幕视频', True), ('仅字幕文件', False)], self)
        self.model_combo = ConfigCombo(cfg.transcribe_model, [(get_transcribe_model_display_name(m), m) for m in get_available_transcribe_models()], self)
        for title, control in [('处理方式', self.flow_mode), ('最终输出', self.output_mode), ('识别引擎', self.model_combo)]:
            top.addWidget(option_field(title, control), 1)
        options.addLayout(top)
        bottom = QHBoxLayout()
        self.optimize_check = ConfigCheckBox('校正', cfg.need_optimize, self)
        self.split_check = ConfigCheckBox('自动断句', cfg.need_split, self)
        self.translate_check = ConfigCheckBox('翻译', cfg.need_translate, self)
        for control in (self.optimize_check, self.split_check, self.translate_check):
            bottom.addWidget(control)
        self.language_combo = ConfigCombo(cfg.target_language, [(v.value, v) for v in cfg.target_language.validator.options], self)
        self.language_combo.setAccessibleName('译文语言')
        self.language_combo.setFixedWidth(150)
        self.language_combo.setEnabled(cfg.need_translate.value)
        cfg.need_translate.valueChanged.connect(self._sync_translation)
        bottom.addWidget(self.language_combo)
        bottom.addStretch()
        options.addLayout(bottom)
        self.main_layout.addWidget(self.options_card)
        self.refresh_theme()

    def setup_status_layout(self):
        self.status_label = label("准备就绪", "muted")
        self.progress_bar = ProgressBar(self)
        self.status_label.hide()
        self.progress_bar.hide()
        self.main_layout.addWidget(self.status_label)
        self.main_layout.addWidget(self.progress_bar)

    def _sync_translation(self, enabled):
        self.language_combo.setEnabled(enabled)

    def setup_info_label(self):
        bottom = QHBoxLayout()
        self.settings_button = PushButton(FluentIcon.SETTING, '模型与服务', self)
        self.settings_button.clicked.connect(self.open_settings)
        bottom.addWidget(self.settings_button)
        self.log_button = PushButton(FluentIcon.DOCUMENT, '日志', self)
        bottom.addWidget(self.log_button)
        bottom.addStretch()
        self.start_button = PrimaryPushButton(FluentIcon.PLAY, '开始转录', self)
        self.start_button.setFixedHeight(40)
        self.start_button.setMinimumWidth(144)
        self.start_button.setEnabled(False)
        bottom.addWidget(self.start_button)
        self.main_layout.addLayout(bottom)
        self.refresh_summary()

    def open_settings(self):
        window = self.window()
        window.settingInterface.show_section('services')
        window.switchTo(window.settingInterface)

    def refresh_summary(self, *args):
        if hasattr(self, 'start_button'):
            self.start_button.setText('开始转录' if cfg.workflow_mode.value == 'review' else '开始处理')

    def setup_signals(self):
        for item in [
            cfg.transcribe_model,
            cfg.need_optimize,
            cfg.need_translate,
            cfg.need_split,
            cfg.soft_subtitle,
            cfg.need_video,
        ]:
            item.valueChanged.connect(self.refresh_summary)
        self.browse_button.clicked.connect(self.choose_media_file)
        cfg.workflow_mode.valueChanged.connect(self.refresh_summary)
        self.start_button.clicked.connect(self.on_start_clicked)
        self.search_input.returnPressed.connect(self.on_start_clicked)
        self.search_input.textChanged.connect(self.on_search_input_changed)
        self.log_button.clicked.connect(self.show_log_window)

    def setup_values(self):
        self.search_input.setText("")
        self.refresh_locations()

    def choose_media_file(self):
        desktop_path = QStandardPaths.writableLocation(QStandardPaths.DesktopLocation)
        video_formats = " ".join(f"*.{fmt.value}" for fmt in SupportedVideoFormats)
        audio_formats = " ".join(f"*.{fmt.value}" for fmt in SupportedAudioFormats)
        filter_str = f"媒体文件 ({video_formats} {audio_formats});;视频文件 ({video_formats});;音频文件 ({audio_formats})"
        file_path, _ = QFileDialog.getOpenFileName(self, "选择媒体文件", desktop_path, filter_str)
        if file_path:
            self.search_input.setText(file_path)

    def set_busy(self, running):
        self._busy = running
        for control in (self.search_input, self.browse_button, self.options_card):
            control.setEnabled(not running)
        self.locations.set_busy(running)
        self.on_search_input_changed()

    def on_start_clicked(self):
        if not self._busy and self.search_input.text().strip():
            self.process()

    def on_search_input_changed(self):
        self.refresh_locations()
        source = self.search_input.text().strip().strip('"')
        self.start_button.setEnabled(not self._busy and (os.path.isfile(source) or self._is_valid_url(source)))
        self.drop_label.setText('已选择素材' if os.path.isfile(source) else '导入素材')
        self.drop_label.setToolTip(os.path.basename(source) if os.path.isfile(source) else '')
        audio = os.path.isfile(source) and source.lower().endswith(tuple('.' + f.value for f in SupportedAudioFormats))
        self.output_mode.setEnabled(not audio)
        self.output_mode.setToolTip('音频仅输出字幕文件' if audio else '')
        if audio:
            cfg.set(cfg.need_video, False)

    def refresh_locations(self, *args):
        source = self.search_input.text().strip().strip('"')
        if os.path.isfile(source):
            trans = TaskFactory.create_transcribe_task(source, need_next_task=True)
            sub = TaskFactory.create_subtitle_task(trans.output_path, source, need_next_task=True)
            outputs = subtitle_outputs(sub) + transcription_outputs(trans)
            if cfg.need_video.value:
                outputs.insert(0, TaskFactory.create_synthesis_task(source, sub.output_path).output_path)
            self.locations.set_inputs([source])
            self.locations.set_outputs(outputs)
        else:
            self.locations.set_inputs([])
            self.locations.set_outputs([], note=f"结果保存目录：{absolute_path(cfg.output_dir.value)}。在线视频下载到：{absolute_path(cfg.work_dir.value)}；下载后显示具体文件名。")

    def refresh_theme(self):
        self.drop_icon.setPixmap(studio_icon(FluentIcon.VIDEO, size=32).pixmap(32, 32))

    def _set_drag_active(self, active):
        self.upload_card.setProperty("dragActive", active)
        self.upload_card.style().unpolish(self.upload_card)
        self.upload_card.style().polish(self.upload_card)
        self.upload_card.update()

    def dragLeaveEvent(self, event):
        self._set_drag_active(False)
        event.accept()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            self._set_drag_active(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        self._set_drag_active(False)
        if self._busy:
            return
        files = [u.toLocalFile() for u in event.mimeData().urls()]
        for file_path in files:
            if not os.path.isfile(file_path):
                continue

            file_ext = os.path.splitext(file_path)[1][1:].lower()

            # 检查文件格式是否支持
            supported_formats = {fmt.value for fmt in SupportedVideoFormats} | {
                fmt.value for fmt in SupportedAudioFormats
            }
            is_supported = file_ext in supported_formats

            if is_supported:
                self.search_input.setText(file_path)
                self.status_label.setText(self.tr("导入成功"))
                event.acceptProposedAction()
                break
            else:
                InfoBar.error(
                    self.tr("格式错误") + file_ext,
                    self.tr("不支持该文件格式"),
                    duration=INFOBAR_DURATION_ERROR,
                    parent=self,
                )

    def create_task(self):
        search_input = self.search_input.text().strip().strip('"').strip('"')
        if os.path.isfile(search_input):
            self._process_file(search_input)
        elif self._is_valid_url(search_input):
            self._process_url(search_input)
        else:
            InfoBar.error(
                self.tr("错误"),
                self.tr("请输入有效的文件路径或视频URL"),
                duration=INFOBAR_DURATION_ERROR,
                parent=self,
            )

    def _is_valid_url(self, url):
        try:
            result = urlparse(url)
            return result.scheme in ("http", "https") and bool(result.netloc)
        except ValueError:
            return False

    def _process_file(self, file_path):
        self.finished.emit(file_path)

    def _process_url(self, url):
        if self._busy:
            return
        self.set_busy(True)
        # 检测 cookies.txt 文件
        cookiefile_path = APPDATA_PATH / "cookies.txt"
        if not cookiefile_path.exists():
            InfoBar.warning(
                self.tr("警告"),
                self.tr("建议根据文档配置cookies.txt文件，以可以下载高清视频"),
                duration=INFOBAR_DURATION_WARNING,
                parent=self,
            )

        # 创建视频下载线程
        self.video_download_thread = VideoDownloadThread(url, str(cfg.work_dir.value))
        self.video_download_thread.finished.connect(self.on_video_download_finished)
        self.video_download_thread.progress.connect(self.on_create_task_progress)
        self.video_download_thread.error.connect(self.on_create_task_error)
        self.video_download_thread.start()

        InfoBar.info(
            self.tr("开始下载"),
            self.tr("开始下载视频..."),
            duration=INFOBAR_DURATION_INFO,
            parent=self,
        )

    def on_video_download_finished(self, video_file_path):
        self.set_busy(False)
        self.progress_bar.hide()
        self.status_label.hide()
        if video_file_path:
            self.search_input.setText(absolute_path(video_file_path))
            self.finished.emit(video_file_path)
        else:
            self.on_create_task_error('视频下载失败')

    def on_create_task_progress(self, value, status):
        self.progress_bar.show()
        self.status_label.show()
        self.progress_bar.setValue(value)
        self.status_label.setText(status)

    def on_create_task_error(self, error):
        self.set_busy(False)
        self.progress_bar.hide()
        self.status_label.hide()
        InfoBar.error(
            self.tr("错误"),
            self.tr(error),
            duration=INFOBAR_DURATION_ERROR,
            parent=self,
        )

    def set_task(self, task):
        self.task = task
        self.update_info()

    def update_info(self):
        if self.task:
            self.search_input.setText(self.task.file_path)

    def process(self):
        search_input = self.search_input.text().strip()

        if os.path.isfile(search_input):
            self._process_file(search_input)
        elif self._is_valid_url(search_input):
            self._process_url(search_input)
        else:
            InfoBar.error(
                self.tr("错误"),
                self.tr("请输入音视频文件路径或URL"),
                duration=INFOBAR_DURATION_ERROR,
                parent=self,
            )

    def show_log_window(self):
        """显示日志窗口"""
        if self.log_window is None:
            self.log_window = LogWindow()
        if self.log_window.isHidden():
            self.log_window.show()
        else:
            self.log_window.activateWindow()


if __name__ == "__main__":
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)  # type: ignore
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)  # type: ignore

    app = QApplication(sys.argv)
    window = TaskCreationInterface()
    window.show()
    sys.exit(app.exec_())

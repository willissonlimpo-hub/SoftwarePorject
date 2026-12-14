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
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    FluentIcon,
    InfoBar,
    InfoBarPosition,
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
    INFOBAR_DURATION_SUCCESS,
    INFOBAR_DURATION_WARNING,
)
from videocaptioner.core.entities import (
    SupportedAudioFormats,
    SupportedVideoFormats,
    get_transcribe_model_display_name,
)
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import (
    absolute_path,
    subtitle_outputs,
    transcription_outputs,
)
from videocaptioner.ui.common.studio_theme import GlassPanel, label, studio_icon
from videocaptioner.ui.components.file_location_panel import FileLocationPanel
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
        self.content.setMaximumWidth(860)
        scroll.setAlignment(Qt.AlignHCenter)
        scroll.setWidget(self.content)
        outer.addWidget(scroll)
        self.main_layout = QVBoxLayout(self.content)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(16)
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

    def setup_search_layout(self):
        self.main_layout.addSpacing(20)
        self.upload_card = GlassPanel(self.content, radius=24)
        self.upload_card.setMinimumHeight(360)
        self.upload_card.setMaximumHeight(400)
        card_layout = QVBoxLayout(self.upload_card)
        card_layout.setContentsMargins(24, 32, 24, 24)
        card_layout.setSpacing(16)
        card_layout.addStretch(1)
        self.drop_icon = QLabel(self.upload_card)
        self.drop_icon.setObjectName("dropIcon")
        self.drop_icon.setAlignment(Qt.AlignCenter)
        self.drop_icon.setFixedSize(72, 72)
        card_layout.addWidget(self.drop_icon, 0, Qt.AlignHCenter)
        self.drop_label = label("导入音视频", "pageTitle")
        self.drop_label.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(self.drop_label)
        self.upload_desc = label("MP4 · MOV · MKV · MP3 · WAV", "caption")
        self.upload_desc.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(self.upload_desc)
        self.browse_button = PushButton(FluentIcon.FOLDER_ADD, "选择文件", self)
        self.browse_button.setFixedHeight(40)
        card_layout.addWidget(self.browse_button, 0, Qt.AlignHCenter)
        card_layout.addStretch(1)
        card_layout.addSpacing(16)
        self.search_layout = QHBoxLayout()
        self.search_layout.setSpacing(12)
        self.search_input = LineEdit(self)
        self.search_input.setAccessibleName("文件路径或在线视频链接")
        self.search_input.setPlaceholderText("文件路径或视频链接")
        self.search_input.setFixedHeight(42)
        self.search_input.setClearButtonEnabled(True)
        self.start_button = PrimaryPushButton(FluentIcon.PLAY, "开始处理", self)
        self.start_button.setFixedHeight(42)
        self.start_button.setEnabled(False)
        self.search_layout.addWidget(self.search_input, 1)
        self.search_layout.addWidget(self.start_button)
        card_layout.addLayout(self.search_layout)
        self.main_layout.addWidget(self.upload_card)
        self.refresh_theme()

    def setup_status_layout(self):
        self.status_label = label("准备就绪", "muted")
        self.progress_bar = ProgressBar(self)
        self.status_label.hide()
        self.progress_bar.hide()
        self.main_layout.addWidget(self.status_label)
        self.main_layout.addWidget(self.progress_bar)

    def setup_info_label(self):
        bottom = QHBoxLayout()
        bottom.setContentsMargins(8, 0, 8, 0)
        bottom.setSpacing(16)
        self.summary_values = []
        for name in ["识别引擎", "字幕处理", "输出方式"]:
            value = label("", "caption")
            value.setToolTip(name)
            self.summary_values.append(value)
            bottom.addWidget(value)
        self.refresh_summary()
        bottom.addStretch(1)
        self.settings_button = PushButton(FluentIcon.SETTING, "设置", self)
        self.settings_button.clicked.connect(
            lambda: self.window().switchTo(self.window().settingInterface)
        )
        bottom.addWidget(self.settings_button)
        self.log_button = PushButton(FluentIcon.DOCUMENT, "运行日志", self)
        bottom.addWidget(self.log_button)
        self.main_layout.addLayout(bottom)
        self.main_layout.addStretch(1)

    def refresh_summary(self, *args):
        self.summary_values[0].setText(
            get_transcribe_model_display_name(cfg.transcribe_model.value)
        )
        processing = []
        if cfg.need_optimize.value:
            processing.append("智能优化")
        if cfg.need_translate.value:
            processing.append("翻译")
        if cfg.need_split.value:
            processing.append("自动断句")
        self.summary_values[1].setText(" · ".join(processing) or "保留原始字幕")
        output = "软字幕视频" if cfg.soft_subtitle.value else "字幕压制视频"
        self.summary_values[2].setText(output if cfg.need_video.value else "仅导出字幕")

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

    def on_start_clicked(self):
        if self.search_input.text().strip():
            self.process()

    def on_search_input_changed(self):
        self.refresh_locations()
        source = self.search_input.text().strip()
        self.start_button.setEnabled(bool(source))
        self.drop_label.setText(
            os.path.basename(source) if os.path.isfile(source) else "导入音视频"
        )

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
        self.drop_icon.setPixmap(studio_icon(FluentIcon.VIDEO, size=72).pixmap(72, 72))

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
        search_input = self.search_input.text().strip()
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
        """视频下载完成的回调函数"""
        if video_file_path:
            self.search_input.setText(absolute_path(video_file_path))
            self.finished.emit(video_file_path)
            InfoBar.success(
                self.tr("下载成功"),
                self.tr("视频下载完成，开始自动处理..."),
                duration=INFOBAR_DURATION_SUCCESS,
                position=InfoBarPosition.BOTTOM,
                parent=self.parent(),
            )
        else:
            InfoBar.error(
                self.tr("错误"),
                self.tr("视频下载失败"),
                duration=INFOBAR_DURATION_ERROR,
                parent=self,
            )

    def on_create_task_progress(self, value, status):
        self.progress_bar.show()
        self.status_label.show()
        self.progress_bar.setValue(value)
        self.status_label.setText(status)

    def on_create_task_error(self, error):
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

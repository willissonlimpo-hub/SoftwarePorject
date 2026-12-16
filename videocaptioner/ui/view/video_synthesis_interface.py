"""Video export with explicit, mutually exclusive subtitle modes."""
import os
from pathlib import Path

from PyQt5.QtCore import Qt, QUrl, pyqtSignal
from PyQt5.QtWidgets import QFileDialog, QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import ComboBox, InfoBar, LineEdit, PrimaryPushButton, ProgressBar, PushButton
from qfluentwidgets import FluentIcon as FIF

from videocaptioner.core.entities import (
    SubtitleRenderModeEnum,
    SupportedSubtitleFormats,
    SupportedVideoFormats,
    SynthesisTask,
    VideoQualityEnum,
)
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.signal_bus import signalBus
from videocaptioner.ui.common.studio_theme import GlassPanel, label
from videocaptioner.ui.components.file_location_panel import FileLocationPanel
from videocaptioner.ui.components.option_controls import ConfigCombo, option_field
from videocaptioner.ui.components.OverwriteConfirmDialog import confirm_overwrite
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.video_synthesis_thread import VideoSynthesisThread


class VideoSynthesisInterface(QWidget):
    finished = pyqtSignal()
    failed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('VideoSynthesisInterface')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAcceptDrops(True)
        self.task = None
        self._locations_complete = False
        self._running = False
        self.setup_ui()
        self.setup_signals()
        self.sync_options()
        self.refresh_locations()

    def setup_ui(self):
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(16)
        self.main_layout.addStretch(1)
        self.config_card = GlassPanel(self)
        sources = QVBoxLayout(self.config_card)
        sources.setContentsMargins(20, 20, 20, 20)
        sources.setSpacing(12)
        sources.addWidget(label('合成素材', 'cardTitle'))
        self.video_input, self.video_button = self._source_row(sources, '视频', self.choose_video_file)
        self.subtitle_input, self.subtitle_button = self._source_row(sources, '字幕', self.choose_subtitle_file)
        self.main_layout.addWidget(self.config_card)
        self.options_card = GlassPanel(self)
        options = QVBoxLayout(self.options_card)
        options.setContentsMargins(20, 16, 20, 16)
        options.setSpacing(16)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.output_mode = ConfigCombo(cfg.need_video, [('字幕视频', True), ('仅字幕文件', False)], self)
        self.subtitle_mode = ComboBox(self)
        self.subtitle_mode.addItems(['可关闭字幕', '压制字幕 · ASS', '压制字幕 · 圆角背景'])
        self.subtitle_mode.setToolTip('可关闭字幕：保留原视频编码，字幕可在播放器中关闭。压制字幕：将字幕和样式写入画面。')
        self.quality_combo = ConfigCombo(cfg.video_quality, [(v.value, v) for v in VideoQualityEnum], self)
        self.quality_combo.setToolTip('仅对压制字幕的视频编码生效')
        for title, control in [('输出内容', self.output_mode), ('字幕方式', self.subtitle_mode), ('视频质量', self.quality_combo)]:
            row.addWidget(option_field(title, control), 1)
        self.style_button = PushButton(FIF.PALETTE, '编辑样式', self)
        self.style_button.clicked.connect(self.open_style_editor)
        self.style_button.setToolTip('编辑压制字幕的字体、颜色和背景')
        row.addWidget(option_field('字幕外观', self.style_button))
        options.addLayout(row)
        self.main_layout.addWidget(self.options_card)
        self.locations = FileLocationPanel(self)
        self.main_layout.addWidget(self.locations)
        footer = QHBoxLayout()
        footer.setSpacing(12)
        self.status_label = label('待导入', 'caption')
        self.progress_bar = ProgressBar(self)
        self.progress_bar.hide()
        self.synthesize_button = PrimaryPushButton(FIF.VIDEO, '导出视频', self)
        self.synthesize_button.setFixedHeight(40)
        self.synthesize_button.setMinimumWidth(144)
        footer.addWidget(self.status_label)
        footer.addWidget(self.progress_bar, 1)
        footer.addStretch()
        self.play_result_button = PushButton(FIF.PLAY, "播放结果", self)
        self.play_result_button.setEnabled(False)
        self.play_result_button.clicked.connect(self.play_result)
        self._result_path = None
        footer.addWidget(self.play_result_button)
        footer.addWidget(self.synthesize_button)
        self.main_layout.addLayout(footer)
        self.main_layout.addStretch(1)

    def _source_row(self, layout, title, callback):
        row = QHBoxLayout()
        row.setSpacing(12)
        caption = label(title, 'caption')
        caption.setFixedWidth(32)
        row.addWidget(caption)
        edit = LineEdit(self)
        edit.setPlaceholderText('选择' + title + '文件')
        edit.setAccessibleName(title + '文件路径')
        row.addWidget(edit, 1)
        button = PushButton(FIF.FOLDER, '选择文件', self)
        button.clicked.connect(callback)
        row.addWidget(button)
        layout.addLayout(row)
        return edit, button

    def setup_signals(self):
        self.video_input.textChanged.connect(self._source_changed)
        self.subtitle_input.textChanged.connect(self._source_changed)
        self.synthesize_button.clicked.connect(lambda: self.start_video_synthesis(True))
        self.subtitle_mode.currentIndexChanged.connect(self.choose_subtitle_mode)
        for item in (cfg.output_dir, cfg.need_video, cfg.soft_subtitle, cfg.subtitle_render_mode, cfg.video_quality, cfg.use_subtitle_style):
            item.valueChanged.connect(self._settings_changed)
        signalBus.need_video_changed.connect(lambda value: cfg.set(cfg.need_video, value))
        signalBus.subtitle_render_mode_changed.connect(lambda value: cfg.set(cfg.subtitle_render_mode, SubtitleRenderModeEnum(value)))

    def sync_options(self, *args):
        mode = 0 if cfg.soft_subtitle.value else (2 if cfg.subtitle_render_mode.value == SubtitleRenderModeEnum.ROUNDED_BG else 1)
        self.subtitle_mode.blockSignals(True)
        self.subtitle_mode.setCurrentIndex(mode)
        self.subtitle_mode.blockSignals(False)
        video = cfg.need_video.value
        hard = video and mode != 0
        self.subtitle_mode.setEnabled(video and not self._running)
        self.quality_combo.setEnabled(hard and not self._running)
        self.style_button.setEnabled(hard and not self._running)
        self.video_input.setEnabled(video and not self._running)
        self.video_button.setEnabled(video and not self._running)
        self.synthesize_button.setText('正在导出' if self._running else ('导出视频' if video else '查看字幕'))
        self._update_ready()

    def choose_subtitle_mode(self, index):
        cfg.set(cfg.soft_subtitle, index == 0)
        cfg.set(cfg.use_subtitle_style, index != 0)
        if index != 0:
            cfg.set(cfg.subtitle_render_mode, SubtitleRenderModeEnum.ROUNDED_BG if index == 2 else SubtitleRenderModeEnum.ASS_STYLE)
        self.sync_options()

    def _source_changed(self, *args):
        if self._running:
            return
        self._locations_complete = False
        self.task = None
        self.refresh_locations()
        self._update_ready()

    def _settings_changed(self, *args):
        self.sync_options()
        if self._running or self._locations_complete:
            return
        if not (self.task and self.task.need_next_task):
            self.task = None
        self.refresh_locations()

    def _update_ready(self):
        subtitle = Path(self.subtitle_input.text().strip().strip('"')).is_file()
        video = Path(self.video_input.text().strip().strip('"')).is_file()
        ready = subtitle and (video or not cfg.need_video.value)
        self.synthesize_button.setEnabled(ready and not self._running)
        if not self._running and not self._locations_complete:
            self.status_label.setText('准备导出' if ready and cfg.need_video.value else '已有字幕文件' if ready else '待导入')

    def refresh_locations(self, *args):
        if self._running or self._locations_complete:
            return
        video = self.video_input.text().strip().strip('"')
        subtitle = self.subtitle_input.text().strip().strip('"')
        self.locations.set_inputs([p for p in (video, subtitle) if p])
        if subtitle and not cfg.need_video.value:
            self.locations.set_outputs([subtitle], note='仅字幕：使用已有字幕文件，不生成视频。')
        elif video and subtitle:
            current = self.task
            root = str(Path(current.output_path).parent.parent) if current and current.need_next_task else None
            task = TaskFactory.create_synthesis_task(video, subtitle, output_dir=root)
            self.locations.set_outputs([task.output_path])
        else:
            self.locations.set_outputs([])

    def _set_running(self, running):
        self._running = running
        self.locations.set_busy(running)
        self.play_result_button.setEnabled(bool(self._result_path and Path(self._result_path).is_file()) and not running)
        self.options_card.setEnabled(not running)
        self.subtitle_input.setEnabled(not running)
        self.subtitle_button.setEnabled(not running)
        self.sync_options()

    def choose_subtitle_file(self):
        extensions = ' '.join('*.' + value.value for value in SupportedSubtitleFormats)
        filename, _ = QFileDialog.getOpenFileName(self, '选择字幕', '', f'字幕 ({extensions})')
        if filename:
            self.subtitle_input.setText(filename)

    def choose_video_file(self):
        extensions = ' '.join('*.' + value.value for value in SupportedVideoFormats)
        filename, _ = QFileDialog.getOpenFileName(self, '选择视频', '', f'视频 ({extensions})')
        if filename:
            self.video_input.setText(filename)

    def open_style_editor(self):
        window = self.window()
        if hasattr(window, 'subtitleStyleInterface'):
            window.switchTo(window.subtitleStyleInterface)

    def create_task(self):
        subtitle = self.subtitle_input.text().strip().strip('"')
        video = self.video_input.text().strip().strip('"')
        if not os.path.isfile(subtitle) or (cfg.need_video.value and not os.path.isfile(video)):
            InfoBar.error('文件不存在', '请重新选择素材。', parent=self, duration=4000)
            return None
        current = self.task
        output_dir = str(Path(current.output_path).parent.parent) if current and current.need_next_task else None
        return TaskFactory.create_synthesis_task(video, subtitle, need_next_task=bool(current and current.need_next_task), task_id=current.task_id if current else None, output_dir=output_dir)

    def set_task(self, task):
        self.video_input.blockSignals(True)
        self.subtitle_input.blockSignals(True)
        self.task = task
        self._locations_complete = False
        self.video_input.setText(task.video_path)
        self.subtitle_input.setText(task.subtitle_path)
        self.video_input.blockSignals(False)
        self.subtitle_input.blockSignals(False)
        self.refresh_locations()
        self.sync_options()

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
        if self._running:
            return
        if need_create_task:
            self.task = self.create_task()
        if not self.task:
            return
        self._locations_complete = False
        if not self.task.synthesis_config.need_video:
            self.on_video_synthesis_finished(self.task)
            self.locations.open_output()
            return
        can_start, overwrite_existing = self._confirm_overwrite(self.task)
        if not can_start:
            self.status_label.setText('已取消导出，现有文件未修改')
            return
        self.locations.set_inputs([self.task.video_path, self.task.subtitle_path])
        self.locations.set_outputs([self.task.output_path])
        self.progress_bar.show()
        self.progress_bar.resume()
        self.progress_bar.reset()
        self._set_running(True)
        self.video_synthesis_thread = VideoSynthesisThread(self.task, overwrite_existing=overwrite_existing)
        self.video_synthesis_thread.finished.connect(self.on_video_synthesis_finished)
        self.video_synthesis_thread.progress.connect(self.on_video_synthesis_progress)
        self.video_synthesis_thread.error.connect(self.on_video_synthesis_error)
        self.video_synthesis_thread.start()

    def process(self):
        self.start_video_synthesis(False)

    def on_video_synthesis_finished(self, task):
        self._locations_complete = True
        self._set_running(False)
        self.progress_bar.hide()
        result = task.output_path if task.synthesis_config.need_video else task.subtitle_path
        self.locations.set_outputs([result], completed=True, note='' if task.synthesis_config.need_video else '已保留字幕文件；本次未生成视频。')
        self._result_path = result if task.synthesis_config.need_video else None
        self.play_result_button.setEnabled(bool(self._result_path and Path(self._result_path).is_file()))
        if self._result_path and task.video_path:
            try:
                from videocaptioner.core.data.session import current_user

                user = current_user()
                project_id = user.resolve_project(task.video_path) if user else None
                if project_id:
                    user.add_output_video(project_id, self._result_path)
            except Exception as error:
                from videocaptioner.core.data.common import DataError

                if isinstance(error, DataError):
                    InfoBar.warning(
                        "项目同步失败",
                        str(error),
                        parent=self,
                        duration=5000,
                    )
        self.status_label.setText("软字幕视频已保存 · 播放时可切换字幕" if task.synthesis_config.need_video and task.synthesis_config.soft_subtitle else ("视频已保存" if task.synthesis_config.need_video else "字幕已就绪"))
        self.finished.emit()

    def on_video_synthesis_progress(self, progress, message):
        self.progress_bar.setValue(progress)
        self.status_label.setText('正在导出 · ' + str(progress) + '%')

    def on_video_synthesis_error(self, error):
        self._set_running(False)
        self.progress_bar.hide()
        self.status_label.setText('导出失败')
        self.failed.emit()
        InfoBar.error('导出失败', str(error), parent=self, duration=5000)

    def play_result(self):
        if not self._result_path or not Path(self._result_path).is_file():
            return
        try:
            from videocaptioner.ui.components.MyVideoWidget import MyVideoWidget
            if not getattr(self, "result_player", None):
                self.result_player = MyVideoWidget()
            self.result_player.setVideo(QUrl.fromLocalFile(self._result_path))
            self.result_player.show()
            self.result_player.raise_()
            self.result_player.play()
        except (ImportError, OSError, RuntimeError) as error:
            InfoBar.error("无法播放", "请安装 VLC 播放组件后重试。", parent=self, duration=5000)
            self.play_result_button.setToolTip(str(error))

    def open_video_folder(self):
        self.locations.open_output()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and not self._running:
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self._running:
            return
        for url in event.mimeData().urls():
            filename = url.toLocalFile()
            if not os.path.isfile(filename):
                continue
            ext = Path(filename).suffix.lower().lstrip('.')
            if ext in {value.value for value in SupportedSubtitleFormats}:
                self.subtitle_input.setText(filename)
            elif ext in {value.value for value in SupportedVideoFormats}:
                self.video_input.setText(filename)
        event.acceptProposedAction()

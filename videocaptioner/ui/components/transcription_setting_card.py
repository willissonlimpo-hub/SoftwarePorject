from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QHBoxLayout,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from videocaptioner.core.entities import (
    TranscribeModelEnum,
    get_transcribe_model_display_name,
    resolve_transcribe_model,
)
from videocaptioner.core.utils.platform_utils import is_macos
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.studio_theme import label

from .FasterWhisperSettingWidget import FasterWhisperSettingWidget
from .WhisperAPISettingWidget import WhisperAPISettingWidget
from .WhisperCppSettingWidget import WhisperCppSettingWidget


class TranscriptionSettingCard(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setup_ui()

    def setup_ui(self):
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)

        # 设置界面堆叠
        self.stacked_widget = QStackedWidget(self)

        # 添加各个设置界面
        self.empty_widget = QWidget(self)
        self.empty_widget.setProperty("panel", True)
        self.empty_widget.setAttribute(Qt.WA_StyledBackground)
        empty_layout = QVBoxLayout(self.empty_widget)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.setSpacing(10)
        empty_layout.addWidget(label("识别参数", "cardTitle"))
        empty_layout.addSpacing(12)
        settings = QHBoxLayout()
        self.summary_labels = []
        for title in ["识别引擎", "识别语言", "字幕格式"]:
            column = QVBoxLayout()
            column.setSpacing(8)
            column.addWidget(label(title, "caption"))
            value = label("", "statusValue")
            column.addWidget(value)
            self.summary_labels.append(value)
            settings.addLayout(column, 1)
        empty_layout.addLayout(settings)
        empty_layout.addStretch()
        for item in [cfg.transcribe_model, cfg.transcribe_language, cfg.transcribe_output_format]:
            item.valueChanged.connect(self.refresh_summary)
        self.refresh_summary()
        self.whisper_cpp_widget = WhisperCppSettingWidget(self)
        self.whisper_api_widget = WhisperAPISettingWidget(self)

        # FasterWhisper 在 macOS 上不可用
        self.faster_whisper_widget: Optional[FasterWhisperSettingWidget] = None
        if not is_macos():
            self.faster_whisper_widget = FasterWhisperSettingWidget(self)

        self.stacked_widget.addWidget(self.empty_widget)  # 添加空白页面
        self.stacked_widget.addWidget(self.whisper_cpp_widget)
        self.stacked_widget.addWidget(self.whisper_api_widget)
        if self.faster_whisper_widget is not None:
            self.stacked_widget.addWidget(self.faster_whisper_widget)

        for widget in (self.whisper_cpp_widget, self.whisper_api_widget, self.faster_whisper_widget):
            if widget is not None and hasattr(widget, "language_card"):
                widget.language_card.hide()
        self.main_layout.addWidget(self.stacked_widget)

    def refresh_summary(self, *args):
        for widget, item in zip(
            self.summary_labels,
            [cfg.transcribe_model, cfg.transcribe_language, cfg.transcribe_output_format],
        ):
            if isinstance(item.value, TranscribeModelEnum):
                widget.setText(get_transcribe_model_display_name(item.value))
            else:
                widget.setText(str(item.value.value))

    def on_model_changed(self, value):
        # 切换对应的设置界面
        model = resolve_transcribe_model(value)
        self.setVisible(model in (TranscribeModelEnum.WHISPER_CPP, TranscribeModelEnum.WHISPER_API, TranscribeModelEnum.FASTER_WHISPER))
        if model == TranscribeModelEnum.WHISPER_CPP:
            self.stacked_widget.setCurrentWidget(self.whisper_cpp_widget)
        elif model == TranscribeModelEnum.WHISPER_API:
            self.stacked_widget.setCurrentWidget(self.whisper_api_widget)
        elif model == TranscribeModelEnum.FASTER_WHISPER:
            self.stacked_widget.setCurrentWidget(self.faster_whisper_widget)
        else:
            self.stacked_widget.setCurrentWidget(self.empty_widget)

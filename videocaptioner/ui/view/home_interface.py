from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QSizePolicy, QStackedWidget, QVBoxLayout, QWidget
from qfluentwidgets import InfoBar

from videocaptioner.core.llm.context import generate_task_id
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.studio_theme import WorkflowTabs
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.view.subtitle_interface import SubtitleInterface
from videocaptioner.ui.view.task_creation_interface import TaskCreationInterface
from videocaptioner.ui.view.transcription_interface import TranscriptionInterface
from videocaptioner.ui.view.video_synthesis_interface import VideoSynthesisInterface


class HomeInterface(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._previous_stage = None
        self._current_task_id: Optional[str] = None
        self._output_dir = cfg.output_dir.value
        self._workflow_mode = cfg.workflow_mode.value

        # 设置对象名称和样式
        self.setObjectName("HomeInterface")


        # 创建分段控件和堆叠控件
        self.pivot = WorkflowTabs(self)
        self.pivot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self.stackedWidget = QStackedWidget(self)
        self.vBoxLayout = QVBoxLayout(self)

        # 添加子界面
        self.task_creation_interface = TaskCreationInterface(self)
        self.transcription_interface = TranscriptionInterface(self)
        self.subtitle_optimization_interface = SubtitleInterface(self)
        self.video_synthesis_interface = VideoSynthesisInterface(self)

        self.addSubInterface(
            self.task_creation_interface, "TaskCreationInterface", self.tr("导入")
        )
        self.addSubInterface(
            self.transcription_interface, "TranscriptionInterface", self.tr("转录")
        )
        self.addSubInterface(
            self.subtitle_optimization_interface,
            "SubtitleInterface",
            self.tr("编辑"),
        )
        self.addSubInterface(
            self.video_synthesis_interface,
            "VideoSynthesisInterface",
            self.tr("导出"),
        )

        self.pivot.setMinimumWidth(520)
        self.pivot.setMaximumWidth(600)
        self.vBoxLayout.addWidget(self.pivot, 0, Qt.AlignHCenter)
        self.vBoxLayout.addWidget(self.stackedWidget)
        self.vBoxLayout.setContentsMargins(24, 10, 24, 20)
        self.vBoxLayout.setSpacing(18)
        self.task_creation_interface.stageRequested.connect(self.stackedWidget.setCurrentIndex)

        self.stackedWidget.currentChanged.connect(self.onCurrentIndexChanged)
        self.stackedWidget.setCurrentWidget(self.task_creation_interface)
        self.pivot.setCurrentItem("TaskCreationInterface")
        self._previous_stage = self.task_creation_interface

        self.task_creation_interface.finished.connect(self.switch_to_transcription)
        self.transcription_interface.finished.connect(
            self.switch_to_subtitle_optimization
        )
        self.subtitle_optimization_interface.finished.connect(
            self.switch_to_video_synthesis
        )

        self.video_synthesis_interface.finished.connect(self._finish_flow)
        self.transcription_interface.failed.connect(self._finish_flow)
        self.subtitle_optimization_interface.failed.connect(self._finish_flow)
        self.video_synthesis_interface.failed.connect(self._finish_flow)

    def _finish_flow(self):
        self._current_task_id = None
        self.task_creation_interface.set_busy(False)

    def switch_to_transcription(self, file_path):
        if self.transcription_interface.is_processing or self.subtitle_optimization_interface._is_processing() or self.video_synthesis_interface._running:
            InfoBar.warning("正在处理", "请等待当前任务完成。", parent=self, duration=3000)
            return
        self.task_creation_interface.set_busy(True)
        self._output_dir = cfg.output_dir.value
        self._workflow_mode = cfg.workflow_mode.value
        # 流程开始，生成新的 task_id
        self._current_task_id = generate_task_id()

        transcribe_task = TaskFactory.create_transcribe_task(
            file_path, need_next_task=True, task_id=self._current_task_id, output_dir=self._output_dir
        )
        self.transcription_interface.set_task(transcribe_task)
        self.transcription_interface.process()
        self.stackedWidget.setCurrentWidget(self.transcription_interface)
        self.pivot.setCurrentItem("TranscriptionInterface")

    def switch_to_subtitle_optimization(self, file_path, video_path):
        self.task_creation_interface.set_busy(self._workflow_mode == "auto")
        # 继续使用同一个 task_id
        subtitle_task = TaskFactory.create_subtitle_task(
            file_path, video_path, need_next_task=True, task_id=self._current_task_id, output_dir=self._output_dir
        )
        self.subtitle_optimization_interface.set_task(subtitle_task)
        if self._workflow_mode == "auto":
            self.subtitle_optimization_interface.process()
        self.stackedWidget.setCurrentWidget(self.subtitle_optimization_interface)
        self.pivot.setCurrentItem("SubtitleInterface")

    def switch_to_video_synthesis(self, video_path, subtitle_path):
        self.task_creation_interface.set_busy(False)
        if not cfg.need_video.value:
            self._current_task_id = None
            return
        # 继续使用同一个 task_id
        synthesis_task = TaskFactory.create_synthesis_task(
            video_path, subtitle_path, need_next_task=True, task_id=self._current_task_id, output_dir=self._output_dir
        )
        self.video_synthesis_interface.set_task(synthesis_task)
        if self._workflow_mode == "auto":
            self.video_synthesis_interface.process()
        self.stackedWidget.setCurrentWidget(self.video_synthesis_interface)
        self.pivot.setCurrentItem("VideoSynthesisInterface")

    def addSubInterface(self, widget, objectName, text):
        # 添加子界面到堆叠控件和分段控件
        widget.setObjectName(objectName)
        self.stackedWidget.addWidget(widget)
        self.pivot.addItem(
            routeKey=objectName,
            text=text,
            onClick=lambda: self.stackedWidget.setCurrentWidget(widget),
        )

    def onCurrentIndexChanged(self, index):
        if self._previous_stage is not None:
            for message in self._previous_stage.findChildren(InfoBar):
                message.close()
        self._previous_stage = self.stackedWidget.widget(index)
        # 当堆叠控件的当前索引改变时，更新分段控件的当前项
        widget = self.stackedWidget.widget(index)
        if widget:
            self.pivot.setCurrentItem(widget.objectName())

    def refresh_theme(self):
        self.task_creation_interface.refresh_theme()

    def closeEvent(self, event):
        # 关闭事件，关闭所有子界面
        self.task_creation_interface.close()
        self.transcription_interface.close()
        self.subtitle_optimization_interface.close()
        self.video_synthesis_interface.close()
        super().closeEvent(event)

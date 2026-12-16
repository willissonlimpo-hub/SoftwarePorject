# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from PyQt5.QtCore import QAbstractTableModel, QModelIndex, Qt, QTime, QTimer, pyqtSignal
from PyQt5.QtGui import QCloseEvent, QColor, QDragEnterEvent, QDropEvent, QKeyEvent
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    Action,
    BodyLabel,
    InfoBar,
    InfoBarPosition,
    MessageBoxBase,
    PrimaryPushButton,
    ProgressBar,
    PushButton,
    RoundMenu,
    TableView,
    TextEdit,
    TransparentDropDownPushButton,
)
from qfluentwidgets import FluentIcon as FIF

from videocaptioner.config import SUBTITLE_STYLE_PATH
from videocaptioner.core.asr.asr_data import ASRData
from videocaptioner.core.constant import (
    INFOBAR_DURATION_ERROR,
    INFOBAR_DURATION_SUCCESS,
    INFOBAR_DURATION_WARNING,
)
from videocaptioner.core.data.common import DataError
from videocaptioner.core.entities import (
    OutputSubtitleFormatEnum,
    SubtitleLayoutEnum,
    SubtitleTask,
    SupportedSubtitleFormats,
)
from videocaptioner.core.subtitle import get_subtitle_style
from videocaptioner.core.translate.types import TargetLanguage
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import (
    absolute_path,
    subtitle_outputs,
)
from videocaptioner.ui.common.signal_bus import signalBus
from videocaptioner.ui.common.studio_theme import (
    DARK,
    LIGHT,
    EmptyTableState,
    GlassPanel,
    label,
    polish_dialog,
)
from videocaptioner.ui.components.file_location_panel import FileLocationPanel
from videocaptioner.ui.components.option_controls import ConfigCheckBox, ConfigCombo, option_field
from videocaptioner.ui.components.SubtitleSettingDialog import SubtitleSettingDialog
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.subtitle_thread import RetranslateThread, SubtitleThread


class SubtitleTableModel(QAbstractTableModel):
    def __init__(self, data: Union[str, Dict[str, Any]] = ""):
        super().__init__()
        self._data: Dict[str, Any] = {}
        if isinstance(data, str):
            self.load_data(data)
        else:
            self._data = data

    def load_data(self, data: str):
        """加载字幕数据"""
        try:
            self._data = json.loads(data)
            self.layoutChanged.emit()
        except json.JSONDecodeError:
            pass

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:  # type: ignore
        if not index.isValid() or not self._data:
            return None

        row = index.row()
        col = index.column()
        segment = self._data.get(str(row + 1))

        if not segment:
            return None
        if role == Qt.DisplayRole or role == Qt.EditRole:  # type: ignore
            if col == 0:
                return (
                    QTime(0, 0)
                    .addMSecs(segment["start_time"])
                    .toString("hh:mm:ss.zzz")[:-2]
                )
            elif col == 1:
                return (
                    QTime(0, 0)
                    .addMSecs(segment["end_time"])
                    .toString("hh:mm:ss.zzz")[:-2]
                )
            elif col == 2:
                return segment["original_subtitle"]
            elif col == 3:
                return segment["translated_subtitle"]
        elif role == Qt.TextAlignmentRole:  # type: ignore
            if col in [0, 1]:
                return Qt.AlignCenter  # type: ignore
        return None
    def setData(self, index: QModelIndex, value: Any, role: int = Qt.EditRole) -> bool:  # type: ignore
        if not index.isValid() or not self._data:
            return False

        if role == Qt.EditRole:  # type: ignore
            row = index.row()
            col = index.column()
            segment = self._data.get(str(row + 1))

            if not segment:
                return False

            if col == 2:
                segment["original_subtitle"] = value
            elif col == 3:
                segment["translated_subtitle"] = value
            else:
                return False

            self.dataChanged.emit(index, index, [Qt.DisplayRole, Qt.EditRole])  # type: ignore
            return True
        return False

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.DisplayRole,  # type: ignore
    ) -> Any:  # type: ignore
        if role == Qt.DisplayRole:  # type: ignore
            if orientation == Qt.Horizontal:  # type: ignore
                return [
                    self.tr("开始时间"),
                    self.tr("结束时间"),
                    self.tr("字幕内容"),
                    (
                        self.tr("翻译字幕")
                        if cfg.need_translate.value
                        else self.tr("优化字幕")
                    ),
                ][section]
            elif orientation == Qt.Vertical:  # type: ignore
                return str(section + 1)  # 显示行号
        elif role == Qt.TextAlignmentRole:  # type: ignore
            return Qt.AlignCenter  # type: ignore  # 居中对齐
        return None

    def rowCount(self, parent: Optional[QModelIndex] = None) -> int:
        return len(self._data)

    def columnCount(self, parent: Optional[QModelIndex] = None) -> int:
        return 4
    def flags(self, index: QModelIndex) -> Qt.ItemFlags:
        if not index.isValid():
            return Qt.NoItemFlags  # type: ignore
        if index.column() in [2, 3]:
            return Qt.ItemIsEditable | Qt.ItemIsEnabled | Qt.ItemIsSelectable  # type: ignore
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable  # type: ignore

    def update_data(self, new_data: Dict[str, str]) -> None:
        """更新字幕数据"""
        updated_rows = set()

        # 更新内部数据
        for key, value in new_data.items():
            if key in self._data:
                self._data[key]["translated_subtitle"] = value
                row = list(self._data.keys()).index(key)
                updated_rows.add(row)

        # 如果有更新，发出dataChanged信号
        if updated_rows:
            min_row = min(updated_rows)
            max_row = max(updated_rows)
            top_left = self.index(min_row, 2)
            bottom_right = self.index(max_row, 3)
            self.dataChanged.emit(top_left, bottom_right, [Qt.DisplayRole, Qt.EditRole])  # type: ignore

    def update_all(self, data: Dict[str, Any]) -> None:
        """更新所有数据"""
        self._data = data
        self.layoutChanged.emit()
class SubtitleInterface(QWidget):
    finished = pyqtSignal(str, str)
    failed = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.task: Optional[SubtitleTask] = None
        self.subtitle_path: Optional[str] = None
        self.custom_prompt_text: str = cfg.custom_prompt_text.value
        self.setAttribute(Qt.WA_DeleteOnClose)  # type: ignore
        self._init_ui()
        self._apply_subtitle_theme()
        self._project_id = None
        self._saved_draft=None
        self._draft_worker=None
        self._draft_timer = QTimer(self)
        self._draft_timer.setInterval(600)
        self._draft_timer.setSingleShot(True)
        self._draft_timer.timeout.connect(self._autosave_draft)
        self.model.dataChanged.connect(self._schedule_draft)
        self.model.layoutChanged.connect(self._schedule_draft)
        self._setup_signals()
        self._update_prompt_button_style()
        self.set_values()
        cfg.need_translate.valueChanged.connect(self.on_subtitle_translation_changed)

    def _init_ui(self):
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setObjectName("main_layout")
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(16)

        self._setup_top_layout()
        self.locations = FileLocationPanel(self)
        self.main_layout.addWidget(self.locations)
        self._locations_complete = False
        for item in (cfg.output_dir, cfg.need_translate, cfg.translator_service):
            item.valueChanged.connect(self.refresh_locations)
        self._setup_subtitle_table()
        self._setup_bottom_layout()
    def _apply_subtitle_theme(self) -> None:
        self.file_bar_container.setAttribute(Qt.WA_StyledBackground)
        self.operation_bar_container.setAttribute(Qt.WA_StyledBackground)

    def set_values(self):
        self.layout_button.setText(
            cfg.subtitle_layout.value.value
        )  # Get enum's string value
        self.target_language_button.setText(cfg.target_language.value.value)
        self.target_language_button.setEnabled(cfg.need_translate.value)

    def _setup_top_layout(self):
        self.top_container = GlassPanel(self)
        container = QVBoxLayout(self.top_container)
        container.setContentsMargins(20, 16, 20, 16)
        container.setSpacing(16)
        self.file_bar_container = QWidget(self.top_container)
        files = QHBoxLayout(self.file_bar_container)
        files.setSpacing(12)
        files.setContentsMargins(0, 0, 0, 0)
        self.import_button = PushButton(FIF.FOLDER_ADD, '导入字幕', self)
        self.import_button.clicked.connect(self.on_file_select)
        files.addWidget(self.import_button)
        self.save_button = TransparentDropDownPushButton('另存为', self, FIF.SAVE)
        save_menu = RoundMenu(parent=self)
        for fmt in OutputSubtitleFormatEnum:
            action = Action(text=fmt.value)
            action.triggered.connect(lambda checked, value=fmt.value: self.on_save_format_clicked(value))
            save_menu.addAction(action)
        self.save_button.setMenu(save_menu)
        files.addWidget(self.save_button)
        self.preview_button = PushButton(FIF.PLAY, '预览视频', self)
        self.preview_button.clicked.connect(self.show_video_player)
        files.addWidget(self.preview_button)
        files.addStretch()
        advanced = TransparentDropDownPushButton('更多', self, FIF.MORE)
        advanced_menu = RoundMenu(parent=self)
        self.prompt_button = Action(FIF.DOCUMENT, '翻译提示词', triggered=self.show_prompt_dialog)
        advanced_menu.addAction(self.prompt_button)
        advanced_menu.addAction(Action(FIF.SETTING, '处理参数', triggered=self.show_subtitle_settings))
        advanced.setMenu(advanced_menu)
        files.addWidget(advanced)
        container.addWidget(self.file_bar_container)
        self.operation_bar_container = QWidget(self.top_container)
        controls = QVBoxLayout(self.operation_bar_container)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(12)
        choices = QHBoxLayout()
        choices.setSpacing(12)
        self.layout_button = ConfigCombo(cfg.subtitle_layout, [(v.value, v) for v in SubtitleLayoutEnum], self)
        self.target_language_button = ConfigCombo(cfg.target_language, [(v.value, v) for v in TargetLanguage], self)
        choices.addWidget(option_field('字幕排布', self.layout_button), 1)
        choices.addWidget(option_field('译文语言', self.target_language_button), 1)
        controls.addLayout(choices)
        toggles = QHBoxLayout()
        toggles.setSpacing(12)
        self.optimize_button = ConfigCheckBox('字幕校正', cfg.need_optimize, self)
        self.split_button = ConfigCheckBox('自动断句', cfg.need_split, self)
        self.translate_button = ConfigCheckBox('翻译', cfg.need_translate, self)
        for control in (self.optimize_button, self.split_button, self.translate_button):
            toggles.addWidget(control)
        toggles.addStretch()
        controls.addLayout(toggles)
        container.addWidget(self.operation_bar_container)
        self.start_button = PrimaryPushButton(FIF.PLAY, '处理字幕', self)
        self.start_button.setFixedHeight(40)
        self.start_button.setMinimumWidth(144)
        self.start_button.clicked.connect(lambda: self.start_subtitle_optimization(True))
        for item in (cfg.need_translate, cfg.need_optimize, cfg.need_split, cfg.need_video):
            item.valueChanged.connect(self._update_actions)
        self.main_layout.addWidget(self.top_container)

    def _setup_subtitle_table(self):
        """设置字幕编辑表格"""

        self.subtitle_table = TableView(self)
        self.subtitle_table.setObjectName("subtitle_table")

        self.model = SubtitleTableModel("")
        self.subtitle_table.setModel(self.model)
        self.empty_state = EmptyTableState(self.subtitle_table, "暂无字幕", "点击上方「导入字幕」，或将字幕文件拖入此处")

        # 表格基础设置
        self.subtitle_table.setBorderVisible(True)
        self.subtitle_table.setWordWrap(True)
        self.subtitle_table.setAlternatingRowColors(True)

        # 选择整行，允许多选
        self.subtitle_table.setSelectionBehavior(
            QAbstractItemView.SelectRows
        )
        self.subtitle_table.setSelectionMode(
            QAbstractItemView.ExtendedSelection
        )

        # 隐藏网格线，使用更简洁的显示方式
        self.subtitle_table.setShowGrid(False)

        # 列宽设置
        header = self.subtitle_table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(
            0, QHeaderView.Fixed
        )
        header.setSectionResizeMode(
            1, QHeaderView.Fixed
        )
        header.setSectionResizeMode(
            2, QHeaderView.Stretch
        )
        header.setSectionResizeMode(
            3, QHeaderView.Stretch
        )

        self.subtitle_table.setColumnWidth(0, 115)
        self.subtitle_table.setColumnWidth(1, 115)

        # 表头样式
        header.setFixedHeight(46)
        header.setDefaultAlignment(Qt.AlignCenter)

        # 行号与行高
        vertical_header = self.subtitle_table.verticalHeader()
        vertical_header.setVisible(True)
        vertical_header.setDefaultAlignment(Qt.AlignCenter)
        vertical_header.setDefaultSectionSize(72)
        vertical_header.setMinimumWidth(42)

        # 只允许双击编辑字幕内容
        self.subtitle_table.setEditTriggers(
            QAbstractItemView.DoubleClicked |
            QAbstractItemView.EditKeyPressed
        )


        # 信号连接
        self.subtitle_table.clicked.connect(
            self.on_subtitle_clicked
        )

        # 右键菜单
        self.subtitle_table.setContextMenuPolicy(
            Qt.CustomContextMenu
        )
        self.subtitle_table.customContextMenuRequested.connect(
            self.show_context_menu
        )

        self.main_layout.addWidget(self.subtitle_table)

    def _setup_bottom_layout(self):
        self.bottom_layout = QHBoxLayout()
        self.status_label = label('', 'caption')
        self.progress_bar = ProgressBar(self)
        self.progress_bar.setMinimumWidth(120)
        self.progress_bar.hide()
        self.cancel_button = PushButton(FIF.CANCEL, '取消', self)
        self.cancel_button.hide()
        self.cancel_button.clicked.connect(self.cancel_optimization)
        self.bottom_layout.addWidget(self.status_label)
        self.bottom_layout.addWidget(self.progress_bar, 1)
        self.bottom_layout.addStretch()
        self.bottom_layout.addWidget(self.cancel_button)
        self.bottom_layout.addWidget(self.start_button)
        self.main_layout.addLayout(self.bottom_layout)
        self.model.layoutChanged.connect(self._update_actions)
        self._update_actions()

    def _update_actions(self, *args):
        if not hasattr(self, 'model'):
            return
        ready = bool(self.model.rowCount())
        running = self._is_processing()
        self.save_button.setEnabled(ready and not running)
        self.start_button.setEnabled(ready and not running)
        self.preview_button.setEnabled(bool(self.task and self.task.video_path))
        self.target_language_button.setEnabled(cfg.need_translate.value)
        processing = cfg.need_translate.value or cfg.need_optimize.value or cfg.need_split.value
        continued = bool(self.task and self.task.need_next_task and cfg.need_video.value)
        self.start_button.setText(('处理并继续' if processing else '保存并继续') if continued else ('处理字幕' if processing else '保存字幕'))

    def _set_processing(self, running):
        self.top_container.setEnabled(not running)
        self.save_button.setEnabled(not running and bool(self.model.rowCount()))
        self.locations.set_busy(running)
        self.start_button.setEnabled(not running and bool(self.model.rowCount()))
        self.subtitle_table.setEditTriggers(QAbstractItemView.NoEditTriggers if running else QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)

    def _setup_signals(self) -> None:
        signalBus.subtitle_layout_changed.connect(self.on_subtitle_layout_changed)
        signalBus.target_language_changed.connect(self.on_target_language_changed)
        # self.subtitle_setting_button.clicked.connect(self.show_subtitle_settings)
        # self.video_player_button.clicked.connect(self.show_video_player)

    def show_prompt_dialog(self) -> None:
        dialog = PromptDialog(self)
        polish_dialog(dialog)
        if dialog.exec_():
            self.custom_prompt_text = cfg.custom_prompt_text.value
            self._update_prompt_button_style()

    def _update_prompt_button_style(self) -> None:
        if self.custom_prompt_text.strip():
            active_icon = FIF.DOCUMENT.colored(
                QColor(LIGHT["accentText"]), QColor(DARK["accentText"])
            )
            self.prompt_button.setIcon(active_icon)
        else:
            self.prompt_button.setIcon(FIF.DOCUMENT)

    def set_task(self, task: SubtitleTask) -> None:
        """设置任务并更新UI"""
        if hasattr(self, "subtitle_optimization_thread"):
            self.subtitle_optimization_thread.stop()  # type: ignore
        self.flush_draft()
        self._attach_project(task.video_path or task.subtitle_path)
        self.start_button.setEnabled(True)
        self.task = task
        self.subtitle_path = task.subtitle_path
        self._locations_complete = False
        self.update_info(task)
        self.refresh_locations()

    def update_info(self, task: SubtitleTask) -> None:
        """更新页面信息"""
        if not self.task:
            return
        original_subtitle_save_path = Path(str(self.task.subtitle_path))
        self._populate_subtitle_model(str(original_subtitle_save_path))
        self.status_label.setText(self.tr("已加载文件"))

    def _populate_subtitle_model(self, file_path: str) -> None:
        """读取字幕文件并填入表格模型

        外部字幕文件没有布局元数据时统一按“原文在上”解析；不传入当前 GUI
        布局设置，避免导入时原文/译文列颠倒。带布局标记的 ASS 由
        ASRData.from_subtitle_file() 按标记解析。
        """
        asr_data = ASRData.from_subtitle_file(file_path)
        self.model._data = asr_data.to_json()
        self.model.layoutChanged.emit()
        self._update_actions()
        self.status_label.setText(self.tr("已加载文件"))

    def _attach_project(self, source):
        from videocaptioner.core.data.session import current_user
        user = current_user()
        self._saved_draft=None
        self._project_id = None
        if user and source:
            path = str(Path(source).resolve())
            project_id = user.resolve_project(path)
            if project_id:
                self._project_id = project_id
                user.add_file(project_id, source, "input")

    def _schedule_draft(self, *args):
        if self._project_id:
            self._draft_timer.start()

    def _draft_snapshot(self):
        if self._project_id and self.model._data:
            return self._project_id,json.dumps(self.model._data,ensure_ascii=False)
        return None

    def _autosave_draft(self):
        from videocaptioner.core.data.session import current_user
        from videocaptioner.ui.view.account_interface import Worker
        if self._draft_worker and self._draft_worker.isRunning():
            self._draft_timer.start()
            return
        snapshot=self._draft_snapshot()
        user=current_user()
        if user and snapshot and snapshot!=self._saved_draft:
            def upload():
                user.save_draft(snapshot[0],json.loads(snapshot[1]))
                return snapshot
            self._draft_worker=Worker(upload,self)
            self._draft_worker.succeeded.connect(self._draft_saved)
            self._draft_worker.failed.connect(lambda message: self.status_label.setText(f'草稿同步失败：{message}'))
            self._draft_worker.start()

    def _draft_saved(self,snapshot):
        if self._draft_snapshot()==snapshot:
            self._saved_draft=snapshot

    def flush_draft(self):
        from videocaptioner.core.data.session import current_user
        self._draft_timer.stop()
        if self._draft_worker and self._draft_worker.isRunning():
            self._draft_worker.wait()
        snapshot=self._draft_snapshot()
        if current_user() and snapshot and snapshot!=self._saved_draft:
            current_user().save_draft(snapshot[0],self.model._data)
            self._saved_draft=snapshot

    def load_project(self, project, versions, subtitles):
        self.flush_draft()
        self._draft_timer.stop()
        self._project_id = project['id']
        self.task = None
        self._locations_complete = False
        source = Path(project['source_path'])
        from videocaptioner import config
        self.subtitle_path = subtitles[0] if subtitles else str(config.CACHE_PATH / f"{project['id']}_草稿.srt")
        if versions:
            self.model._data = json.loads(versions[0]['data'])
            self._saved_draft=self._draft_snapshot()
        else:
            self.model._data = ASRData.from_subtitle_file(self.subtitle_path).to_json()
        # Materialize a draft when its original subtitle file is no longer available.
        if not Path(self.subtitle_path).is_file():
            Path(self.subtitle_path).parent.mkdir(parents=True, exist_ok=True)
            ASRData.from_json(self.model._data).save(self.subtitle_path)
        from videocaptioner.core.data.session import current_user
        if current_user():
            current_user().add_file(project['id'], self.subtitle_path, 'draft')
        video = str(source) if source.suffix.lower() not in ('.srt', '.ass', '.vtt', '.json') and source.is_file() else None
        self.task = TaskFactory.create_subtitle_task(self.subtitle_path, video, need_next_task=False)
        self.model.layoutChanged.emit()
        self.refresh_locations()
        self.status_label.setText("已恢复项目字幕")

    def refresh_locations(self, *args):
        if self._is_processing() or self._locations_complete or not self.subtitle_path:
            return
        task = self.task if self.task and self.task.need_next_task else TaskFactory.create_subtitle_task(self.subtitle_path)
        self.locations.set_inputs([self.subtitle_path])
        self.locations.set_outputs(subtitle_outputs(task))

    def start_subtitle_optimization(self, need_create_task: bool = True) -> None:
        if self._is_processing():
            return
        if not self.subtitle_path:
            InfoBar.warning(
                self.tr("警告"),
                self.tr("请先加载字幕文件"),
                duration=INFOBAR_DURATION_WARNING,
                parent=self,
            )
            return
        self.start_button.setEnabled(False)
        self.progress_bar.show()
        self.progress_bar.resume()
        self.progress_bar.reset()
        self.cancel_button.show()

        if need_create_task:
            previous = self.task
            pipeline = bool(previous and previous.need_next_task)
            root_dir = str(Path(previous.output_path).parent.parent) if pipeline else None
            self.task = TaskFactory.create_subtitle_task(
                self.subtitle_path, previous.video_path if pipeline else None,
                need_next_task=pipeline, task_id=previous.task_id if pipeline else None,
                output_dir=root_dir,
            )
        if not self.task:
            self.start_button.setEnabled(True)
            self.cancel_button.hide()
            return
        self.locations.set_inputs([self.subtitle_path])
        self.locations.set_outputs(subtitle_outputs(self.task))
        self._set_processing(True)
        self.subtitle_optimization_thread = SubtitleThread(self.task)
        self.subtitle_optimization_thread.input_data = self.model._data.copy()
        self.subtitle_optimization_thread.finished.connect(
            self.on_subtitle_optimization_finished
        )
        self.subtitle_optimization_thread.progress.connect(
            self.on_subtitle_optimization_progress
        )
        self.subtitle_optimization_thread.update.connect(self.update_data)
        self.subtitle_optimization_thread.update_all.connect(self.update_all)
        self.subtitle_optimization_thread.error.connect(
            self.on_subtitle_optimization_error
        )
        self.subtitle_optimization_thread.set_custom_prompt_text(
            self.custom_prompt_text
        )
        self.subtitle_optimization_thread.start()

    def process(self) -> None:
        """主处理函数"""
        # 检查是否有任务
        self.start_subtitle_optimization(need_create_task=False)

    def on_subtitle_optimization_finished(
            self, video_path: str, output_path: str
    ) -> None:
        """字幕优化完成"""
        self.start_button.setEnabled(True)
        self.cancel_button.hide()
        self.progress_bar.setValue(100)
        self.status_label.setText(self.tr("字幕处理完成"))
        self._locations_complete = True
        self._set_processing(False)
        self.progress_bar.hide()
        self.locations.set_outputs(subtitle_outputs(self.task), completed=True)

        if self.task and self.task.need_next_task:
            self.finished.emit(video_path, output_path)

        InfoBar.success(
            self.tr("优化完成"),
            self.tr("字幕已保存至：") + output_path,
            duration=INFOBAR_DURATION_SUCCESS,
            position=InfoBarPosition.BOTTOM,
            parent=self,
        )

    def on_subtitle_optimization_error(self, error: str) -> None:
        """字幕优化失败"""
        self.start_button.setEnabled(True)
        self.cancel_button.hide()
        self.progress_bar.error()
        self.status_label.setText(self.tr("字幕处理失败"))
        self._set_processing(False)
        self.failed.emit()

        InfoBar.error(
            self.tr("优化失败"),
            error,
            duration=INFOBAR_DURATION_ERROR,
            parent=self,
        )

    def on_subtitle_optimization_progress(self, value: int, status: str) -> None:
        self.progress_bar.setValue(value)
        self.status_label.setText(status)

    def update_data(self, data):
        self.model.update_data(data)

    def update_all(self, data):
        self.model.update_all(data)

    def remove_widget(self) -> None:
        """隐藏顶部开始按钮和底部进度条"""
        self.start_button.hide()
        for i in range(self.bottom_layout.count()):
            item = self.bottom_layout.itemAt(i)
            if item:
                widget = item.widget()
                if widget:
                    widget.hide()

    def on_file_select(self) -> None:
        # 构建文件过滤器
        subtitle_formats = " ".join(
            f"*.{fmt.value}" for fmt in SupportedSubtitleFormats
        )
        filter_str = f"{self.tr('字幕文件')} ({subtitle_formats})"

        file_path, _ = QFileDialog.getOpenFileName(
            self, self.tr("选择字幕文件"), "", filter_str
        )
        if file_path:
            self.subtitle_path = file_path
            self.load_subtitle_file(file_path)

    def on_save_format_clicked(self, format: str) -> None:
        """处理保存格式的选择"""
        if not self.subtitle_path:
            InfoBar.warning(
                self.tr("警告"),
                self.tr("请先加载字幕文件"),
                duration=INFOBAR_DURATION_WARNING,
                parent=self,
            )
            return

        # 获取保存路径
        suggested = TaskFactory.create_subtitle_task(self.subtitle_path).output_path
        default_name = str(Path(suggested).with_suffix('.' + format.lower()))
        Path(default_name).parent.mkdir(parents=True, exist_ok=True)
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("保存字幕文件"),
            default_name,  # 使用原文件名作为默认名
            f"{self.tr('字幕文件')} (*.{format})",
        )
        if not file_path:
            return
        if not Path(file_path).suffix:
            file_path += '.' + format.lower()
        try:
            # 转换并保存字幕
            asr_data = ASRData.from_json(self.model._data)
            layout = cfg.subtitle_layout.value

            if file_path.endswith(".ass"):
                style_str = get_subtitle_style(cfg.subtitle_style_name.value)
                asr_data.to_ass(style_str, layout, file_path)
            else:
                asr_data.save(file_path, layout=layout)
            InfoBar.success(
                self.tr("保存成功"),
                self.tr("字幕已保存至:") + file_path,
                duration=INFOBAR_DURATION_SUCCESS,
                parent=self,
            )
            self._locations_complete = True
            self.locations.set_outputs([file_path], completed=True)
            from videocaptioner.core.data.session import current_user
            if current_user() and self._project_id:
                current_user().add_file(self._project_id, file_path, "export")
                self.flush_draft()
        except DataError as e:
            InfoBar.warning('文件已导出，项目未同步',str(e),parent=self)
        except Exception as e:
            InfoBar.error(
                self.tr("保存失败"),
                self.tr("保存字幕文件失败: ") + str(e),
                duration=INFOBAR_DURATION_ERROR,
                parent=self,
            )

    def on_open_folder_clicked(self) -> None:
        """打开文件夹按钮点击事件"""
        self.locations.open_output()

    def load_subtitle_file(self, file_path: str) -> None:
        self.flush_draft()
        self._attach_project(file_path)
        self.task = None
        self._locations_complete = False
        self.subtitle_path = absolute_path(file_path)
        self.refresh_locations()
        asr_data = ASRData.from_subtitle_file(file_path)
        self.model._data = asr_data.to_json()
        self.model.layoutChanged.emit()
        self.status_label.setText(self.tr("已加载文件"))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        event.accept() if event.mimeData().hasUrls() and not self._is_processing() else event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if self._is_processing():
            return
        files = [u.toLocalFile() for u in event.mimeData().urls()]
        for file_path in files:
            if not os.path.isfile(file_path):
                continue

            file_ext = os.path.splitext(file_path)[1][1:].lower()

            # 检查文件格式是否支持
            supported_formats = {fmt.value for fmt in SupportedSubtitleFormats}
            is_supported = file_ext in supported_formats

            if is_supported:
                self.load_subtitle_file(file_path)
                InfoBar.success(
                    self.tr("导入成功"),
                    self.tr("成功导入") + os.path.basename(file_path),
                    duration=INFOBAR_DURATION_SUCCESS,
                    position=InfoBarPosition.BOTTOM,
                    parent=self,
                )
                break
            else:
                InfoBar.error(
                    self.tr("格式错误") + file_ext,
                    self.tr("支持的字幕格式:") + str(supported_formats),
                    duration=INFOBAR_DURATION_ERROR,
                    parent=self,
                )
        event.accept()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.flush_draft()
        if hasattr(self, "subtitle_optimization_thread"):
            self.subtitle_optimization_thread.stop()  # type: ignore
        super().closeEvent(event)

    def show_subtitle_settings(self) -> None:
        """显示字幕设置对话框"""
        dialog = SubtitleSettingDialog(self.window())
        polish_dialog(dialog)
        dialog.exec_()

    def show_video_player(self) -> None:
        """显示视频播放器窗口"""
        # 创建视频播放器窗口（延迟导入，因为vlc是可选依赖）
        try:
            from videocaptioner.ui.components.MyVideoWidget import MyVideoWidget
            self.video_player = MyVideoWidget()
        except (ImportError, OSError, RuntimeError) as error:
            InfoBar.error("无法预览", "请安装 VLC 后重试。", parent=self, duration=4000)
            self.preview_button.setToolTip(str(error))
            return
        self.video_player.resize(800, 600)

        def signal_update() -> None:
            if not self.model._data:
                return
            ass_style_name = cfg.subtitle_style_name.value
            ass_style_path = SUBTITLE_STYLE_PATH / f"{ass_style_name}.txt"
            if ass_style_path.exists():
                subtitle_style_srt = ass_style_path.read_text(encoding="utf-8")
            else:
                subtitle_style_srt = None
            temp_srt_path = os.path.join(tempfile.gettempdir(), "temp_subtitle.ass")
            asr_data = ASRData.from_json(self.model._data)
            asr_data.save(
                temp_srt_path,
                layout=cfg.subtitle_layout.value,
                ass_style=subtitle_style_srt or "",
            )
            signalBus.add_subtitle(temp_srt_path)

        # 如果有字幕文件,则添加字幕
        signal_update()

        signalBus.subtitle_layout_changed.connect(signal_update)
        self.model.dataChanged.connect(signal_update)
        self.model.layoutChanged.connect(signal_update)

        if self.task and self.task.video_path:
            from PyQt5.QtCore import QUrl
            self.video_player.setVideo(QUrl.fromLocalFile(self.task.video_path))

        # 如果有关联的视频文件,则自动加载
        # Note: SubtitleTask doesn't have file_path attribute
        # if self.task and hasattr(self.task, "file_path") and self.task.file_path:
        #     self.video_player.setVideo(QUrl.fromLocalFile(self.task.file_path))

        self.video_player.show()
        self.video_player.play()

    def on_subtitle_clicked(self, index: QModelIndex) -> None:
        row = index.row()
        item = list(self.model._data.values())[row]
        start_time = item["start_time"]  # 毫秒
        end_time = (
            item["end_time"] - 50
            if item["end_time"] - 50 > start_time
            else item["end_time"]
        )
        signalBus.play_video_segment(start_time, end_time)

    def show_context_menu(self, pos) -> None:
        """显示右键菜单"""
        if self._is_processing():
            return
        menu = RoundMenu(parent=self)

        # 获取选中的行
        indexes = self.subtitle_table.selectedIndexes()
        if not indexes:
            return

        # 获取唯一的行号
        rows = sorted(set(index.row() for index in indexes))
        if not rows:
            return

        # 添加菜单项
        merge_action = Action(FIF.LINK, self.tr("合并"))
        delete_action = Action(FIF.DELETE, self.tr("删除"))
        retranslate_action = Action(FIF.SYNC, self.tr("重新翻译"))
        menu.addAction(merge_action)
        menu.addAction(delete_action)
        menu.addAction(retranslate_action)
        merge_action.setShortcut("Ctrl+M")
        delete_action.setShortcut("Delete")
        retranslate_action.setShortcut("Ctrl+T")

        merge_action.setEnabled(len(rows) > 1)
        retranslate_action.setEnabled(cfg.need_translate.value and not self._is_processing())

        merge_action.triggered.connect(lambda: self.merge_selected_rows(rows))
        delete_action.triggered.connect(lambda: self.delete_selected_rows(rows))
        retranslate_action.triggered.connect(lambda: self.retranslate_selected_rows(rows))
        # 显示菜单
        menu.exec(self.subtitle_table.viewport().mapToGlobal(pos))

    def merge_selected_rows(self, rows: List[int]) -> None:
        if self._is_processing() or len(set(rows)) < 2:
            return
        data = list(self.model._data.values())
        selected = sorted(set(rows))
        if selected[0] < 0 or selected[-1] >= len(data):
            return
        merged = {
            'start_time': min(data[i]['start_time'] for i in selected),
            'end_time': max(data[i]['end_time'] for i in selected),
            'original_subtitle': ' '.join(data[i]['original_subtitle'] for i in selected),
            'translated_subtitle': ' '.join(data[i]['translated_subtitle'] for i in selected),
        }
        result = []
        for index, item in enumerate(data):
            if index == selected[0]:
                result.append(merged)
            elif index not in selected:
                result.append(item)
        self.subtitle_table.clearSelection()
        self.model.update_all({str(index + 1): item for index, item in enumerate(result)})

    def delete_selected_rows(self, rows: List[int]) -> None:
        if self._is_processing():
            return
        """删除选中的字幕行"""
        if not rows:
            return

        data = self.model._data
        keys = list(data.keys())
        rows_set = set(rows)

        new_data = {}
        for i, key in enumerate(keys):
            if i not in rows_set:
                new_key = f"{len(new_data) + 1}"
                new_data[new_key] = data[key]

        self.subtitle_table.clearSelection()
        self.model.update_all(new_data)

    def _is_processing(self) -> bool:
        """是否有任何处理任务正在运行"""
        if hasattr(self, "subtitle_optimization_thread") and self.subtitle_optimization_thread.isRunning():  # type: ignore
            return True
        if hasattr(self, "_retranslate_thread") and self._retranslate_thread.isRunning():
            return True
        return False
    def retranslate_selected_rows(self, rows: List[int]) -> None:
        """重新翻译选中的字幕行"""
        if not rows or not self.model._data:
            return
        if self._is_processing():
            return

        # 提取选中行数据，保留原始键名（行号字符串）
        all_keys = list(self.model._data.keys())
        selected_data = {all_keys[row]: self.model._data[all_keys[row]] for row in rows}

        # 获取当前翻译配置
        subtitle_task = TaskFactory.create_subtitle_task(
            file_path=self.subtitle_path or ""
        )
        config = subtitle_task.subtitle_config
        if not config:
            return

        self._set_processing(True)
        self.progress_bar.show()
        self.cancel_button.hide()
        self.status_label.setText(self.tr("正在重新翻译..."))
        self.progress_bar.resume()
        self.progress_bar.reset()
        self.progress_bar.setValue(0)

        file_name = Path(self.subtitle_path).name if self.subtitle_path else ""
        self._retranslate_thread = RetranslateThread(selected_data, config, file_name)
        self._retranslate_thread.finished.connect(self._on_retranslate_finished)
        self._retranslate_thread.progress.connect(self.on_subtitle_optimization_progress)
        self._retranslate_thread.error.connect(self._on_retranslate_error)
        self._retranslate_thread.start()

    def _on_retranslate_finished(self, result: dict) -> None:
        """重新翻译完成"""
        self.start_button.setEnabled(True)
        self.cancel_button.hide()

        self.model.update_data(result)
        self.progress_bar.setValue(100)
        self.status_label.setText(self.tr("重新翻译完成"))
        self._set_processing(False)
        self.progress_bar.hide()

        InfoBar.success(
            self.tr("翻译完成"),
            self.tr("已更新选中行的翻译"),
            duration=INFOBAR_DURATION_SUCCESS,
            parent=self,
        )

    def _on_retranslate_error(self, error: str) -> None:
        """重新翻译失败"""
        self.start_button.setEnabled(True)
        self.cancel_button.hide()

        self.progress_bar.error()
        self.status_label.setText(self.tr("重新翻译失败"))
        self._set_processing(False)

        InfoBar.error(
            self.tr("翻译失败"),
            error,
            duration=INFOBAR_DURATION_ERROR,
            parent=self,
        )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """处理键盘事件"""
        if self._is_processing():
            super().keyPressEvent(event)
            return
        if event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_M:  # type: ignore
            indexes = self.subtitle_table.selectedIndexes()
            if indexes:
                rows = sorted(set(index.row() for index in indexes))
                if len(rows) > 1:
                    self.merge_selected_rows(rows)
            event.accept()
        elif event.key() == Qt.Key_Delete:  # type: ignore
            indexes = self.subtitle_table.selectedIndexes()
            if indexes:
                rows = sorted(set(index.row() for index in indexes))
                self.delete_selected_rows(rows)
            event.accept()
        elif event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_T:  # type: ignore
            if cfg.need_translate.value and not self._is_processing():
                indexes = self.subtitle_table.selectedIndexes()
                if indexes:
                    rows = sorted(set(index.row() for index in indexes))
                    self.retranslate_selected_rows(rows)
            event.accept()
        else:
            super().keyPressEvent(event)

    def cancel_optimization(self) -> None:
        """取消字幕校正"""
        if hasattr(self, "subtitle_optimization_thread"):
            self.subtitle_optimization_thread.stop()  # type: ignore
            self.start_button.setEnabled(True)
            self.cancel_button.hide()
            self.progress_bar.resume()  # 恢复正常状态
            self.progress_bar.setValue(0)
            self.status_label.setText(self.tr("已取消校正"))
            self._set_processing(False)
            self.progress_bar.hide()
            self.failed.emit()
            InfoBar.warning(
                self.tr("已取消"),
                self.tr("字幕校正已取消"),
                duration=INFOBAR_DURATION_WARNING,
                parent=self,
            )



    def on_target_language_changed(self, language: str) -> None:
        for value in TargetLanguage:
            if value.value == language:
                cfg.set(cfg.target_language, value)
                break

    def on_subtitle_translation_changed(self, checked: bool) -> None:
        """处理字幕翻译开关变更"""
        # 翻译关闭时，禁用目标语言选择
        self.target_language_button.setEnabled(checked)

        # 更新字幕表格最后一列的表头
        self.model.headerDataChanged.emit(
            Qt.Horizontal, 3, 3
        )

    def on_subtitle_layout_changed(self, layout: str) -> None:
        """处理字幕排布变更"""
        layout_enum = SubtitleLayoutEnum(layout)  # Convert string to enum
        cfg.set(cfg.subtitle_layout, layout_enum)
        self.layout_button.setText(layout)


class PromptDialog(MessageBoxBase):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setup_ui()
        self.setWindowTitle(self.tr("文稿提示"))
        # 连接按钮点击事件
        self.yesButton.clicked.connect(self.save_prompt)

    def setup_ui(self) -> None:
        self.titleLabel = BodyLabel(self.tr("文稿提示"), self)

        # 添加文本编辑框
        self.text_edit = TextEdit(self)
        self.text_edit.setPlaceholderText(self.tr("添加术语、参考文稿或修正要求"))
        self.text_edit.setToolTip(self.tr("例如：人名、专业术语、原始文稿。建议控制在 1000 字以内。"))
        self.text_edit.setText(cfg.custom_prompt_text.value)

        self.text_edit.setMinimumWidth(420)
        self.text_edit.setMinimumHeight(380)

        # 添加到布局
        self.viewLayout.addWidget(self.titleLabel)
        self.viewLayout.addWidget(self.text_edit)
        self.viewLayout.setSpacing(10)

        # 设置按钮文本
        self.yesButton.setText(self.tr("确定"))
        self.cancelButton.setText(self.tr("取消"))

    def get_prompt(self) -> str:
        return self.text_edit.toPlainText()

    def save_prompt(self) -> None:
        # 在点击确定按钮时保存提示文本到配置
        prompt_text = self.text_edit.toPlainText()
        cfg.set(cfg.custom_prompt_text, prompt_text)

if __name__ == "__main__":
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough  # type: ignore
    )
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)  # type: ignore
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)  # type: ignore

    app = QApplication(sys.argv)
    window = SubtitleInterface()
    window.show()
    sys.exit(app.exec_())

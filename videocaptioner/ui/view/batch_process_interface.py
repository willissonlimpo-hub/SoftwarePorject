import os
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    Action,
    ComboBox,
    InfoBar,
    InfoBarPosition,
    PrimaryPushButton,
    ProgressBar,
    PushButton,
    RoundMenu,
    TableWidget,
)
from qfluentwidgets import (
    FluentIcon as FIF,
)

from videocaptioner.core.constant import (
    INFOBAR_DURATION_WARNING,
)
from videocaptioner.core.entities import (
    BatchTaskStatus,
    BatchTaskType,
    SupportedAudioFormats,
    SupportedSubtitleFormats,
    SupportedVideoFormats,
)
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import (
    absolute_path,
    subtitle_outputs,
    transcription_outputs,
)
from videocaptioner.ui.common.studio_theme import EmptyTableState, colors, studio_font
from videocaptioner.ui.components.file_location_panel import FileLocationPanel
from videocaptioner.ui.components.OverwriteConfirmDialog import confirm_overwrite
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.batch_process_thread import (
    BatchProcessThread,
    BatchTask,
)


class BatchProcessInterface(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setObjectName("batchProcessInterface")
        self.setWindowTitle(self.tr("批量处理"))
        self.setAcceptDrops(True)
        self.batch_thread = BatchProcessThread()

        self.init_ui()
        self.setup_connections()
        self._task_type = self.task_type_combo.currentText()
        self.update_controls()

    def init_ui(self):
        # 创建主布局
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(24, 16, 24, 24)
        main_layout.setSpacing(20)

        # 顶部控制区域
        top_layout = QHBoxLayout()
        top_layout.setSpacing(8)

        # 任务类型选择
        self.task_type_combo = ComboBox()
        self.task_type_combo.addItems([str(task_type) for task_type in BatchTaskType])
        self.task_type_combo.setCurrentText(str(BatchTaskType.FULL_PROCESS))

        # 任务类型说明
        self.task_type_descriptions = {
            str(BatchTaskType.TRANSCRIBE): self.tr("仅进行语音识别，生成字幕文件"),
            str(BatchTaskType.SUBTITLE): self.tr("对已有字幕进行分割、优化或翻译"),
            str(BatchTaskType.TRANS_SUB): self.tr("先转录再处理字幕，不合成视频"),
            str(BatchTaskType.FULL_PROCESS): self.tr("转录 → 字幕处理 → 合成视频"),
        }

        # 控制按钮
        self.add_file_btn = PushButton(self.tr("添加文件"), icon=FIF.ADD)
        self.start_all_btn = PrimaryPushButton(self.tr("开始处理"), icon=FIF.PLAY)
        self.clear_btn = PushButton(self.tr("清空列表"), icon=FIF.DELETE)

        # 添加到顶部布局
        top_layout.addWidget(self.task_type_combo)
        top_layout.addWidget(self.add_file_btn)
        top_layout.addWidget(self.clear_btn)

        top_layout.addStretch()
        top_layout.addWidget(self.start_all_btn)

        # 创建任务表格
        self.task_table = TableWidget()
        self.task_table.setColumnCount(5)
        self.task_table.setHorizontalHeaderLabels(["文件名", "进度", "状态", "输入完整路径", "输出文件"])

        # 设置表格样式
        self.task_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.task_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.task_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self.task_table.setColumnWidth(1, 120)  # 进度条列宽
        self.task_table.setColumnWidth(2, 100)  # 状态列宽

        self.task_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Interactive)
        self.task_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Interactive)
        self.task_table.setColumnHidden(3, True)
        self.task_table.setColumnWidth(3, 220)
        self.task_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.task_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.task_table.itemSelectionChanged.connect(self.show_selected_locations)

        # 设置行高
        self.task_table.verticalHeader().setDefaultSectionSize(56)  # 设置默认行高

        # 设置表格边框
        self.task_table.setBorderVisible(True)
        self.task_table.setBorderRadius(12)
        self.empty_state = EmptyTableState(self.task_table, "处理队列为空", "添加多个文件，或将文件拖入这里开始批量处理")

        # 设置表格不可编辑
        self.task_table.setEditTriggers(QTableWidget.NoEditTriggers)

        # 设置表格大小策略
        self.task_table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.task_table.setMinimumHeight(300)  # 设置最小高度

        # 连接双击信号
        self.task_table.doubleClicked.connect(self.on_table_double_clicked)

        # 添加到主布局
        main_layout.addLayout(top_layout)
        self.locations = FileLocationPanel(self)
        self.locations.set_outputs([], note=f"结果目录：{absolute_path(cfg.output_dir.value)}。选择队列中的文件可查看完整输入、输出路径。")
        main_layout.addWidget(self.locations)
        main_layout.addWidget(self.task_table)
        cfg.output_dir.valueChanged.connect(self.refresh_pending_locations)

        # 连接信号
        self.add_file_btn.clicked.connect(self.on_add_file_clicked)
        self.start_all_btn.clicked.connect(self.start_all_tasks)
        self.clear_btn.clicked.connect(self.clear_tasks)
        self.task_type_combo.currentTextChanged.connect(self.on_task_type_changed)

    def setup_connections(self):
        self.batch_thread.task_results.connect(self.update_actual_outputs)
        # 批处理线程信号连接
        self.batch_thread.task_progress.connect(self.update_task_progress)
        self.batch_thread.task_error.connect(self.on_task_error)
        self.batch_thread.task_completed.connect(self.on_task_completed)

        # 表格右键菜单
        self.task_table.setContextMenuPolicy(Qt.CustomContextMenu)  # type: ignore
        self.task_table.customContextMenuRequested.connect(self.show_context_menu)

    def on_add_file_clicked(self):
        task_type = self.task_type_combo.currentText()
        file_filter = ""
        if task_type in [
            BatchTaskType.TRANSCRIBE,
            BatchTaskType.TRANS_SUB,
            BatchTaskType.FULL_PROCESS,
        ]:
            # 获取所有支持的音视频格式
            audio_formats = [f"*.{fmt.value}" for fmt in SupportedAudioFormats]
            video_formats = [f"*.{fmt.value}" for fmt in SupportedVideoFormats]
            formats = audio_formats + video_formats
            file_filter = f"音视频文件 ({' '.join(formats)})"
        elif task_type == BatchTaskType.SUBTITLE:
            # 获取所有支持的字幕格式
            subtitle_formats = [f"*.{fmt.value}" for fmt in SupportedSubtitleFormats]
            file_filter = f"字幕文件 ({' '.join(subtitle_formats)})"

        files, _ = QFileDialog.getOpenFileNames(self, "选择文件", "", file_filter)
        if files:
            self.add_files(files)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        files = [url.toLocalFile() for url in event.mimeData().urls()]
        self.add_files(files)

    def add_files(self, file_paths):
        task_type = BatchTaskType(self.task_type_combo.currentText())

        # 展开文件夹为其中的文件（最多 3 层深度）
        max_depth = 3
        expanded = []
        for path in file_paths:
            if os.path.isdir(path):
                for root, dirs, files in os.walk(path):
                    depth = root.replace(path, "").count(os.sep)
                    if depth >= max_depth:
                        dirs.clear()
                        continue
                    expanded.extend(os.path.join(root, f) for f in files)
            else:
                expanded.append(path)
        file_paths = expanded

        # 检查文件是否存在并收集不存在的文件
        non_existent_files = []
        valid_files = []
        for file_path in file_paths:
            if not os.path.exists(file_path):
                non_existent_files.append(os.path.basename(file_path))
            else:
                valid_files.append(file_path)

        # 如果有不存在的文件，显示警告
        if non_existent_files:
            InfoBar.warning(
                title="文件不存在",
                content=f"以下文件不存在：\n{', '.join(non_existent_files)}",
                duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP,
                parent=self,
            )

        # 如果没有有效文件，直接返回
        if not valid_files:
            return

        # 对有效文件按文件名排序
        valid_files.sort(key=lambda x: os.path.basename(x).lower())

        # 空队列按首个文件识别任务类型。
        if self.task_table.rowCount() == 0:
            first_file = valid_files[0].lower()
            is_subtitle = any(
                first_file.endswith(f".{fmt.value}") for fmt in SupportedSubtitleFormats
            )
            if is_subtitle:
                self.task_type_combo.setCurrentText(str(BatchTaskType.SUBTITLE))
                task_type = BatchTaskType.SUBTITLE
            # elif is_media:
            #     self.task_type_combo.setCurrentText(str(BatchTaskType.FULL_PROCESS))
            #     task_type = BatchTaskType.FULL_PROCESS

        # 过滤文件类型
        valid_files = self.filter_files(valid_files, task_type)

        if not valid_files:
            InfoBar.warning(
                title="无效文件",
                content="请选择正确的文件类型",
                duration=INFOBAR_DURATION_WARNING,
                position=InfoBarPosition.TOP,
                parent=self,
            )
            return

        for file_path in valid_files:
            # 检查是否已存在相同任务
            exists = False
            for row in range(self.task_table.rowCount()):
                if self.task_table.item(row, 0).toolTip() == file_path:
                    exists = True
                    InfoBar.warning(
                        title="任务已存在",
                        content="任务已存在",
                        duration=INFOBAR_DURATION_WARNING,
                        position=InfoBarPosition.TOP_RIGHT,
                        parent=self,
                    )
                    break

            if not exists:
                self.add_task_to_table(file_path)

    def filter_files(self, file_paths, task_type: BatchTaskType):
        valid_extensions = {}

        # 根据任务类型设置有效的扩展名
        if task_type in [
            BatchTaskType.TRANSCRIBE,
            BatchTaskType.TRANS_SUB,
            BatchTaskType.FULL_PROCESS,
        ]:
            valid_extensions = {f".{fmt.value}" for fmt in SupportedAudioFormats} | {
                f".{fmt.value}" for fmt in SupportedVideoFormats
            }
        elif task_type == BatchTaskType.SUBTITLE:
            valid_extensions = {f".{fmt.value}" for fmt in SupportedSubtitleFormats}

        return [
            f
            for f in file_paths
            if any(f.lower().endswith(ext) for ext in valid_extensions)
        ]

    def preview_outputs(self, file_path):
        kind = BatchTaskType(self.task_type_combo.currentText())
        if kind == BatchTaskType.SUBTITLE:
            return subtitle_outputs(TaskFactory.create_subtitle_task(file_path))
        trans = TaskFactory.create_transcribe_task(file_path, need_next_task=kind != BatchTaskType.TRANSCRIBE)
        if kind == BatchTaskType.TRANSCRIBE:
            return transcription_outputs(trans)
        sub = TaskFactory.create_subtitle_task(trans.output_path, file_path, need_next_task=True)
        paths = subtitle_outputs(sub) + transcription_outputs(trans)
        if kind == BatchTaskType.FULL_PROCESS and cfg.need_video.value:
            paths.insert(0, TaskFactory.create_synthesis_task(file_path, sub.output_path).output_path)
        return paths

    def _set_output_item(self, row, paths, completed=False):
        item = QTableWidgetItem(paths[0] if paths else '尚未生成文件')
        item.setToolTip('\n'.join(paths))
        item.setData(Qt.UserRole, paths)
        item.setData(Qt.UserRole + 1, completed)
        self.task_table.setItem(row, 4, item)

    def show_selected_locations(self):
        row = self.task_table.currentRow()
        if row < 0 or not self.task_table.item(row, 4):
            self.locations.set_inputs([])
            self.locations.set_outputs([], note=f"结果目录：{absolute_path(cfg.output_dir.value)}。选择队列项查看完整路径。")
            return
        self.locations.set_inputs([self.task_table.item(row, 0).toolTip()])
        item = self.task_table.item(row, 4)
        self.locations.set_outputs(item.data(Qt.UserRole) or [], completed=bool(item.data(Qt.UserRole + 1)))

    def refresh_pending_locations(self, *args):
        for row in range(self.task_table.rowCount()):
            source = self.task_table.item(row, 0).toolTip()
            if source not in self.batch_thread.current_tasks:
                self._set_output_item(row, self.preview_outputs(source))
        self.show_selected_locations()

    def update_actual_outputs(self, source, paths):
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == source:
                self._set_output_item(row, paths, completed=True)
                break
        self.show_selected_locations()

    def add_task_to_table(self, file_path):
        file_path = absolute_path(file_path)
        row = self.task_table.rowCount()
        self.task_table.insertRow(row)

        # 文件名
        file_name = QTableWidgetItem(os.path.basename(file_path))
        file_name.setToolTip(file_path)
        self.task_table.setItem(row, 0, file_name)

        # 进度条
        progress_bar = ProgressBar()
        progress_bar.setRange(0, 100)
        progress_bar.setValue(0)
        progress_bar.setFixedHeight(18)
        self.task_table.setCellWidget(row, 1, progress_bar)

        # 状态
        status = QTableWidgetItem(str(BatchTaskStatus.WAITING))
        status.setTextAlignment(Qt.AlignCenter)  # type: ignore
        status.setForeground(Qt.gray)  # type: ignore  # 设置字体颜色为灰色
        status.setFont(studio_font())
        self.task_table.setItem(row, 2, status)
        self.task_table.setItem(row, 3, QTableWidgetItem(file_path))
        self._set_output_item(row, self.preview_outputs(file_path))
        self.task_table.setCurrentCell(row, 0)
        self.show_selected_locations()
        self.update_controls()

    def show_context_menu(self, pos):
        row = self.task_table.rowAt(pos.y())
        if row < 0:
            return

        menu = RoundMenu(parent=self)
        file_path = self.task_table.item(row, 0).toolTip()
        status = self.task_table.item(row, 2).text()

        start_action = Action(FIF.PLAY, "重试" if status == str(BatchTaskStatus.FAILED) else "开始")
        start_action.triggered.connect(lambda: self.start_task(file_path))
        menu.addAction(start_action)

        cancel_action = Action(FIF.CLOSE, "取消排队")
        cancel_action.triggered.connect(lambda: self.cancel_task(file_path))
        task = self.batch_thread.current_tasks.get(file_path)
        active = bool(task and task.status in (BatchTaskStatus.RUNNING, BatchTaskStatus.WAITING))
        cancel_action.setEnabled(bool(task and task.status == BatchTaskStatus.WAITING))
        menu.addAction(cancel_action)
        remove_action = Action(FIF.DELETE, "移除")
        remove_action.setEnabled(not active)
        remove_action.triggered.connect(lambda: self.remove_task(file_path))
        menu.addAction(remove_action)

        menu.addSeparator()
        open_folder_action = Action(FIF.FOLDER, "打开输出文件夹")
        open_folder_action.triggered.connect(lambda: self.open_output_folder(file_path))
        menu.addAction(open_folder_action)

        if status not in (str(BatchTaskStatus.WAITING), str(BatchTaskStatus.FAILED)):
            start_action.setEnabled(False)

        menu.exec_(self.task_table.viewport().mapToGlobal(pos))

    def open_output_folder(self, file_path: str):
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == file_path:
                self.task_table.setCurrentCell(row, 0)
                self.show_selected_locations()
                self.locations.open_output()
                return

    def update_task_progress(self, file_path: str, progress: int, status: str):
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == file_path:
                # 更新进度条
                progress_bar = self.task_table.cellWidget(row, 1)
                progress_bar.setValue(progress)
                # 更新状态
                self.task_table.item(row, 2).setText(status)
                break

    def on_task_error(self, file_path: str, error: str):
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == file_path:
                status_item = self.task_table.item(row, 2)
                status_item.setText(str(BatchTaskStatus.FAILED))
                status_item.setToolTip(error)
                break

        self.update_controls()

    def on_task_completed(self, file_path: str):
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == file_path:
                self.task_table.item(row, 2).setText(str(BatchTaskStatus.COMPLETED))
                self.task_table.item(row, 2).setForeground(QColor(colors()["success"]))
                break

        self.update_controls()

    @staticmethod
    def _collect_output_conflicts(file_paths, task_type):
        if task_type != BatchTaskType.FULL_PROCESS or not cfg.need_video.value:
            return []
        paths = dict.fromkeys(TaskFactory.get_synthesis_output_path(source) for source in file_paths)
        return [Path(value) for value in paths if Path(value).exists()]

    def start_all_tasks(self):
        waiting = [self.task_table.item(row, 0).toolTip() for row in range(self.task_table.rowCount()) if self.task_table.item(row, 2).text() == str(BatchTaskStatus.WAITING)]
        task_type = BatchTaskType(self.task_type_combo.currentText())
        conflicts = self._collect_output_conflicts(waiting, task_type)
        if conflicts and not confirm_overwrite(self, conflicts):
            return
        for source in waiting:
            self._enqueue_task(source, task_type, bool(conflicts))

    def start_task(self, file_path):
        task_type = BatchTaskType(self.task_type_combo.currentText())
        conflicts = self._collect_output_conflicts([file_path], task_type)
        if conflicts and not confirm_overwrite(self, conflicts):
            return
        self._enqueue_task(file_path, task_type, bool(conflicts))

    def _enqueue_task(self, file_path, task_type, overwrite_existing=False):
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() != file_path:
                continue
            status = self.task_table.item(row, 2)
            if status.text() not in (str(BatchTaskStatus.WAITING), str(BatchTaskStatus.FAILED)):
                return
            status.setText('排队中')
            self.update_controls()
            self.batch_thread.add_task(BatchTask(file_path, task_type, overwrite_existing=overwrite_existing))
            return

    def remove_task(self, file_path):
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == file_path:
                self.task_table.removeRow(row)
                break
        self.show_selected_locations()
        self.update_controls()

    def cancel_task(self, file_path: str):
        if not self.batch_thread.stop_task(file_path):
            return
        # 从表格中移除任务
        for row in range(self.task_table.rowCount()):
            if self.task_table.item(row, 0).toolTip() == file_path:
                self.task_table.removeRow(row)
                break

        self.show_selected_locations()
        self.update_controls()

    def clear_tasks(self):
        if self._has_active_tasks():
            return
        self.batch_thread.current_tasks.clear()
        self.task_table.setRowCount(0)
        self.show_selected_locations()
        self.update_controls()

    def _has_active_tasks(self):
        return any(task.status in (BatchTaskStatus.RUNNING, BatchTaskStatus.WAITING) for task in self.batch_thread.current_tasks.values()) or any(self.task_table.item(row, 2).text() in ('排队中', str(BatchTaskStatus.RUNNING)) for row in range(self.task_table.rowCount()))

    def update_controls(self):
        active = self._has_active_tasks()
        waiting = sum(self.task_table.item(row, 2).text() == str(BatchTaskStatus.WAITING) for row in range(self.task_table.rowCount()))
        self.task_type_combo.setEnabled(not active)
        self.clear_btn.setEnabled(self.task_table.rowCount() > 0 and not active)
        self.start_all_btn.setEnabled(waiting > 0)
        self.start_all_btn.setText('开始处理' + (f' ({waiting})' if waiting else ''))
        self.task_type_combo.setToolTip(self.task_type_descriptions.get(self.task_type_combo.currentText(), ''))
        self.empty_state.setVisible(self.task_table.rowCount() == 0)

    def on_task_type_changed(self, task_type):
        waiting = [self.task_table.item(row, 0).toolTip() for row in range(self.task_table.rowCount()) if self.task_table.item(row, 2).text() == str(BatchTaskStatus.WAITING)]
        compatible = len(self.filter_files(waiting, BatchTaskType(task_type))) == len(waiting)
        if self._has_active_tasks() or not compatible:
            self.task_type_combo.blockSignals(True)
            self.task_type_combo.setCurrentText(self._task_type)
            self.task_type_combo.blockSignals(False)
            InfoBar.warning('无法切换类型', '请先完成当前任务或移除不兼容的文件。', parent=self, duration=3500)
            return
        self._task_type = task_type
        self.refresh_pending_locations()
        self.update_controls()

    def closeEvent(self, event):
        self.batch_thread.stop_all()
        super().closeEvent(event)

    def on_table_double_clicked(self, index):
        """处理表格双击事件"""
        row = index.row()
        file_path = self.task_table.item(row, 0).toolTip()
        self.open_output_folder(file_path)

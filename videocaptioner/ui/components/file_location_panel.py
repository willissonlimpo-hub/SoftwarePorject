"""Compact result locations with optional source and file details."""
from pathlib import Path

from PyQt5.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import ComboBox, InfoBar, LineEdit, PushButton

from videocaptioner.core.utils.platform_utils import open_folder, reveal_in_explorer
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import absolute_path
from videocaptioner.ui.common.studio_theme import GlassPanel, label


class FileLocationPanel(GlassPanel):
    def __init__(self, parent=None):
        super().__init__(parent, radius=16)
        self.inputs = []
        self.outputs = []
        self._completed = False
        self._expanded = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        header = QHBoxLayout()
        self.title = label('输出位置', 'field')
        header.addWidget(self.title)
        self.count_label = label('', 'caption')
        header.addWidget(self.count_label)
        header.addStretch()
        self.change_button = PushButton('更改目录', self)
        self.change_button.clicked.connect(self.choose_directory)
        self.details_button = PushButton('详情', self)
        self.details_button.setCheckable(True)
        self.details_button.toggled.connect(self._toggle_details)
        header.addWidget(self.change_button)
        header.addWidget(self.details_button)
        layout.addLayout(header)
        self.output_row, self.output_edit, self.output_button = self._row('结果', '打开目录')
        layout.addWidget(self.output_row)
        self.result_selector = ComboBox(self)
        self.result_selector.setAccessibleName('查看本次所有输出文件')
        self.result_selector.currentIndexChanged.connect(self._select_output)
        layout.addWidget(self.result_selector)
        self.input_row, self.input_edit, self.input_button = self._row('来源', '定位文件')
        layout.addWidget(self.input_row)
        self.input_button.clicked.connect(self.reveal_input)
        self.output_button.clicked.connect(self.open_output)
        self.hint = label('', 'caption')
        self.hint.hide()
        self.set_inputs([])
        self.set_outputs([])
        for button in self.findChildren(PushButton):
            button.setProperty('controlSize', 'compact')
        for edit in (self.output_edit, self.input_edit):
            edit.setFixedHeight(36)

    def _row(self, name, action):
        container = QWidget(self)
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        caption = label(name, 'muted')
        caption.setFixedWidth(32)
        row.addWidget(caption)
        edit = LineEdit(self)
        edit.setReadOnly(True)
        edit.setMinimumWidth(0)
        edit.setAccessibleName(name + '完整路径')
        edit.setPlaceholderText('尚未选择文件')
        row.addWidget(edit, 1)
        copy = PushButton('复制', self)
        copy.setToolTip('复制全部结果路径' if name == '结果' else '复制来源路径')
        copy.clicked.connect(lambda: QApplication.clipboard().setText(edit.toolTip() or edit.text()))
        row.addWidget(copy)
        button = PushButton(action, self)
        row.addWidget(button)
        return container, edit, button

    def _toggle_details(self, expanded):
        self._expanded = expanded
        self.details_button.setText('收起' if expanded else '详情')
        self.input_row.setVisible(expanded)
        self.result_selector.setVisible(expanded and len(self.outputs) > 1)

    def set_inputs(self, paths):
        self.inputs = list(dict.fromkeys(absolute_path(p) for p in paths if p))
        self._display(self.input_edit, self.inputs)
        self.input_button.setEnabled(bool(self.inputs) and Path(self.inputs[0]).exists())
        self.input_row.setVisible(self._expanded)

    def set_outputs(self, paths, completed=False, note=''):
        self.outputs = list(dict.fromkeys(absolute_path(p) for p in paths if p))
        self._completed = completed
        self._display(self.output_edit, self.outputs or [absolute_path(cfg.output_dir.value)])
        self.output_button.setEnabled(True)
        self.title.setText('已保存' if completed else '输出位置')
        self.count_label.setText(f'{len(self.outputs)} 个文件' if len(self.outputs) > 1 else '')
        self.result_selector.blockSignals(True)
        self.result_selector.clear()
        self.result_selector.addItems([Path(p).name for p in self.outputs])
        self.result_selector.blockSignals(False)
        self.result_selector.setVisible(self._expanded and len(self.outputs) > 1)
        extra = ' · '.join(Path(p).name for p in self.outputs)
        message = note or ('已保存' if completed else '运行后保存到此处；更改目录对后续任务生效。')
        self.hint.setText(message + (' ' + extra if extra else ''))
        self.title.setToolTip(self.hint.text())
        self.details_button.setToolTip('查看来源路径及全部输出文件')

    def _select_output(self, index):
        if 0 <= index < len(self.outputs):
            self.output_edit.setText(self.outputs[index])
            self.output_edit.setCursorPosition(len(self.output_edit.text()))

    @staticmethod
    def _display(edit, paths):
        edit.setText(paths[0] if paths else '')
        edit.setToolTip('\n'.join(paths))
        edit.setCursorPosition(len(edit.text()))

    def set_busy(self, busy):
        self.change_button.setEnabled(not busy)

    def choose_directory(self):
        folder = QFileDialog.getExistingDirectory(self, '选择结果目录', absolute_path(cfg.output_dir.value))
        if folder:
            cfg.set(cfg.output_dir, absolute_path(folder))

    def reveal_input(self):
        if self.inputs and Path(self.inputs[0]).exists():
            reveal_in_explorer(self.inputs[0])

    def open_output(self):
        folder = Path(self.output_edit.text() or self.outputs[0]).parent if self.outputs else Path(absolute_path(cfg.output_dir.value))
        try:
            folder.mkdir(parents=True, exist_ok=True)
            open_folder(str(folder))
        except OSError as exc:
            InfoBar.error('无法打开目录', str(exc), parent=self, duration=5000)

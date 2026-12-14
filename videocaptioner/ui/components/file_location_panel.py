"""Shared source/result locations for all workflow pages."""

from pathlib import Path

from PyQt5.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QVBoxLayout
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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        title_row = QHBoxLayout()
        self.title = label("文件位置", "field")
        title_row.addWidget(self.title)
        title_row.addStretch()
        self.change_button = PushButton("更改结果目录", self)
        self.change_button.clicked.connect(self.choose_directory)
        title_row.addWidget(self.change_button)
        layout.addLayout(title_row)
        self.input_edit, self.input_button = self._row(layout, "输入", "定位输入")
        self.output_edit, self.output_button = self._row(layout, "输出", "打开目录")
        self.result_selector = ComboBox(self)
        self.result_selector.setAccessibleName("查看本次所有输出文件")
        self.result_selector.currentIndexChanged.connect(self._select_output)
        self.result_selector.hide()
        layout.addWidget(self.result_selector)
        self.input_button.clicked.connect(self.reveal_input)
        self.output_button.clicked.connect(self.open_output)
        self.hint = label("", "caption")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.set_inputs([])
        self.set_outputs([])

    def _row(self, layout, name, action):
        row = QHBoxLayout()
        caption = label(name, "muted")
        caption.setFixedWidth(32)
        row.addWidget(caption)
        edit = LineEdit(self)
        edit.setReadOnly(True)
        edit.setMinimumWidth(0)
        edit.setAccessibleName(name + "完整路径")
        edit.setPlaceholderText("尚未选择文件" if name == "输入" else "选择输入后显示完整输出路径")
        row.addWidget(edit, 1)
        copy = PushButton("复制", self)
        copy.clicked.connect(
            lambda: QApplication.clipboard().setText(edit.toolTip() or edit.text())
        )
        row.addWidget(copy)
        button = PushButton(action, self)
        row.addWidget(button)
        layout.addLayout(row)
        return edit, button

    def set_inputs(self, paths):
        self.inputs = [absolute_path(p) for p in paths if p]
        self._display(self.input_edit, self.inputs)
        self.input_button.setEnabled(bool(self.inputs) and Path(self.inputs[0]).exists())

    def set_outputs(self, paths, completed=False, note=""):
        self.outputs = [absolute_path(p) for p in paths if p]
        self._display(self.output_edit, self.outputs)
        self.output_button.setEnabled(bool(self.outputs))
        self.title.setText("文件位置 · 已保存" if completed else "文件位置 · 保存预览")
        self.result_selector.blockSignals(True)
        self.result_selector.clear()
        self.result_selector.addItems([Path(p).name for p in self.outputs])
        self.result_selector.blockSignals(False)
        self.result_selector.setVisible(len(self.outputs) > 1)
        extra = (
            f" 共 {len(self.outputs)} 个文件，可从上方列表选择；复制可获取全部路径。"
            if len(self.outputs) > 1
            else ""
        )
        if len(self.outputs) == 1:
            extra = f" 文件名：{Path(self.outputs[0]).name}"
        message = note or (
            "已保存，可打开目录查看。"
            if completed
            else "按输入文件名分文件夹保存；更改目录对后续任务生效。"
        )
        self.hint.setText(message + extra)

    def _select_output(self, index):
        if 0 <= index < len(self.outputs):
            self.output_edit.setText(self.outputs[index])
            self.output_edit.setCursorPosition(len(self.output_edit.text()))

    @staticmethod
    def _display(edit, paths):
        edit.setText(paths[0] if paths else "")
        edit.setToolTip("\n".join(paths))
        edit.setCursorPosition(len(edit.text()))

    def set_busy(self, busy):
        self.change_button.setEnabled(not busy)

    def choose_directory(self):
        folder = QFileDialog.getExistingDirectory(
            self, "选择统一的结果保存目录", absolute_path(cfg.output_dir.value)
        )
        if folder:
            cfg.set(cfg.output_dir, absolute_path(folder))

    def reveal_input(self):
        if self.inputs and Path(self.inputs[0]).exists():
            reveal_in_explorer(self.inputs[0])

    def open_output(self):
        if not self.outputs:
            return
        folder = Path(self.output_edit.text() or self.outputs[0]).parent
        try:
            folder.mkdir(parents=True, exist_ok=True)
            open_folder(str(folder))
        except OSError as exc:
            InfoBar.error("无法打开输出目录", str(exc), parent=self, duration=5000)

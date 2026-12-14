from pathlib import Path
from typing import Sequence

from PyQt5.QtWidgets import QTextEdit
from qfluentwidgets import BodyLabel, MessageBoxBase, TextEdit

from videocaptioner.ui.common.studio_theme import polish_dialog


def _unique_paths(paths: Sequence[str | Path]) -> list[Path]:
    result: list[Path] = []
    seen: set[str] = set()
    for raw_path in paths:
        if not raw_path:
            continue
        path = Path(raw_path)
        key = str(path).casefold()
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


class OverwriteConfirmDialog(MessageBoxBase):
    """确认是否覆盖已存在的输出文件。"""

    def __init__(
        self,
        paths: Sequence[str | Path],
        parent=None,
    ):
        self.paths = _unique_paths(paths)
        super().__init__(parent)
        self._setup_ui()
        self.widget.setMinimumWidth(520)
        self.cancelButton.setFocus()
        self.cancelButton.setDefault(True)
        self.yesButton.setDefault(False)

    def _setup_ui(self):
        self.titleLabel = BodyLabel(self.tr("文件已存在"), self)
        if len(self.paths) == 1:
            message = self.tr("目标输出文件已存在，是否覆盖？")
        else:
            message = self.tr("以下 {} 个输出文件已存在，是否全部覆盖？").format(
                len(self.paths)
            )
        self.messageLabel = BodyLabel(message, self)
        self.messageLabel.setWordWrap(True)

        self.path_edit = TextEdit(self)
        self.path_edit.setReadOnly(True)
        self.path_edit.setPlainText("\n".join(str(path) for path in self.paths))
        self.path_edit.setMinimumHeight(84)
        self.path_edit.setMaximumHeight(160)
        self.path_edit.setLineWrapMode(QTextEdit.WidgetWidth)

        self.hintLabel = BodyLabel(self.tr("覆盖后原文件内容将无法恢复。"), self)
        self.hintLabel.setWordWrap(True)

        self.viewLayout.addWidget(self.titleLabel)
        self.viewLayout.addWidget(self.messageLabel)
        self.viewLayout.addWidget(self.path_edit)
        self.viewLayout.addWidget(self.hintLabel)

        self.yesButton.setText(self.tr("覆盖"))
        self.cancelButton.setText(self.tr("取消"))


def confirm_overwrite(
    parent,
    paths: Sequence[str | Path],
) -> bool:
    if not _unique_paths(paths):
        return True
    dialog = OverwriteConfirmDialog(paths, parent)
    polish_dialog(dialog)
    return bool(dialog.exec())

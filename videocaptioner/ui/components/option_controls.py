"""Consistent labelled choices and switches for workflow pages."""
from PyQt5.QtWidgets import QVBoxLayout, QWidget
from qfluentwidgets import CheckBox, ComboBox

from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.studio_theme import label


def option_field(title, control, parent=None):
    field = QWidget(parent)
    field.setMinimumWidth(0)
    layout = QVBoxLayout(field)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    caption = label(title, 'caption', field)
    caption.setBuddy(control)
    layout.addWidget(caption)
    layout.addWidget(control)
    control.setAccessibleName(title)
    control.setMinimumHeight(36)
    return field


class ConfigCombo(ComboBox):
    def __init__(self, item, choices, parent=None):
        super().__init__(parent)
        self.config_item = item
        self.choices = list(choices)
        self.addItems([text for text, value in self.choices])
        self.sync(item.value)
        self.currentIndexChanged.connect(self._commit)
        item.valueChanged.connect(self.sync)

    def sync(self, value):
        index = next((i for i, (_, option) in enumerate(self.choices) if option == value), -1)
        self.blockSignals(True)
        self.setCurrentIndex(index)
        self.blockSignals(False)

    def _commit(self, index):
        if 0 <= index < len(self.choices):
            cfg.set(self.config_item, self.choices[index][1])


class ConfigCheckBox(CheckBox):
    def __init__(self, text, item, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setAccessibleName(text)
        self.setChecked(item.value)
        self.stateChanged.connect(lambda state: cfg.set(item, bool(state)))
        item.valueChanged.connect(self.sync)

    def sync(self, value):
        self.blockSignals(True)
        self.setChecked(value)
        self.blockSignals(False)

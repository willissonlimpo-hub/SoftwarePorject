from typing import Callable, Optional

from PyQt5.QtCore import QObject
from PyQt5.QtWidgets import QWidget
from qfluentwidgets import Action, CommandBar, ConfigItem, FluentIconBase, qconfig


class ConfigToggleAction:
    """基于 ConfigItem 的可勾选 CommandBar 按钮统一封装"""

    def __init__(
        self,
        icon: FluentIconBase,
        text: str,
        config_item: ConfigItem,
        *,
        parent: Optional[QObject] = None,
        tooltip: Optional[str] = None,
        on_changed: Optional[Callable[[bool], None]] = None,
        on_triggered: Optional[Callable[[bool], None]] = None,
    ) -> None:
        self.config_item = config_item
        self._on_changed = on_changed
        self._on_triggered = on_triggered
        self._widget: Optional[QWidget] = None

        self.action = Action(
            icon,
            text,
            parent=parent,
            checkable=True,
            triggered=self._handle_triggered,
        )
        if tooltip:
            self.action.setToolTip(tooltip)
        self.action.setChecked(bool(config_item.value))
        config_item.valueChanged.connect(self._sync_from_config)

    @property
    def widget(self) -> Optional[QWidget]:
        return self._widget

    def add_to(self, command_bar: CommandBar) -> "ConfigToggleAction":
        widget = command_bar.addAction(self.action)
        widget.setProperty("studioPrimaryChecked", True)
        self._widget = widget
        return self

    def is_checked(self) -> bool:
        return self.action.isChecked()

    def set_checked(self, checked: bool) -> None:
        checked = bool(checked)
        if self.config_item.value != checked:
            qconfig.set(self.config_item, checked)
        self.action.setChecked(bool(self.config_item.value))

    def set_enabled(self, enabled: bool) -> None:
        self.action.setEnabled(enabled)

    def _sync_from_config(self, value: object) -> None:
        checked = bool(value)
        self.action.setChecked(checked)
        if self._on_changed is not None:
            self._on_changed(checked)

    def _handle_triggered(self, checked: bool) -> None:
        qconfig.set(self.config_item, checked)
        checked = bool(self.config_item.value)
        self.action.setChecked(checked)
        if self._on_triggered is not None:
            self._on_triggered(checked)

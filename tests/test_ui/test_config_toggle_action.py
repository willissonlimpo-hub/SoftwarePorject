"""Tests for the shared ConfigToggleAction component."""

import sys

import pytest
from PyQt5.QtWidgets import QApplication, QWidget
from qfluentwidgets import BoolValidator, CommandBar, ConfigItem
from qfluentwidgets import FluentIcon as FIF

import videocaptioner.ui.components.ConfigToggleAction as config_toggle_module
from videocaptioner.ui.components.ConfigToggleAction import ConfigToggleAction


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    yield app


@pytest.fixture
def config_item():
    return ConfigItem("TestToggle", "Enabled", False, BoolValidator())


@pytest.fixture
def parent(qapp):
    return QWidget()


@pytest.fixture
def config_setter(monkeypatch):
    calls = []

    def fake_set(item, value, save=True, copy=True):
        calls.append((item, value))
        item.value = bool(value)

    monkeypatch.setattr(config_toggle_module.qconfig, "set", fake_set)
    return calls


def _make_toggle(config_item, parent, **kwargs):
    defaults = {
        "parent": parent,
        "tooltip": "toggle tooltip",
    }
    defaults.update(kwargs)
    return ConfigToggleAction(
        FIF.LANGUAGE,
        "Test toggle",
        config_item,
        **defaults,
    )


def test_initializes_from_config_and_applies_primary_style(
    qapp, parent, config_item, config_setter
):
    config_item.value = True
    bar = CommandBar()
    toggle = _make_toggle(config_item, parent)

    assert toggle.is_checked()
    assert toggle.widget is None

    assert toggle.add_to(bar) is toggle
    widget = toggle.widget
    assert widget is not None
    assert widget in bar.findChildren(type(widget))
    assert widget.property("studioPrimaryChecked") is True
    assert toggle.action.toolTip() == "toggle tooltip"
    assert toggle.action.isCheckable()
    assert toggle.action in bar.actions()


def test_trigger_writes_config_and_notifies_both_callbacks(
    qapp, parent, config_item, config_setter
):
    changes = []
    triggers = []
    bar = CommandBar()
    toggle = _make_toggle(
        config_item,
        parent,
        on_changed=lambda checked: changes.append(checked),
        on_triggered=lambda checked: triggers.append(checked),
    ).add_to(bar)

    toggle.action.trigger()

    assert config_setter == [(config_item, True)]
    assert config_item.value is True
    assert toggle.is_checked()
    assert changes == [True]
    assert triggers == [True]


def test_external_config_change_only_syncs_state_and_on_changed(
    qapp, parent, config_item, config_setter
):
    changes = []
    triggers = []
    bar = CommandBar()
    toggle = _make_toggle(
        config_item,
        parent,
        on_changed=lambda checked: changes.append(checked),
        on_triggered=lambda checked: triggers.append(checked),
    ).add_to(bar)

    config_item.value = True

    assert toggle.is_checked()
    assert changes == [True]
    assert triggers == []
    assert config_setter == []


def test_set_checked_updates_config_without_local_trigger(
    qapp, parent, config_item, config_setter
):
    changes = []
    triggers = []
    bar = CommandBar()
    toggle = _make_toggle(
        config_item,
        parent,
        on_changed=lambda checked: changes.append(checked),
        on_triggered=lambda checked: triggers.append(checked),
    ).add_to(bar)

    toggle.set_checked(True)

    assert config_setter == [(config_item, True)]
    assert config_item.value is True
    assert toggle.is_checked()
    assert changes == [True]
    assert triggers == []

    toggle.set_checked(True)
    assert config_setter == [(config_item, True)]


def test_set_enabled_delegates_to_action(
    qapp, parent, config_item, config_setter
):
    bar = CommandBar()
    toggle = _make_toggle(config_item, parent).add_to(bar)

    toggle.set_enabled(False)
    assert not toggle.action.isEnabled()
    assert not toggle.widget.isEnabled()

    toggle.set_enabled(True)
    assert toggle.action.isEnabled()
    assert toggle.widget.isEnabled()

"""Light-control contrast, typography, single-line history and responsive scrolling."""

import pytest
from PyQt5.QtCore import QPoint, QPointF, Qt
from PyQt5.QtGui import QFont, QFontDatabase, QFontMetrics, QWheelEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget
from qfluentwidgets import ScrollArea, TableWidget, Theme, setTheme

from videocaptioner.ui.common import studio_theme
from videocaptioner.ui.common.rust_glass_material import material_color, palette
from videocaptioner.ui.common.scrolling import configure_scrolling, is_scrolling


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(params=[QScrollArea, ScrollArea])
def area(qapp, request):
    area = request.param()
    content = QWidget()
    content.resize(1400, 2000)
    area.setWidget(content)
    area.resize(400, 280)
    configure_scrolling(area)
    area.show()
    qapp.processEvents()
    yield area
    area.close()
    area.deleteLater()
    qapp.processEvents()


def wheel(area, dy=0, dx=0, pixels=False, modifiers=Qt.NoModifier):
    delta = QPoint(dx, dy)
    event = QWheelEvent(QPointF(80, 80), QPointF(80, 80),
                        delta if pixels else QPoint(), QPoint() if pixels else delta,
                        Qt.NoButton, modifiers, Qt.NoScrollPhase, False)
    QApplication.sendEvent(area.viewport(), event)
    return event


def test_pixels_are_immediate_on_both_axes(area):
    wheel(area, -47, -23, pixels=True)
    assert area.verticalScrollBar().value() == 47
    assert area.horizontalScrollBar().value() == 23
    assert is_scrolling(area.widget())
    QTest.qWait(190)
    assert not is_scrolling(area.widget())


def test_wheel_finishes_quickly_and_reverses_without_queue(area):
    bar = area.verticalScrollBar()
    bar.setValue(500)
    wheel(area, -120)
    QTest.qWait(60)
    assert bar.value() > 500
    before_reverse = bar.value()
    wheel(area, 120)
    QTest.qWait(180)
    assert bar.value() < before_reverse
    assert area._atrium_scroll_activity.animations[bar].state() == 0


def test_high_resolution_angle_and_shift_horizontal(area):
    wheel(area, -30)
    QTest.qWait(180)
    assert area.verticalScrollBar().value() > 0
    before = area.verticalScrollBar().value()
    wheel(area, -120, modifiers=Qt.ShiftModifier)
    QTest.qWait(180)
    assert area.horizontalScrollBar().value() > 0
    assert area.verticalScrollBar().value() == before


def test_boundary_does_not_accept_or_start_animation(area):
    event = wheel(area, 120)
    assert not event.isAccepted()
    assert not area._atrium_scroll_activity.active
    wheel(area, -40, pixels=True)
    area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    event = wheel(area, -40, pixels=True)
    assert not event.isAccepted()


def test_installation_is_idempotent_and_safe_for_non_widgets(area):
    original = area._atrium_scroll_activity
    configure_scrolling(area)
    assert area._atrium_scroll_activity is original
    assert not is_scrolling(None)
    assert not is_scrolling(QApplication.instance())


def test_nested_boundary_wheel_reaches_outer_area(qapp):
    outer = QScrollArea()
    content = QWidget()
    content.setMinimumHeight(1800)
    layout = QVBoxLayout(content)
    inner = ScrollArea()
    inner_content = QWidget()
    inner_content.resize(200, 1000)
    inner.setWidget(inner_content)
    inner.setFixedHeight(200)
    layout.addWidget(inner)
    layout.addStretch()
    outer.setWidget(content)
    outer.resize(400, 300)
    configure_scrolling(inner)
    configure_scrolling(outer)
    outer.show()
    qapp.processEvents()
    inner.verticalScrollBar().setValue(inner.verticalScrollBar().maximum())
    wheel(inner, -120)
    QTest.qWait(180)
    assert outer.verticalScrollBar().value() > 0
    outer.close()
    outer.deleteLater()


def test_light_controls_use_translucent_faces_and_soft_rims():
    light = palette()
    assert 65 <= material_color(light['field']).alpha() <= 100
    assert 30 <= material_color(light['controlBorder']).alpha() <= 50
    assert material_color(light['selected']).alpha() >= 75


def test_font_prefers_available_chinese_family(qapp):
    studio_theme.initialize_fonts()
    installed = set(QFontDatabase().families())
    preferred = [name for name in studio_theme.FONT_PREFERENCES if name in installed]
    assert preferred
    assert studio_theme.FONT_FAMILIES == preferred
    assert studio_theme.studio_font().pixelSize() == 14
    assert studio_theme.studio_font().families()[0] == preferred[0]


def test_history_function_column_never_wraps(qapp, monkeypatch, tmp_path):
    from videocaptioner.ui.view import llm_logs_interface as ui
    log = tmp_path / 'requests.jsonl'
    log.write_text('', encoding='utf-8')
    monkeypatch.setattr(ui, 'LLM_LOG_FILE', log)
    monkeypatch.setattr(ui, 'LOG_PATH', tmp_path)
    page = ui.LLMLogsInterface()
    assert not page.table.wordWrap()
    metrics = QFontMetrics(page.table.font())
    assert page.table.columnWidth(1) >= max(metrics.horizontalAdvance(name) for name in ui.STAGES.values()) + 20
    assert page.table.textElideMode() == Qt.ElideRight
    page.deleteLater()


def test_table_scroll_is_per_pixel(qapp):
    table = TableWidget()
    configure_scrolling(table)
    assert table.verticalScrollMode() == table.ScrollPerPixel
    table.deleteLater()


def test_scroll_motion_skips_refraction_then_restores_it(qapp, monkeypatch):
    monkeypatch.setenv("ZHIMU_GLASS_DISABLE", "1")
    setTheme(Theme.LIGHT, save=False)
    studio_theme.initialize_fonts()
    scene = studio_theme.GlassBackdrop()
    scene.resize(700, 500)
    area = ScrollArea(scene)
    area.setGeometry(10, 10, 650, 450)
    content = QWidget()
    content.resize(600, 1400)
    panel = studio_theme.GlassPanel(content)
    panel.setGeometry(20, 50, 400, 200)
    area.setWidget(content)
    configure_scrolling(area)
    scene.show()
    QTest.qWait(80)
    calls = []
    original = studio_theme.refract
    monkeypatch.setattr(studio_theme, 'refract', lambda *args: (calls.append(args), original(*args))[1])
    wheel(area, -40, pixels=True)
    panel.grab()
    assert not calls
    QTest.qWait(220)
    panel.grab()
    assert calls
    scene._gpu_scene.close()
    scene.close()
    scene.deleteLater()


def test_regional_ink_cache_invalidates_on_move_and_theme(qapp, monkeypatch):
    studio_theme.initialize_fonts()
    setTheme(Theme.LIGHT, save=False)
    scene = studio_theme.GlassBackdrop()
    scene.resize(600, 400)
    child = QWidget(scene)
    child.setGeometry(20, 20, 100, 40)
    scene.show()
    qapp.processEvents()
    calls = []
    original = studio_theme.relative_luminance
    monkeypatch.setattr(studio_theme, 'relative_luminance', lambda *args: (calls.append(args), original(*args))[1])
    child._atrium_color_key = None
    studio_theme.colors(child)
    count = len(calls)
    assert count > 0
    studio_theme.colors(child)
    assert len(calls) == count
    child.move(50, 50)
    studio_theme.colors(child)
    assert len(calls) > count
    key = child._atrium_color_key
    setTheme(Theme.DARK, save=False)
    studio_theme.colors(child)
    assert child._atrium_color_key != key
    scene.resize(650, 450)
    studio_theme.colors(child)
    assert child._atrium_color_key != key
    scene.close()
    scene.deleteLater()
    setTheme(Theme.LIGHT, save=False)


def test_tiny_angle_steps_accumulate_instead_of_disappearing(area):
    area.verticalScrollBar().setSingleStep(1)
    for _ in range(10):
        assert wheel(area, -1).isAccepted()
    QTest.qWait(180)
    assert area.verticalScrollBar().value() >= 3


def test_ctrl_wheel_is_left_to_native_zoom(area):
    event = QWheelEvent(QPointF(80, 80), QPointF(80, 80), QPoint(), QPoint(0, -120),
                        Qt.NoButton, Qt.ControlModifier, Qt.NoScrollPhase, False)
    assert not area._atrium_scroll_activity.eventFilter(area.viewport(), event)
    assert not area._atrium_scroll_activity.active


def test_keyboard_and_scrollbar_changes_still_work(area):
    bar = area.verticalScrollBar()
    bar.setValue(200)
    area.setFocus()
    QTest.keyClick(area, Qt.Key_Down)
    assert bar.value() > 200
    assert is_scrolling(area.widget())

def test_keyboard_interrupts_pending_wheel_animation(area):
    area.verticalScrollBar().setValue(200)
    wheel(area, -120)
    QTest.qWait(30)
    area.setFocus()
    QTest.keyClick(area, Qt.Key_Down)
    assert all(animation.state() == 0 for animation in area._atrium_scroll_activity.animations.values())


@pytest.mark.parametrize("weight", [QFont.Normal, QFont.Medium, QFont.DemiBold, QFont.Bold])
def test_ui_font_uses_installed_weights_and_native_rasterization(qapp, weight):
    studio_theme.initialize_fonts()
    font = studio_theme.studio_font(14, weight)
    assert font.weight() in studio_theme._available_font_weights(font.families()[0])
    assert font.hintingPreference() == QFont.PreferFullHinting
    assert font.styleStrategy() == QFont.PreferDefault


def test_panels_do_not_redirect_child_text_through_shadow_effect(qapp):
    panel = studio_theme.GlassPanel()
    panel.show()
    qapp.processEvents()
    assert panel.graphicsEffect() is None
    panel.close()
    panel.deleteLater()


def test_stylesheet_and_font_agree_on_real_heading_weight(qapp):
    from PyQt5.QtWidgets import QLabel

    studio_theme.initialize_fonts()
    root = QWidget()
    title, body = QLabel("工作台", root), QLabel("识别引擎", root)
    title.setProperty("role", "pageTitle")
    root.setStyleSheet(studio_theme.shell_styles())
    studio_theme.polish_controls(root)
    root.show()
    qapp.processEvents()
    try:
        weights = studio_theme._available_font_weights(studio_theme.FONT_FAMILIES[0])
        assert title.font().weight() in weights
        assert title.font().weight() == studio_theme.studio_font(20, QFont.Bold).weight()
        assert body.font().weight() == QFont.Normal
    finally:
        root.close()
        root.deleteLater()


@pytest.mark.parametrize("kind", ["button", "workflow", "checkbox"])
def test_control_press_feedback_is_interruptible_and_preserves_clicks(qapp, kind, monkeypatch):
    from PyQt5.QtCore import QEvent
    from PyQt5.QtWidgets import QPushButton

    from videocaptioner.ui.common.config import cfg
    from videocaptioner.ui.components.option_controls import ConfigCheckBox

    monkeypatch.setattr(cfg, "save", lambda: None)

    if kind == "button":
        root = QWidget()
        control = QPushButton("操作", root)
        control.resize(140, 40)
        root.resize(160, 60)
        studio_theme.polish_controls(root)
    elif kind == "workflow":
        root = studio_theme.WorkflowTabs()
        root.addItem("services", "服务", lambda: None)
        control = root.items["services"]
        root.resize(200, 54)
    else:
        # Use an isolated config item to avoid changing the user's preferences.
        from qfluentwidgets import BoolValidator, ConfigItem
        root = QWidget()
        control = ConfigCheckBox("选项", ConfigItem("test", "choice", False, BoolValidator()), root)
        control.resize(140, 40)
        root.resize(160, 60)
    clicked = []
    control.clicked.connect(lambda *args: clicked.append(True))
    root.show()
    qapp.processEvents()
    original = control.geometry()
    try:
        QTest.mousePress(control, Qt.LeftButton, pos=control.rect().center())
        QTest.qWait(60)
        assert 0 < float(control.property("studioPress")) <= 1
        QTest.mouseRelease(control, Qt.LeftButton, pos=control.rect().center())
        assert len(clicked) == 1
        assert control.property("studioKeyboardFocus") is False
        QTest.qWait(220)
        assert float(control.property("studioPress")) == pytest.approx(0)
        assert control.geometry() == original
        QTest.mousePress(control, Qt.LeftButton, pos=control.rect().center())
        QTest.qWait(30)
        qapp.sendEvent(control, QEvent(QEvent.FocusOut))
        assert float(control.property("studioPress")) == 0
        control.setEnabled(False)
        assert float(control.property("studioPress")) == 0
        assert float(control.property("studioHover")) == 0
        control.setEnabled(True)
        control.setFocus()
        QTest.keyPress(control, Qt.Key_Space)
        assert float(control.property("studioPress")) == 1
        assert control.property("studioKeyboardFocus") is True
        QTest.keyRelease(control, Qt.Key_Space)
        assert float(control.property("studioPress")) == 0
    finally:
        root.close()
        root.deleteLater()


def test_drag_cancel_and_repeated_press_do_not_stick(qapp):
    from PyQt5.QtCore import QEvent
    from PyQt5.QtGui import QMouseEvent
    from PyQt5.QtWidgets import QPushButton

    root = QWidget()
    button = QPushButton("操作", root)
    button.resize(140, 40)
    root.resize(180, 70)
    studio_theme.polish_controls(root)
    clicked = []
    button.clicked.connect(lambda: clicked.append(True))
    root.show()
    qapp.processEvents()
    try:
        QTest.mousePress(button, Qt.LeftButton, pos=button.rect().center())
        QTest.qWait(30)
        first = float(button.property("studioPress"))
        event = QMouseEvent(QEvent.MouseMove, QPointF(-10, -10), Qt.NoButton,
                            Qt.LeftButton, Qt.NoModifier)
        qapp.sendEvent(button, event)
        assert float(button.property("studioPress")) == first  # retargets from this frame
        QTest.qWait(110)
        assert float(button.property("studioPress")) == 0
        QTest.mouseRelease(button, Qt.LeftButton, pos=QPoint(-10, -10))
        assert not clicked
        for _ in range(4):
            QTest.mouseClick(button, Qt.LeftButton, pos=button.rect().center())
        QTest.qWait(220)
        assert len(clicked) == 4
        assert float(button.property("studioPress")) == 0
        assert button._studio_press_animation.state() == 0
        QTest.mousePress(button, Qt.RightButton)
        assert float(button.property("studioPress")) == 0
        QTest.mouseRelease(button, Qt.RightButton)
    finally:
        root.close()
        root.deleteLater()

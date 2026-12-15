"""Native fallback coverage for rust-glass materials and shared control behavior."""

import pytest
from PyQt5.QtCore import QPoint, QRectF, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QTextEdit
from qfluentwidgets import Action, InfoBar, LineEdit, MessageBoxBase, RoundMenu, Theme, setTheme

from videocaptioner.ui.common.rust_glass_material import (
    backdrop_image,
    continuous_rect,
    ink_is_dark,
    lens_mesh,
    material_color,
    palette,
    refract,
    relative_luminance,
    to_pillow,
)
from videocaptioner.ui.common.studio_theme import (
    GlassBackdrop,
    GlassPanel,
    WorkflowTabs,
    colors,
    initialize_fonts,
    polish_controls,
)


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def scene(qapp, monkeypatch):
    monkeypatch.setenv("ZHIMU_GLASS_DISABLE", "1")
    setTheme(Theme.LIGHT, save=False)
    initialize_fonts()
    root = GlassBackdrop()
    root.resize(900, 700)
    root.show()
    yield root
    root._gpu_scene.close()
    root.close()
    root.deleteLater()
    qapp.processEvents()
    setTheme(Theme.LIGHT, save=False)


@pytest.mark.parametrize("previous", [True, False])
def test_ink_threshold_hysteresis(previous):
    assert ink_is_dark(0.51, previous)
    assert not ink_is_dark(0.41, previous)
    assert ink_is_dark(0.46, previous) == previous
    assert ink_is_dark(0.50, previous) == previous
    assert ink_is_dark(0.42, previous) == previous


@pytest.mark.parametrize("dark", [True, False])
def test_all_material_colors_parse_with_alpha(dark):
    for name, value in palette(dark).items():
        color = material_color(value)
        assert color.isValid(), name
        if value.startswith("rgba"):
            assert 0 < color.alpha() < 255, name
    assert material_color(palette(dark)["selected"]).blue() == 255


def test_capsule_has_round_ends_not_squared_corners():
    path = continuous_rect(QRectF(0, 0, 120, 40), 20)
    assert path.contains(QRectF(20, 1, 80, 38))
    assert not path.contains(QPoint(1, 1))
    assert not path.contains(QPoint(119, 39))


def test_refraction_preserves_center_and_opaque_pixels(qapp):
    image = backdrop_image(300, 180)
    source = to_pillow(image)
    result = refract(source, (0, 0, 300, 180), 24)
    assert result.size() == image.size()
    assert result.pixelColor(150, 90) == image.pixelColor(150, 90)
    assert result.pixelColor(12, 12).alpha() == 255
    assert result != image
    lens_mesh.cache_clear()
    lens_mesh(100, 40, 20)
    lens_mesh(100, 40, 20)
    assert lens_mesh.cache_info().hits == 1


def test_surface_cache_tracks_geometry_and_theme(scene):
    panel = GlassPanel(scene)
    panel.setGeometry(30, 40, 320, 180)
    panel.show()
    QTest.qWait(70)
    panel.grab()
    lens = panel._atrium_lens
    panel.grab()
    assert panel._atrium_lens is lens
    panel.move(80, 90)
    panel.grab()
    assert panel._atrium_lens is not lens
    key = panel._atrium_lens_key
    scene.resize(950, 720)
    panel.grab()
    assert panel._atrium_lens_key != key
    key = panel._atrium_lens_key
    setTheme(Theme.DARK, save=False)
    panel.grab()
    assert panel._atrium_lens_key != key


def test_native_fallback_ink_tracks_theme_and_retains_text(scene, qapp):
    text = QLabel("Regional ink", scene)
    text.resize(120, 30)
    text.move(30, 30)
    text.show()
    assert colors(text)["text"] == palette()["text"]
    text.move(750, 650)
    assert colors(text)["text"] == palette()["text"]
    setTheme(Theme.DARK, save=False)
    polish_controls(scene)
    qapp._atrium_ink_filter.refresh()
    assert palette(True)["text"] in text.styleSheet()
    setTheme(Theme.LIGHT, save=False)
    text.move(30, 30)
    qapp._atrium_ink_filter.refresh()
    assert palette()["text"] in text.styleSheet().split("/* atrium ink */")[-1]


def test_input_remains_editable_with_native_selection(scene, qapp):
    field = LineEdit(scene)
    field.setGeometry(50, 80, 350, 40)
    field.show()
    polish_controls(scene)
    qapp._atrium_ink_filter.refresh()
    field.setFocus()
    QTest.keyClicks(field, "subtitle.srt")
    assert field.text() == "subtitle.srt"
    field.selectAll()
    assert field.selectedText() == "subtitle.srt"
    field.grab()
    assert hasattr(field, "_atrium_lens_key")
    assert "background: transparent" in field.styleSheet()


def test_workflow_still_selects_and_dispatches(scene):
    tabs = WorkflowTabs(scene)
    tabs.setGeometry(20, 20, 500, 54)
    calls = []
    for key in ("import", "transcribe", "edit", "export"):
        tabs.addItem(key, key, lambda checked=False, k=key: calls.append(k))
    tabs.show()
    tabs.setCurrentItem("import")
    QTest.mouseClick(tabs.items["edit"], Qt.LeftButton)
    from PyQt5.QtCore import QAbstractAnimation

    for _ in range(50):
        QTest.qWait(20)
        if tabs._indicator_animation.state() == QAbstractAnimation.Stopped:
            break
    assert tabs._indicator_animation.state() == QAbstractAnimation.Stopped
    assert calls == ["edit"]
    assert tabs.items["edit"].isChecked()
    assert not tabs.items["import"].isChecked()
    assert tabs._indicator_rect.center() == QRectF(tabs.items["edit"].geometry()).center()


def test_popup_material_and_dialog_content_survive(scene, qapp):
    notice = InfoBar.info("Ready", "Export completed", duration=-1, parent=scene)
    notice.grab()
    assert hasattr(notice, "_atrium_lens_key")
    assert notice.contentLabel.text() == "Export completed"
    menu = RoundMenu(parent=scene)
    menu.addAction(Action("Open output"))
    menu.show()
    QTest.qWait(60)
    menu.grab()
    assert hasattr(menu, "_atrium_lens_key")
    assert menu.view.count() == 1
    dialog = MessageBoxBase(scene)
    title = QLabel("Keep this content", dialog.widget)
    dialog.viewLayout.addWidget(title)
    dialog.show()
    QTest.qWait(60)
    dialog.grab()
    assert title.isVisible()
    assert dialog.widget.property("panel")
    dialog.close()
    menu.close()
    notice.close()
    qapp.processEvents()


def test_delayed_ink_update_ignores_deleted_qt_widgets(scene, qapp):
    child = QLabel("Transient", scene)
    child.show()
    polish_controls(scene)
    child.deleteLater()
    QTest.qWait(80)
    qapp._atrium_ink_filter.refresh()


def test_log_text_uses_regional_ink_without_changing_content(scene, qapp):
    log = QTextEdit(scene)
    log.setPlainText("Export complete: subtitle.srt")
    log.setGeometry(750, 650, 120, 40)
    log.show()
    polish_controls(scene)
    setTheme(Theme.DARK, save=False)
    qapp._atrium_ink_filter.refresh()
    assert palette(True)["text"] in log.styleSheet().split("/* atrium ink */")[-1]
    setTheme(Theme.LIGHT, save=False)
    log.move(30, 30)
    qapp._atrium_ink_filter.refresh()
    assert palette()["text"] in log.styleSheet().split("/* atrium ink */")[-1]
    assert log.toPlainText() == "Export complete: subtitle.srt"


@pytest.mark.parametrize("size", [(1080, 760), (1240, 860), (900, 900)])
def test_light_backdrop_leaves_headroom_for_glass_in_upper_left(qapp, size):
    image = backdrop_image(*size)
    # Navigation, heading and top option strip must not sit on near-white.
    samples = [image.pixelColor(round(size[0] * x), round(size[1] * y))
               for x, y in [(0.04, 0.08), (0.1, 0.3), (0.38, 0.15), (0.55, 0.23)]]
    luminances = [relative_luminance(color) for color in samples]
    assert all(0.70 < value < 0.89 for value in luminances)
    assert max(luminances) - min(luminances) > 0.02


def test_unselected_glass_button_is_distinct_from_light_corner(scene):
    from qfluentwidgets import PushButton

    button = PushButton("", scene)
    button.setGeometry(26, 95, 160, 40)
    polish_controls(scene)
    button.show()
    QTest.qWait(60)
    face = button.grab().toImage()
    center = button.geometry().center()
    background = scene.material_image().pixelColor(center)
    glass = face.pixelColor(face.width() // 2, face.height() // 2)
    assert relative_luminance(glass) - relative_luminance(background) > 0.06


def test_dark_backdrop_uses_neutral_graphite_with_visible_ribbons(qapp):
    image = backdrop_image(360, 250, dark=True)
    colors = [image.pixelColor(x, y) for x, y in ((20, 20), (180, 125), (320, 220))]
    assert all(relative_luminance(color) < 0.18 for color in colors)
    assert all(max(color.red(), color.green(), color.blue()) -
               min(color.red(), color.green(), color.blue()) < 24 for color in colors)
    assert len({color.rgb() for color in colors}) > 1

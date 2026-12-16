"""Behavioral coverage for the application-owned Atrium material adaptation."""

import pytest
from PyQt5.QtCore import QPoint, QRectF, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QTextEdit, QWidget
from qfluentwidgets import Action, InfoBar, LineEdit, MessageBoxBase, RoundMenu, Theme, setTheme

from videocaptioner.ui.common.atrium_material import (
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
def scene(qapp):
    # Release widgets from previous tests before Fluent iterates its weak style registry.
    import gc

    from PyQt5.QtCore import QCoreApplication, QEvent

    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    setTheme(Theme.LIGHT, save=False)
    initialize_fonts()
    root = GlassBackdrop()
    root.resize(900, 700)
    root.show()
    yield root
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


def test_regional_ink_changes_with_position(scene, qapp):
    text = QLabel("Regional ink", scene)
    text.resize(120, 30)
    text.move(30, 30)
    text.show()
    assert colors(text)["text"] == palette()["text"]
    text.move(750, 650)
    assert colors(text)["text"] == palette(True)["text"]
    polish_controls(scene)
    qapp._atrium_ink_filter.refresh()
    assert palette(True)["text"] in text.styleSheet()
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
    qapp._atrium_ink_filter.refresh()
    assert palette(True)["text"] in log.styleSheet().split("/* atrium ink */")[-1]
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
    assert all(0.78 < value < 0.88 for value in luminances)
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


def test_dark_backdrop_is_unchanged(qapp):
    import hashlib

    # Dark wallpaper is byte-identical to the previous renderer.
    image = backdrop_image(360, 250, dark=True)
    assert hashlib.sha256(to_pillow(image).tobytes()).hexdigest() == '29ff66083cabc5f175673e0c0f1a78049ddb0f36b6ee0f4ef9f2aca299ab0476'


def test_setting_rows_defer_glass_to_their_rounded_group(scene, monkeypatch):
    from qfluentwidgets import FluentIcon as FIF
    from qfluentwidgets import SettingCard, SettingCardGroup

    group = SettingCardGroup("Group", scene)
    first = SettingCard(FIF.SETTING, "First row", parent=group)
    second = SettingCard(FIF.SETTING, "Second row", parent=group)
    group.addSettingCards([first, second])
    group.setGeometry(30, 40, 420, 220)
    polish_controls(scene)
    scene.show()
    QTest.qWait(30)

    calls = []
    original = GlassBackdrop.material_image
    monkeypatch.setattr(
        GlassBackdrop,
        "material_image",
        lambda backdrop: calls.append(backdrop) or original(backdrop),
    )
    first.grab()
    second.grab()
    assert calls == []


def test_setting_group_keeps_corners_outside_the_curve_transparent(qapp):
    from qfluentwidgets import FluentIcon as FIF
    from qfluentwidgets import SettingCard, SettingCardGroup

    setTheme(Theme.LIGHT, save=False)
    root = QWidget()
    root.setObjectName("roundedTestRoot")
    root.setStyleSheet("#roundedTestRoot { background: #ffffff; }")
    group = SettingCardGroup("Group", root)
    group.addSettingCard(SettingCard(FIF.SETTING, "First row", parent=group))
    group.setGeometry(20, 20, 360, 170)
    polish_controls(root)
    root.resize(420, 230)
    root.show()
    QTest.qWait(40)
    try:
        image = root.grab().toImage()
        # Inside the group's rectangular bounds but outside its rounded corner.
        outside = image.pixelColor(group.x() + 3, group.y() + 39)
        inside = image.pixelColor(group.x() + 40, group.y() + 72)
        assert outside == material_color("#ffffff")
        assert inside != outside
    finally:
        root.close()
        root.deleteLater()
        setTheme(Theme.LIGHT, save=False)


def test_table_corner_has_no_rectangular_header_background(qapp):
    from qfluentwidgets import TableWidget

    setTheme(Theme.LIGHT, save=False)
    root = QWidget()
    root.setObjectName("tableRoundedTestRoot")
    root.setStyleSheet("#tableRoundedTestRoot { background: #ffffff; }")
    table = TableWidget(root)
    table.setGeometry(20, 20, 380, 220)
    table.setHorizontalHeaderLabels(["开始时间", "功能", "文件"])
    table.verticalHeader().setVisible(True)
    polish_controls(root)
    root.resize(440, 280)
    root.show()
    QTest.qWait(40)
    try:
        image = root.grab().toImage()
        # Inside the table bounds but outside its rounded corner, the parent
        # background must remain untouched (no header/corner-button square).
        outside = image.pixelColor(table.x() + 3, table.y() + 3)
        inside = image.pixelColor(table.x() + 40, table.y() + 40)
        assert outside == material_color("#ffffff")
        assert inside != outside
        assert not table.isCornerButtonEnabled()
        assert table.horizontalHeader().testAttribute(Qt.WA_NoSystemBackground)
    finally:
        root.close()
        root.deleteLater()
        setTheme(Theme.LIGHT, save=False)


def test_vector_logo_renders_crisply_at_device_resolution(qapp):
    from videocaptioner.config import ASSETS_PATH
    from videocaptioner.ui.view.main_window import _render_logo_pixmap

    assert (ASSETS_PATH / "logo.svg").is_file()
    pixmap = _render_logo_pixmap(42, 2.0)
    assert pixmap.width() == 84
    assert pixmap.height() == 84
    assert pixmap.devicePixelRatio() == 2.0
    image = pixmap.toImage()
    assert image.pixelColor(0, 0).alpha() == 0
    assert image.pixelColor(42, 42).alpha() == 255

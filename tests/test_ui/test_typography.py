import logging
import os

import pytest
from PyQt5.QtGui import QFont, QFontDatabase, QFontInfo
from PyQt5.QtWidgets import QApplication

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_harmonyos_gui_font_assets_are_bundled():
    from videocaptioner.ui.common.typography import (
        GUI_FONT_DIR,
        GUI_FONT_FAMILY,
        GUI_FONT_FILES,
    )

    assert GUI_FONT_FAMILY == "HarmonyOS Sans SC"
    for filename in GUI_FONT_FILES:
        assert (GUI_FONT_DIR / filename).stat().st_size > 1_000_000

    license_text = (GUI_FONT_DIR / "LICENSE.txt").read_text(encoding="utf-8")
    assert "HarmonyOS Sans Fonts License Agreement" in license_text
    assert "Huawei Device Co., Ltd." in license_text


def test_initialize_fonts_registers_harmonyos_family(qapp):
    from videocaptioner.ui.common.studio_theme import initialize_fonts
    from videocaptioner.ui.common.typography import GUI_FONT_FAMILY

    initialize_fonts()

    assert GUI_FONT_FAMILY in QFontDatabase().families()
    assert QFontInfo(qapp.font()).family() == GUI_FONT_FAMILY
    assert set(QFontDatabase().styles(GUI_FONT_FAMILY)) >= {"Regular", "Medium", "Bold"}


def test_gui_font_maps_weights_to_bundled_static_faces(qapp):
    from videocaptioner.ui.common.studio_theme import initialize_fonts, studio_font
    from videocaptioner.ui.common.typography import GUI_FONT_FAMILY

    initialize_fonts()
    expected = (
        (QFont.Normal, QFont.Normal, "Regular"),
        (QFont.Medium, QFont.Medium, "Medium"),
        (QFont.DemiBold, QFont.Bold, "Bold"),
        (QFont.Bold, QFont.Bold, "Bold"),
    )

    for requested, mapped, style_name in expected:
        font = studio_font(14, requested)
        info = QFontInfo(font)
        assert font.families()[0] == GUI_FONT_FAMILY
        assert font.weight() == mapped
        assert info.family() == GUI_FONT_FAMILY
        assert info.styleName() == style_name


def test_theme_css_prioritizes_harmonyos(qapp):
    from videocaptioner.ui.common.studio_theme import initialize_fonts, shell_styles
    from videocaptioner.ui.common.typography import GUI_FONT_FAMILY, gui_font_css

    initialize_fonts()

    assert gui_font_css().startswith(f"'{GUI_FONT_FAMILY}'")
    assert f"font-family: '{GUI_FONT_FAMILY}'" in shell_styles()


def test_missing_gui_font_directory_uses_fallbacks_without_raising(qapp, tmp_path, caplog):
    from videocaptioner.ui.common.typography import _load_font_directory

    missing_dir = tmp_path / "missing-fonts"
    with caplog.at_level(logging.WARNING):
        assert _load_font_directory(missing_dir) is False

    assert "Missing bundled GUI font" in caplog.text
    assert qapp is QApplication.instance()


def test_fallback_excludes_incomplete_harmony_family(qapp, monkeypatch):
    from videocaptioner.ui.common import typography

    monkeypatch.setattr(typography, "ensure_gui_fonts_loaded", lambda: False)
    monkeypatch.setattr(typography, "_cached_app", None)
    monkeypatch.setattr(typography, "_cached_families", ())
    families = typography.gui_font_families()
    assert typography.GUI_FONT_FAMILY not in families
    assert set(families) <= set(QFontDatabase().families())
    font = typography.gui_font(14, QFont.DemiBold)
    assert font.weight() in typography.available_font_weights(families[0])
    assert font.hintingPreference() == QFont.PreferFullHinting
    assert font.styleStrategy() == QFont.PreferDefault


def test_font_registration_is_idempotent(qapp):
    from videocaptioner.ui.common.typography import ensure_gui_fonts_loaded

    assert ensure_gui_fonts_loaded()
    before = QFontDatabase().families()
    assert ensure_gui_fonts_loaded()
    assert QFontDatabase().families() == before

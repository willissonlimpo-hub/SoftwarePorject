"""Bundled GUI typography helpers."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path

from PyQt5.QtGui import QFont, QFontDatabase
from PyQt5.QtWidgets import QApplication

from videocaptioner.config import RESOURCE_PATH

logger = logging.getLogger(__name__)

GUI_FONT_FAMILY = "HarmonyOS Sans SC"
GUI_FONT_DIR = RESOURCE_PATH / "gui_fonts" / "HarmonyOS_Sans_SC"
GUI_FONT_FILES = (
    "HarmonyOS_Sans_SC_Regular.ttf",
    "HarmonyOS_Sans_SC_Medium.ttf",
    "HarmonyOS_Sans_SC_Bold.ttf",
)
FALLBACK_FONT_FAMILIES = (
    "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans SC", "MiSans",
    "Segoe UI Variable", "Segoe UI",
)

_GLOBAL_PROPERTY_LOADED = "harmonyOSGuiFontsLoaded"
_GLOBAL_PROPERTY_AVAILABLE = "harmonyOSGuiFontsAvailable"
_cached_app = None
_cached_families: tuple[str, ...] = ()


def _load_font_directory(font_dir: Path = GUI_FONT_DIR) -> bool:
    """Register the bundled static weights and report whether the family loaded."""
    if QApplication.instance() is None:
        logger.warning("Cannot load GUI fonts before QApplication is created")
        return False

    all_registered = True
    for filename in GUI_FONT_FILES:
        font_path = font_dir / filename
        if not font_path.is_file():
            logger.warning("Missing bundled GUI font: %s", font_path)
            all_registered = False
            continue

        font_id = QFontDatabase.addApplicationFont(str(font_path))
        if font_id < 0:
            logger.warning("Failed to register bundled GUI font: %s", font_path)
            all_registered = False
            continue

        families = QFontDatabase.applicationFontFamilies(font_id)
        # Windows Qt can expose the Medium face as "HarmonyOS Sans SC Medium"
        # while still adding it to the main family's style set.
        matches_family = any(
            name == GUI_FONT_FAMILY or name.startswith(f"{GUI_FONT_FAMILY} ")
            for name in families
        )
        if not matches_family:
            logger.warning("Unexpected family name in bundled GUI font: %s", font_path)
            all_registered = False

    if not all_registered:
        return False
    database = QFontDatabase()
    return (
        GUI_FONT_FAMILY in database.families()
        and {"Regular", "Medium", "Bold"} <= set(database.styles(GUI_FONT_FAMILY))
    )


def ensure_gui_fonts_loaded() -> bool:
    """Load HarmonyOS Sans SC once for the active QApplication."""
    app = QApplication.instance()
    if app is None:
        return False

    if app.property(_GLOBAL_PROPERTY_LOADED):
        return bool(app.property(_GLOBAL_PROPERTY_AVAILABLE))

    available = _load_font_directory()
    fallback_paths = [RESOURCE_PATH / "fonts" / "NotoSansSC-Regular.ttf"]
    if os.name == "nt":
        system_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        fallback_paths.extend(system_fonts / name for name in (
            "MiSans-Regular.otf", "MiSans-Regular.ttf", "MiSans-Medium.otf",
            "NotoSansSC-VF.ttf", "msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "segoeuib.ttf",
        ))
    for path in fallback_paths:
        if path.is_file():
            QFontDatabase.addApplicationFont(str(path))
    available_font_weights.cache_clear()
    app.setProperty(_GLOBAL_PROPERTY_LOADED, True)
    app.setProperty(_GLOBAL_PROPERTY_AVAILABLE, available)
    if not available:
        logger.warning("HarmonyOS Sans SC is unavailable; using GUI font fallbacks")
    return available


def gui_font_families() -> list[str]:
    """Return the preferred GUI family followed by installed fallback families."""
    global _cached_app, _cached_families

    app = QApplication.instance()
    if app is None:
        return [GUI_FONT_FAMILY, *FALLBACK_FONT_FAMILIES]

    harmony_available = ensure_gui_fonts_loaded()
    if _cached_app is app and _cached_families:
        return list(_cached_families)

    installed = set(QFontDatabase().families())
    families = tuple(
        name
        for name in (GUI_FONT_FAMILY, *FALLBACK_FONT_FAMILIES)
        if name in installed and (name != GUI_FONT_FAMILY or harmony_available)
    )
    if not families:
        families = (QFontDatabase.systemFont(QFontDatabase.GeneralFont).family(),)

    _cached_app = app
    _cached_families = families
    return list(families)


def gui_font_css() -> str:
    """Return a QSS font-family value for GUI styles."""
    return ", ".join(f"'{name}'" for name in gui_font_families())


def _resolve_font_weight(weight: int) -> int:
    """Map requested weights onto HarmonyOS Sans SC's 400/500/700 faces."""
    value = int(weight)
    if value <= int(QFont.Normal):
        return QFont.Normal
    if value <= int(QFont.Medium):
        return QFont.Medium
    return QFont.Bold


@lru_cache(maxsize=16)
def available_font_weights(family: str) -> tuple[int, ...]:
    """Use actual installed faces instead of synthesizing heavier outlines."""
    database = QFontDatabase()
    return tuple(sorted({database.weight(family, style) for style in database.styles(family)})) or (QFont.Normal,)


def gui_font(size: int = 14, weight: int = QFont.Normal) -> QFont:
    """Create a GUI font using HarmonyOS Sans SC and its installed fallbacks."""
    font = QFont()
    families = gui_font_families()
    font.setFamilies(families)
    font.setPixelSize(size)
    if families[0] == GUI_FONT_FAMILY:
        weight = _resolve_font_weight(weight)
    weights = available_font_weights(families[0])
    font.setWeight(min(weights, key=lambda value: (abs(value - weight), value)))
    font.setHintingPreference(QFont.PreferFullHinting)
    font.setStyleStrategy(QFont.PreferDefault)
    return font

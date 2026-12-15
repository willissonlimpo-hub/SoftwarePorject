"""Font discovery and loading utilities"""

import hashlib
import os
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Union

from fontTools.ttLib import TTCollection, TTFont
from PIL import ImageFont

from videocaptioner.config import FONTS_PATH
from videocaptioner.core.utils.logger import setup_logger

FontType = Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]

logger = setup_logger("subtitle.font")


def _get_font_family_name(font_path: Path, font_index: int = 0) -> Optional[str]:
    """Extract font family name from font file (cross-platform)"""
    try:
        with TTFont(str(font_path), fontNumber=font_index) as font:
            name_table = font.get("name")
        if not name_table:
            return None

        # nameID 16: Typographic Family (preferred)
        # nameID 1: Font Family (fallback)
        for name_id in [16, 1]:
            for record in name_table.names:
                if record.nameID == name_id and record.platformID == 3:
                    try:
                        family_name = record.toUnicode()
                        return family_name.split(",")[0].strip()
                    except Exception:
                        continue

        for name_id in [16, 1]:
            for record in name_table.names:
                if record.nameID == name_id:
                    try:
                        family_name = record.toUnicode()
                        return family_name.split(",")[0].strip()
                    except Exception:
                        continue

        return None
    except Exception as e:
        logger.debug(f"Failed to parse font {font_path.name} (index={font_index}): {e}")
        return None


FONT_EXTENSIONS = {".ttf", ".otf", ".ttc", ".otc"}


def font_faces(path):
    """Read each family in a font collection, rejecting unreadable files."""
    path = Path(path)
    if path.suffix.lower() not in FONT_EXTENSIONS:
        raise ValueError("请选择 TTF、OTF、TTC 或 OTC 字体文件")
    count = 1
    if path.suffix.lower() in {".ttc", ".otc"}:
        with TTCollection(str(path)) as collection:
            count = len(collection.fonts)
    faces = []
    for index in range(count):
        name = _get_font_family_name(path, index)
        if not name:
            raise ValueError("无法读取字体名称：" + path.name)
        ImageFont.truetype(str(path), 12, index=index)
        faces.append({"name": name, "path": str(path), "index": index})
    return faces


def import_font_file(source):
    """Keep an app-owned copy so fonts survive moving the original file."""
    source = Path(source)
    faces = font_faces(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    FONTS_PATH.mkdir(parents=True, exist_ok=True)
    destination = FONTS_PATH / ("imported-" + digest + source.suffix.lower())
    if not destination.exists():
        shutil.copy2(source, destination)
    clear_font_cache()
    return [{**face, "path": str(destination)} for face in faces]


@lru_cache(maxsize=1)
def get_builtin_fonts() -> tuple[Dict, ...]:
    """Discover bundled and imported fonts, including font collections."""
    fonts = []
    if FONTS_PATH.exists():
        for file in sorted(FONTS_PATH.iterdir()):
            if file.is_file() and file.suffix.lower() in FONT_EXTENSIONS:
                try:
                    fonts.extend(font_faces(file))
                except Exception as error:
                    logger.warning(f"Cannot load font {file.name}: {error}")
    return tuple(fonts)


@lru_cache(maxsize=128)
def system_font_file(font_name):
    """Resolve Windows display family names to the file Pillow can load."""
    if os.name != "nt":
        return None
    import winreg

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                for index in range(winreg.QueryInfoKey(key)[1]):
                    label, value, _ = winreg.EnumValue(key, index)
                    names = label.removesuffix(" (TrueType)").removesuffix(" (OpenType)").split(" & ")
                    if font_name.casefold() not in {name.casefold() for name in names}:
                        continue
                    file = Path(value)
                    if not file.is_absolute():
                        file = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / file
                    try:
                        faces = font_faces(file)
                        return next((f for f in faces if f["name"] == font_name), faces[0])
                    except Exception:
                        continue
        except OSError:
            continue
    return None


@lru_cache(maxsize=64)
def get_font(size: int, font_name: str = "") -> FontType:
    """Get font object (built-in fonts first, then system fonts)"""
    if font_name:
        builtin_fonts = get_builtin_fonts()
        for builtin in builtin_fonts:
            if builtin["name"] == font_name:
                try:
                    font = ImageFont.truetype(builtin["path"], size, index=builtin.get("index", 0))
                    logger.debug(f"Loaded built-in font: '{font_name}'")
                    return font
                except Exception as e:
                    logger.warning(f"Failed to load built-in font: {e}")
                    break

        system = system_font_file(font_name)
        if system:
            return ImageFont.truetype(system["path"], size, index=system["index"])

        try:
            font = ImageFont.truetype(font_name, size)
            logger.debug(f"Loaded system font: '{font_name}'")
            return font
        except (OSError, IOError):
            logger.warning(f"Cannot load font '{font_name}', using fallback")

    fallback_fonts = [f["path"] for f in get_builtin_fonts()]
    fallback_fonts.extend(
        [
            "PingFang SC",
            "Hiragino Sans GB",
            "Microsoft YaHei",
            "SimHei",
            "msyh.ttc",
            "simhei.ttf",
            "Arial Unicode MS",
            "Arial",
            "Helvetica",
        ]
    )

    for fallback in fallback_fonts:
        try:
            font = ImageFont.truetype(fallback, size)
            logger.debug(f"Using fallback font: '{fallback}'")
            return font
        except Exception:
            continue

    logger.warning("All fallback fonts failed, using default")
    return ImageFont.load_default()


@lru_cache(maxsize=128)
def get_ass_to_pil_ratio(font_name: str) -> float:
    """
    Get ASS to PIL font size conversion ratio

    ASS uses Windows line height (usWinAscent + usWinDescent),
    PIL uses em square (unitsPerEm).

    For Noto Sans SC: ratio = 1.448
    This means: PIL_size = ASS_size / 1.448

    Returns:
        Conversion ratio (typically 1.4-1.5 for CJK fonts)
    """
    # Resolve imported files by their actual family name.
    matched = next((f for f in get_builtin_fonts() if f["name"] == font_name), None)
    font_path = Path(matched["path"]) if matched else None
    for ext in ([] if font_path else [".ttf", ".otf", ".ttc"]):
        candidates = list(FONTS_PATH.glob(f"**/{font_name}*{ext}"))
        if candidates:
            font_path = candidates[0]
            break

    if not font_path:
        candidates = list(FONTS_PATH.glob(f"**/*{font_name}*"))
        if candidates:
            font_path = candidates[0]

    # Default ratio for most CJK fonts
    if not font_path:
        logger.debug(f"Font file not found: {font_name}, using default ratio 1.448")
        return 1.448

    try:
        with TTFont(str(font_path), fontNumber=matched.get("index", 0) if matched else 0) as font:
            units_per_em = font["head"].unitsPerEm
            win_ascent = font["OS/2"].usWinAscent
            win_descent = font["OS/2"].usWinDescent
        ratio = (win_ascent + win_descent) / units_per_em
        logger.debug(f"Font metrics for {font_name}: ratio={ratio:.3f}")
        return ratio
    except Exception as e:
        logger.warning(f"Failed to read font metrics for {font_name}: {e}")
        return 1.448


def clear_font_cache():
    """Clear font cache"""
    get_builtin_fonts.cache_clear()
    get_font.cache_clear()
    system_font_file.cache_clear()
    get_ass_to_pil_ratio.cache_clear()
    logger.debug("Font cache cleared")

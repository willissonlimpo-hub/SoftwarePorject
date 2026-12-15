"""Atrium-inspired native material; see THIRD_PARTY_NOTICES.md for token provenance.

The renderer refracts the application's own backdrop. It never captures the
user's desktop or blurs text, editors, video frames or other foreground content.
"""

import math
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter
from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QRadialGradient

ACCENT = "#0A84FF"
ACCENT_HOVER = "#2490FF"
ACCENT_PRESSED = "#0072E0"
PANEL_RADIUS = 24
MENU_RADIUS = 20


def palette(dark=False):
    """A single blue accent, neutral ink and transparent state plates."""
    return dict(
        bg="#1C1C1E" if dark else "#F5F5F7",
        surface="#1D1E23" if dark else "#F7F7FA",
        field="rgba(255,255,255,18)" if dark else "rgba(255,255,255,88)",
        glass="rgba(255,255,255,20)" if dark else "rgba(255,255,255,38)",
        text="#F5F5F7" if dark else "#111317",
        muted="#c8cbd3" if dark else "#484b55",
        border="rgba(255,255,255,62)" if dark else "rgba(17,19,23,30)",
        controlBorder="rgba(255,255,255,65)" if dark else "rgba(17,19,23,40)",
        borderHover="rgba(255,255,255,120)" if dark else "rgba(17,19,23,62)",
        subtle="rgba(255,255,255,20)" if dark else "rgba(17,19,23,12)",
        hover="rgba(255,255,255,51)" if dark else "rgba(17,19,23,25)",
        pressed="rgba(255,255,255,71)" if dark else "rgba(17,19,23,41)",
        tint="rgba(10,132,255,40)",
        selected="rgba(10,132,255,82)",
        accent=ACCENT,
        accentHover=ACCENT_HOVER,
        accentText="#75bdff" if dark else "#005ebd",
        focus=ACCENT,
        success="#30D158" if dark else "#197b37",
        warning="#FF9F0A" if dark else "#925400",
        danger="#FF453A" if dark else "#E0352B",
    )


def material_color(value):
    """QColor does not parse Qt stylesheet rgba() strings; preserve alpha."""
    if isinstance(value, str) and value.startswith("rgba("):
        return QColor(*(int(component.strip()) for component in value[5:-1].split(",")))
    return QColor(value)


def ink_is_dark(luminance, previous=True):
    """Atrium's 0.50/0.42 hysteresis prevents flicker over mixed backgrounds."""
    if luminance > 0.50:
        return True
    if luminance < 0.42:
        return False
    return previous


def relative_luminance(color):
    """sRGB luminance used by Atrium for the automatic ink decision."""
    return 0.2126 * color.redF() + 0.7152 * color.greenF() + 0.0722 * color.blueF()


def continuous_rect(rect, radius):
    """Smooth superellipse corners, shared by cards and pill-shaped controls."""
    r = min(radius, rect.width() / 2, rect.height() / 2)
    if r >= min(rect.width(), rect.height()) / 2 - 0.01:
        path = QPainterPath()
        path.addRoundedRect(rect, r, r)
        return path
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    k = 0.78  # continuous-looking corners rather than Qt's circular corner join
    path = QPainterPath(QPointF(x + r, y))
    path.lineTo(x + w - r, y)
    path.cubicTo(x + w - r + r * k, y, x + w, y + r - r * k, x + w, y + r)
    path.lineTo(x + w, y + h - r)
    path.cubicTo(x + w, y + h - r + r * k, x + w - r + r * k, y + h, x + w - r, y + h)
    path.lineTo(x + r, y + h)
    path.cubicTo(x + r - r * k, y + h, x, y + h - r + r * k, x, y + h - r)
    path.lineTo(x, y + r)
    path.cubicTo(x, y + r - r * k, x + r - r * k, y, x + r, y)
    path.closeSubpath()
    return path


def backdrop_image(width, height, dark=False):
    """Original vector ribbons echo the cream/coral/lilac/blue reference scene."""
    image = QImage(width, height, QImage.Format_RGBA8888)
    image.fill(QColor("#172130" if dark else "#c5d0df"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(width / 1440, height / 1000)
    if not dark:
        # Reserve luminance headroom for white glass faces and edge highlights.
        # The old near-white corner and bloom erased navigation/option surfaces.
        base = QLinearGradient(0, 0, 1000, 780)
        base.setColorAt(0, QColor("#bdccde"))
        base.setColorAt(0.55, QColor("#cfd8e3"))
        base.setColorAt(1, QColor("#e9e2dd"))
        painter.fillRect(QRectF(0, 0, 1440, 1000), base)
    painter.setPen(Qt.NoPen)
    # Sweeping diagonal ribbons make refraction legible without a busy photo.
    layers = (
        ("#695875" if dark else "#ffe1c7", 190),
        ("#844f58" if dark else "#ffb18e", 300),
        ("#834959" if dark else "#fa7e76", 440),
        ("#655aa4" if dark else "#bc97f3", 595),
        ("#3f58b8" if dark else "#798cf3", 735),
        ("#263d8a" if dark else "#4c67de", 880),
    )
    for color, offset in layers:
        path = QPainterPath(QPointF(-120, offset + 390))
        path.cubicTo(220, offset + 520, 480, offset + 70, 820, offset + 55)
        path.cubicTo(1080, offset + 40, 1230, offset - 190, 1560, offset - 460)
        path.lineTo(1560, 1200)
        path.lineTo(-120, 1200)
        path.closeSubpath()
        gradient = QLinearGradient(300, offset, 1100, offset + 360)
        gradient.setColorAt(0, QColor(color).lighter(110))
        gradient.setColorAt(1, QColor(color))
        painter.fillPath(path, gradient)
    light = QRadialGradient(160, 40, 1200)
    light.setColorAt(0, QColor(255, 255, 255, 20 if dark else 18))
    light.setColorAt(1, QColor(255, 255, 255, 0))
    painter.fillRect(QRectF(0, 0, 1440, 1000), light)
    painter.end()
    return image


def to_pillow(image):
    image = image.convertToFormat(QImage.Format_RGBA8888)
    bits = image.constBits()
    bits.setsize(image.byteCount())
    return Image.frombytes("RGBA", (image.width(), image.height()), bytes(bits))


def to_qimage(image):
    return QImage(
        image.tobytes(), image.width, image.height, image.width * 4, QImage.Format_RGBA8888
    ).copy()


@lru_cache(maxsize=64)
def lens_mesh(width, height, radius):
    """Cached rounded-lens sampling coordinates; displacement is edge-local."""
    band = min(24, width / 4, height / 3)
    step = max(6, min(20, int(band / 2)))

    def sample(x, y):
        # Outward normal of a rounded rectangle (flat sides and curved corners).
        cx = min(max(x, radius), width - radius)
        cy = min(max(y, radius), height - radius)
        dx, dy = x - cx, y - cy
        length = math.hypot(dx, dy)
        if length:
            distance = radius - length
            nx, ny = dx / length, dy / length
        else:
            edges = [(x, -1, 0), (width - x, 1, 0), (y, 0, -1), (height - y, 0, 1)]
            distance, nx, ny = min(edges)
        strength = max(0, 1 - max(0, distance) / max(1, band)) ** 2
        bend = min(10, band * 0.45) * strength
        return x + nx * bend, y + ny * bend

    mesh = []
    for y in range(0, height, step):
        for x in range(0, width, step):
            right, bottom = min(width, x + step), min(height, y + step)
            mesh.append(
                (
                    (x, y, right, bottom),
                    (*sample(x, y), *sample(x, bottom), *sample(right, bottom), *sample(right, y)),
                )
            )
    return mesh


def refract(source, box, radius):
    """Refract RGB separately, then confine subtle dispersion to the rim."""
    left, top, width, height = box
    patch = source.crop((left, top, left + width, top + height))
    if width < 4 or height < 4:
        return to_qimage(patch)
    lens = patch.transform(
        (width, height),
        Image.Transform.MESH,
        lens_mesh(width, height, round(radius)),
        Image.Resampling.BILINEAR,
    )
    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((1, 1, width - 2, height - 2), radius=radius, outline=70, width=2)
    r, g, b, a = lens.split()
    dispersed = Image.merge("RGBA", (ImageChops.offset(r, 1, 0), g, ImageChops.offset(b, -1, 0), a))
    return to_qimage(Image.composite(dispersed, lens, mask))


def frosted_source(image):
    return to_pillow(image).filter(ImageFilter.GaussianBlur(5))

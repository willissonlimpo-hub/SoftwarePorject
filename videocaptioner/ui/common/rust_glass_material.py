"""rust-glass material tokens and matching native fallback.

The renderer refracts the application's own backdrop. It never captures the
user's desktop or blurs text, editors, video frames or other foreground content.
"""

import math
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter
from PyQt5.QtCore import QPointF, QRectF
from PyQt5.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen

ACCENT = "#007AFF"
ACCENT_HOVER = "#238DFF"
ACCENT_PRESSED = "#0065D6"
PANEL_RADIUS = 28
MENU_RADIUS = 24


def palette(dark=False):
    """A single blue accent, neutral ink and transparent state plates."""
    return dict(
        bg="#17191D" if dark else "#E3E6EB",
        surface="#282A2F" if dark else "#F2F4F7",
        field="rgba(255,255,255,22)" if dark else "rgba(255,255,255,100)",
        glass="rgba(255,255,255,16)" if dark else "rgba(255,255,255,58)",
        text="#F5F5F7" if dark else "#111317",
        muted="#c8cbd3" if dark else "#484b55",
        border="rgba(255,255,255,62)" if dark else "rgba(17,19,23,30)",
        controlBorder="rgba(255,255,255,65)" if dark else "rgba(17,19,23,40)",
        borderHover="rgba(255,255,255,120)" if dark else "rgba(17,19,23,62)",
        subtle="rgba(255,255,255,20)" if dark else "rgba(17,19,23,12)",
        hover="rgba(255,255,255,51)" if dark else "rgba(17,19,23,25)",
        pressed="rgba(255,255,255,71)" if dark else "rgba(17,19,23,41)",
        tint="rgba(0,122,255,30)",
        selected="rgba(0,122,255,82)",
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
    """Hysteresis prevents text flicker while glass surfaces settle."""
    if luminance > 0.50:
        return True
    if luminance < 0.42:
        return False
    return previous


def relative_luminance(color):
    """sRGB luminance for the adaptive foreground decision."""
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


@lru_cache(maxsize=6)
def backdrop_image(width, height, dark=False):
    """Quiet silver/graphite ribbons, matching the reference's neutral scenes.

    Vector artwork is drawn at the actual backing resolution by Qt. The GPU
    sees this artwork only, so it never refracts subtitles or application text.
    """
    image = QImage(width, height, QImage.Format_RGBA8888)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(width / 1440, height / 1000)
    base = QLinearGradient(0, 0, 1260, 1000)
    base.setColorAt(0, QColor("#3A3938" if dark else "#C5C9CE"))
    base.setColorAt(0.5, QColor("#24272C" if dark else "#D5D8DE"))
    base.setColorAt(1, QColor("#13171E" if dark else "#B5BFCA"))
    painter.fillRect(QRectF(0, 0, 1440, 1000), base)
    # Wide, restrained waves give the glass something to bend without
    # coloured bands competing with option states or the subtitle preview.
    for index, offset in enumerate((-420, -80, 280, 670)):
        path = QPainterPath(QPointF(-180, offset + 400))
        path.cubicTo(260, offset + 700, 620, offset - 80, 1040, offset + 140)
        path.cubicTo(1220, offset + 230, 1420, offset + 410, 1610, offset + 170)
        path.lineTo(1610, offset + 330)
        path.cubicTo(1380, offset + 570, 1210, offset + 390, 1010, offset + 300)
        path.cubicTo(600, offset + 80, 260, offset + 860, -180, offset + 560)
        path.closeSubpath()
        body = QLinearGradient(0, offset + 200, 900, offset + 650)
        body.setColorAt(0, QColor("#090C10" if dark else "#A5ADB7"))
        body.setColorAt(0.45, QColor("#34393F" if dark else "#E0E4E9"))
        body.setColorAt(0.7, QColor("#10151B" if dark else "#B6C0CD"))
        body.setColorAt(1, QColor("#060A10" if dark else "#9DA9B7"))
        painter.fillPath(path, body)
        rim = QLinearGradient(0, offset, 1300, offset + 600)
        rim.setColorAt(0, QColor(244, 248, 255, 26 if dark else 135))
        rim.setColorAt(0.5, QColor(244, 248, 255, 95 if dark else 185))
        rim.setColorAt(1, QColor(244, 248, 255, 10 if dark else 70))
        painter.setPen(QPen(rim, 1.4))
        painter.drawPath(path)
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

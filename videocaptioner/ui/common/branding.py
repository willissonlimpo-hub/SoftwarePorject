"""Shared high-DPI application mark for the login dialog and desktop shell."""

from functools import lru_cache

from PyQt5.QtCore import QRectF, Qt
from PyQt5.QtGui import QIcon, QPainter, QPixmap
from PyQt5.QtSvg import QSvgRenderer

from videocaptioner.config import ASSETS_PATH


def render_logo_pixmap(size, pixel_ratio=1.0):
    """Render the vector mark at physical resolution so small UI icons stay sharp."""
    side = max(1, round(size * max(1.0, pixel_ratio)))
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    renderer = QSvgRenderer(str(ASSETS_PATH / "logo.svg"))
    if renderer.isValid():
        renderer.render(painter, QRectF(0, 0, side, side))
    else:
        fallback = QPixmap(str(ASSETS_PATH / "logo.png"))
        painter.drawPixmap(QRectF(0, 0, side, side), fallback, QRectF(fallback.rect()))
    painter.end()
    pixmap.setDevicePixelRatio(max(1.0, pixel_ratio))
    return pixmap


@lru_cache(maxsize=1)
def application_icon():
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(render_logo_pixmap(size))
    return icon

"""Shared native glass surfaces, controls, and typography for Zhimu."""

import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageFilter
from PyQt5.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
)
from PyQt5.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt5.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QTextEdit,
    QToolButton,
    QWidget,
)
from qfluentwidgets import (
    CardWidget,
    ColorDialog,
    ComboBox,
    FluentIcon,
    LineEdit,
    MessageBoxBase,
    PrimaryPushButton,
    PushButton,
    RoundMenu,
    SettingCardGroup,
    TableView,
    TableWidget,
    Theme,
    TransparentDropDownPushButton,
    isDarkTheme,
    setCustomStyleSheet,
)
from qfluentwidgets.common.icon import FluentIconBase, Icon, drawIcon
from qfluentwidgets.common.style_sheet import CustomStyleSheet, addStyleSheet

from videocaptioner.config import RESOURCE_PATH

# Radix Colors sRGB scales. Steps 1–2 backgrounds, 3–5 states,
# 6–8 borders, 9–10 solid actions, 11–12 text.
SLATE = (
    "#fcfcfd",
    "#f9f9fb",
    "#f0f0f3",
    "#e8e8ec",
    "#e0e1e6",
    "#d9d9e0",
    "#cdced6",
    "#b9bbc6",
    "#8b8d98",
    "#80838d",
    "#60646c",
    "#1c2024",
)
SLATE_DARK = (
    "#111113",
    "#18191b",
    "#212225",
    "#272a2d",
    "#2e3135",
    "#363a3f",
    "#43484e",
    "#5a6169",
    "#696e77",
    "#777b84",
    "#b0b4ba",
    "#edeef0",
)
INDIGO = (
    "#fdfdfe",
    "#f7f9ff",
    "#edf2fe",
    "#e1e9ff",
    "#d2deff",
    "#c1d0ff",
    "#abbdf9",
    "#8da4ef",
    "#3e63dd",
    "#3358d4",
    "#3a5bc7",
    "#1f2d5c",
)
INDIGO_DARK = (
    "#11131f",
    "#141726",
    "#182449",
    "#1d2e62",
    "#253974",
    "#304384",
    "#3a4f97",
    "#435db1",
    "#3e63dd",
    "#5472e4",
    "#9eb1ff",
    "#d6e1ff",
)


def _palette(neutral, accent, dark=False):
    return dict(
        bg=neutral[1],
        surface=neutral[0] if not dark else neutral[1],
        field="rgba(255, 255, 255, 148)" if not dark else "rgba(33, 34, 37, 168)",
        glass="rgba(255, 255, 255, 84)" if not dark else "rgba(24, 25, 27, 140)",
        text=neutral[11],
        muted=neutral[10],
        border=neutral[5],
        controlBorder=neutral[6],
        borderHover=neutral[7],
        subtle=neutral[2],
        hover=neutral[3],
        pressed=neutral[4],
        tint=accent[2],
        selected=accent[4],
        accent=accent[8],
        accentHover=accent[9],
        accentText=accent[10],
        focus=accent[7],
        success="#218358" if not dark else "#3dd68c",
        warning="#ab6400" if not dark else "#ffca16",
        danger="#ce2c31" if not dark else "#ff9592",
    )


LIGHT = _palette(SLATE, INDIGO)
DARK = _palette(SLATE_DARK, INDIGO_DARK, True)
FONT_FAMILIES = ["Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans SC"]
FONT_CSS = "'Noto Sans SC'"
GUI_RADIUS = 12
WORKFLOW_TAB_ICON_SIZE = 28
WORKFLOW_TAB_TEXT_SIZE = 18
WORKFLOW_TAB_CONTENT_GAP = 6


def initialize_fonts():
    """Use Windows UI typography for Latin and Simplified Chinese text."""
    global FONT_FAMILIES, FONT_CSS
    app = QApplication.instance()
    if not app.property("studioFontsLoaded"):
        font_dir = RESOURCE_PATH / "fonts"
        QFontDatabase.addApplicationFont(str(font_dir / "NotoSansSC-Regular.ttf"))
        if os.name == "nt":
            system_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
            for filename in ("segoeui.ttf", "segoeuib.ttf", "msyh.ttc", "msyhbd.ttc"):
                QFontDatabase.addApplicationFont(str(system_fonts / filename))
        app.setProperty("studioFontsLoaded", True)
        app._studio_popup_filter = StudioPopupFilter(app)
        app.installEventFilter(app._studio_popup_filter)
    installed = set(QFontDatabase().families())
    FONT_FAMILIES = [
        name for name in ("Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans SC")
        if name in installed
    ]
    FONT_CSS = ", ".join(f"'{name}'" for name in FONT_FAMILIES)
    app.setFont(studio_font())


def studio_font(size=14, weight=QFont.Normal):
    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPixelSize(size)
    font.setWeight(weight)
    font.setHintingPreference(QFont.PreferDefaultHinting)
    font.setStyleStrategy(QFont.PreferAntialias)
    return font


def colors():
    return dict(DARK if isDarkTheme() else LIGHT)


def label(text, role="body", parent=None):
    widget = QLabel(text, parent)
    widget.setProperty("role", role)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.PlainText)
    return widget


def _backdrop(widget):
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, GlassBackdrop):
            return parent
        parent = parent.parentWidget()
    window = widget.window()
    if hasattr(window, "centralWidget"):
        root = window.centralWidget()
        if isinstance(root, GlassBackdrop):
            return root
    return None


def glass_tint():
    return QColor(24, 25, 27, 140) if isDarkTheme() else QColor(255, 255, 255, 84)


def paint_glass(widget, painter, radius=GUI_RADIUS, bounds=None, tint=None, draw_edge=True):
    """Sample the cached, blurred wallpaper without blurring panel contents."""
    painter.setRenderHint(QPainter.Antialiasing)
    rect = bounds or QRectF(widget.rect()).adjusted(1, 1, -1, -1)
    radius = min(float(radius), rect.width() / 2, rect.height() / 2)
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    backdrop = _backdrop(widget)
    painter.save()
    painter.setClipPath(path)
    if backdrop is not None:
        offset = backdrop.mapFromGlobal(widget.mapToGlobal(QPoint()))
        painter.drawImage(QPointF(-offset.x(), -offset.y()), backdrop.material_image())
    else:
        painter.fillPath(path, QColor(colors()["surface"]))
    painter.fillPath(path, glass_tint() if tint is None else tint)
    painter.restore()
    if draw_edge:
        edge = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        edge.setColorAt(0, QColor(255, 255, 255, 42 if isDarkTheme() else 225))
        edge.setColorAt(1, QColor(255, 255, 255, 16 if isDarkTheme() else 96))
        painter.setPen(QPen(edge, 1))
        painter.drawPath(path)
    if widget.property("dragActive"):
        painter.setPen(QPen(QColor(colors()["focus"]), 2))
        painter.drawRoundedRect(rect, radius, radius)


class GlassBackdrop(QWidget):
    """Cache a pale, low-saturation wallpaper and its frosted material."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._material_key = None
        self._wallpaper = QImage()
        self._material = QImage()

    def _prepare_images(self):
        key = (self.width(), self.height(), isDarkTheme())
        if key == self._material_key:
            return
        width, height, dark = key
        if width <= 0 or height <= 0:
            return
        image = QImage(width, height, QImage.Format_RGBA8888)
        image.fill(QColor(colors()["bg"]))
        painter = QPainter(image)
        gradient = QLinearGradient(0, 0, 0, height)
        gradient.setColorAt(0, QColor("#202631" if dark else "#eaf0f7"))
        gradient.setColorAt(1, QColor("#1d242b" if dark else "#e4ebe9"))
        painter.fillRect(image.rect(), gradient)
        # Broad, quiet color fields remain visible through the shared glass tint.
        clouds = (
            (0.18, 0.25, 0.66, "#384d67" if dark else "#bfd4eb"),
            (0.91, 0.35, 0.62, "#454257" if dark else "#d8cce5"),
            (0.53, 1.02, 0.62, "#304c4b" if dark else "#c7ddd4"),
            (0.57, 0.02, 0.48, "#3c4148" if dark else "#f4f0e7"),
        )
        for x, y, radius, color in clouds:
            cloud = QRadialGradient(width * x, height * y, width * radius)
            center = QColor(color)
            center.setAlpha(180)
            cloud.setColorAt(0, center)
            cloud.setColorAt(1, QColor(center.red(), center.green(), center.blue(), 0))
            painter.fillRect(image.rect(), cloud)
        # A diffuse silhouette supplies quiet transmitted shadows behind the glass.
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(98, 120, 148, 35 if dark else 19))
        painter.drawEllipse(QRectF(width * .70, height * .17, width * .075, height * .12))
        shoulders = QPainterPath()
        shoulders.moveTo(width * .65, height * .65)
        shoulders.cubicTo(width * .64, height * .26, width * .83, height * .26,
                          width * .84, height * .65)
        shoulders.closeSubpath()
        painter.drawPath(shoulders)
        painter.end()
        bits = image.constBits()
        bits.setsize(image.byteCount())
        wallpaper = Image.frombytes("RGBA", (width, height), bytes(bits))
        blurred = wallpaper.filter(ImageFilter.GaussianBlur(16))
        self._material = QImage(
            blurred.tobytes(), width, height, width * 4, QImage.Format_RGBA8888
        ).copy()
        self._wallpaper = self._material
        self._material_key = key

    def material_image(self):
        self._prepare_images()
        return self._material

    def paintEvent(self, event):
        self._prepare_images()
        painter = QPainter(self)
        painter.drawImage(0, 0, self._wallpaper)


def studio_icon(icon, size=24, selected=False):
    """Render a single, consistently weighted glyph with no decorative tile."""
    color = colors()["accentText" if selected else "muted"]
    return _line_icon(icon, size, color)


@lru_cache(maxsize=128)
def _line_icon(icon, size, color):
    scale = 3
    image = QPixmap(size * scale, size * scale)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(scale, scale)
    glyph_size = round(size * 0.72)
    glyph = icon.icon(color=QColor(color)).pixmap(glyph_size * scale, glyph_size * scale)
    margin = (size - glyph_size) / 2
    painter.drawPixmap(QRectF(margin, margin, glyph_size, glyph_size), glyph, QRectF(glyph.rect()))
    painter.end()
    image.setDevicePixelRatio(scale)
    return QIcon(image)


class GlassPanel(QWidget):
    def __init__(self, parent=None, radius=GUI_RADIUS):
        super().__init__(parent)
        self.radius = min(float(radius), GUI_RADIUS)

    def showEvent(self, event):
        super().showEvent(event)
        if self.graphicsEffect() is None:
            shadow = QGraphicsDropShadowEffect(self)
            shadow.setBlurRadius(24)
            shadow.setOffset(0, 5)
            shadow.setColor(QColor(28, 44, 62, 32 if isDarkTheme() else 18))
            self.setGraphicsEffect(shadow)

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_glass(self, painter, self.radius)


class GlassSurfaceFilter(QObject):
    """Apply the same material to existing Fluent cards without replacing controls."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Paint:
            painter = QPainter(obj)
            if obj.property("glassRow"):
                group = obj.parentWidget()
                rect = QRectF(group.rect()).adjusted(1, 1, -1, -1)
                rect.setTop(36)
                clip = QPainterPath()
                clip.addRoundedRect(rect, GUI_RADIUS, GUI_RADIUS)
                clip.translate(-obj.x(), -obj.y())
                painter.setClipPath(clip)
                backdrop = _backdrop(obj)
                if backdrop is not None:
                    offset = backdrop.mapFromGlobal(obj.mapToGlobal(QPoint()))
                    painter.drawImage(QPointF(-offset.x(), -offset.y()), backdrop.material_image())
                    painter.fillRect(
                        obj.rect(),
                        glass_tint(),
                    )
                painter.setPen(QPen(QColor(colors()["border"]), 0.6))
                painter.drawLine(20, obj.height() - 1, obj.width() - 20, obj.height() - 1)
            else:
                rect = QRectF(obj.rect()).adjusted(1, 1, -1, -1)
                if isinstance(obj, SettingCardGroup):
                    rect.setTop(36)
                paint_glass(obj, painter, obj.property("glassRadius") or GUI_RADIUS, rect)
            return True
        return super().eventFilter(obj, event)


def _paint_primary_toggle_content(button, painter):
    painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    painter.setPen(QColor("#ffffff"))
    style = button.toolButtonStyle()
    width, height = button.width(), button.height()
    text = button.text()
    iw, ih = button.iconSize().width(), button.iconSize().height()
    icon = getattr(button, "_icon", None)
    if isinstance(icon, FluentIconBase):
        icon = icon.icon(Theme.DARK)
    elif isinstance(icon, Icon):
        icon = icon.fluentIcon.icon(Theme.DARK)
    if style == Qt.ToolButtonTextOnly:
        painter.drawText(button.rect(), Qt.AlignCenter, text)
        return
    if style == Qt.ToolButtonTextBesideIcon:
        icon_rect = QRectF(11, (height - ih) / 2, iw, ih)
        label_rect = QRectF(26, 0, width - 26, height)
        alignment = Qt.AlignCenter
    elif style == Qt.ToolButtonTextUnderIcon:
        icon_rect = QRectF((width - iw) / 2, 9, iw, ih)
        label_rect = QRectF(0, ih + 13, width, height - ih - 13)
        alignment = Qt.AlignHCenter | Qt.AlignTop
    else:
        icon_rect = QRectF((width - iw) / 2, (height - ih) / 2, iw, ih)
        label_rect = None
        alignment = Qt.AlignCenter
    if icon is not None:
        drawIcon(icon, painter, icon_rect)
    if text and label_rect is not None:
        painter.setPen(QColor("#ffffff"))
        painter.drawText(label_rect, alignment, text)


def animate_control_hover(widget, hovered):
    """Interruptible 140 ms mouse feedback; keyboard focus stays immediate."""
    animation = getattr(widget, "_studio_hover_animation", None)
    if animation is None:
        animation = QVariantAnimation(widget)
        animation.setDuration(140)
        animation.setEasingCurve(QEasingCurve.OutCubic)
        def update(value):
            widget.setProperty("studioHover", value)
            widget.update()
        animation.valueChanged.connect(update)
        widget._studio_hover_animation = animation
    animation.stop()
    animation.setStartValue(float(widget.property("studioHover") or 0))
    animation.setEndValue(1.0 if hovered and widget.isEnabled() else 0.0)
    animation.start()


def paint_control_surface(widget, painter, *, primary=False, selected=False, pressed=False):
    """Shared frosted gradient, quiet edge light and visible focus ring."""
    dark = isDarkTheme()
    enabled = widget.isEnabled()
    hover = float(widget.property("studioHover") or 0) if enabled else 0
    primary = primary and enabled
    selected = selected and enabled
    radius = min(GUI_RADIUS, widget.width() / 2, widget.height() / 2)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.save()
    if not enabled:
        painter.setOpacity(.55)
    paint_glass(widget, painter, radius,
                tint=QColor(24, 25, 30, 115) if dark else QColor(255, 255, 255, 65), draw_edge=False)
    rect = QRectF(widget.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
    face = QLinearGradient(rect.topLeft(), rect.bottomRight())
    if primary:
        face.setColorAt(0, QColor("#526fe5" if not pressed else "#3c58c8"))
        face.setColorAt(.55, QColor("#5263d8" if not pressed else "#4353ba"))
        face.setColorAt(1, QColor("#7660d0" if not pressed else "#624eaf"))
    elif selected or pressed:
        face.setColorAt(0, QColor(95, 129, 238, 72 if dark else 42))
        face.setColorAt(1, QColor(145, 109, 213, 50 if dark else 24))
    else:
        face.setColorAt(0, QColor(255, 255, 255, int((20 if dark else 64) + hover * 16)))
        face.setColorAt(1, QColor(111, 130, 213, int((10 if dark else 12) + hover * 12)))
    painter.setPen(Qt.NoPen)
    painter.setBrush(face)
    painter.drawRoundedRect(rect, radius, radius)
    if hover > .01:
        glow = QColor(139, 159, 250, int(24 * hover))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(glow, 3))
        painter.drawRoundedRect(rect.adjusted(.3, .3, -.3, -.3), radius, radius)
    edge = QLinearGradient(rect.topLeft(), rect.bottomRight())
    edge.setColorAt(0, QColor(255, 255, 255, 100 if dark else 215))
    edge.setColorAt(.45, QColor(165, 183, 245, int(45 + hover * 100)))
    edge.setColorAt(1, QColor(115, 106, 191, 75 if selected else 42))
    painter.setPen(QPen(edge, 1))
    painter.setBrush(Qt.NoBrush)
    painter.drawRoundedRect(rect, radius, radius)
    if selected:
        border = QColor(colors()["accent"])
        border.setAlpha(150 if dark else 100)
        painter.setPen(QPen(border, 1))
        painter.drawRoundedRect(rect, radius, radius)
    if widget.hasFocus() and enabled:
        painter.setPen(QPen(QColor(colors()["focus"]), 1.6))
        painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius - 1, radius - 1)
    painter.restore()


class GlassButtonFilter(QObject):
    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Enter, QEvent.Leave):
            animate_control_hover(obj, event.type() == QEvent.Enter)
        if event.type() in (QEvent.FocusIn, QEvent.FocusOut, QEvent.MouseButtonPress,
                            QEvent.MouseButtonRelease, QEvent.EnabledChange):
            obj.update()
        if event.type() == QEvent.Paint:
            painter = QPainter(obj)
            paint_control_surface(obj, painter, primary=isinstance(obj, PrimaryPushButton),
                                  selected=obj.isChecked(), pressed=obj.isDown())
            painter.end()
        return super().eventFilter(obj, event)


def shell_styles():
    c = colors()
    return f"""
        QMainWindow {{ background: {c["bg"]}; }}
        QWidget {{ color: {c["text"]}; font-family: {FONT_CSS}; font-size: 14px; }}
        QWidget#studioRoot, QWidget#studioHeader, QWidget#workspace, QWidget#studioTitleBar,
        QWidget#HomeInterface, QWidget#TaskCreationInterface, QWidget#TranscriptionInterface,
        QWidget#SubtitleInterface, QWidget#VideoSynthesisInterface {{ background: transparent; }}
        QLabel {{ background: transparent; border: none; }}
        QLabel[role='brand'], QLabel[role='pageTitle'] {{ font-size: 20px; font-weight: 600; }}
        QLabel[role='muted'], QLabel[role='caption'] {{ color: {c["muted"]}; font-size: 12px; }}
        QLabel[role='section'], QLabel[role='field'], QLabel[role='cardTitle'],
        QLabel[role='statusValue'] {{ font-size: 14px; font-weight: 500; }}
        QToolButton[studioNav='true'] {{ background: transparent; border: 1px solid transparent;
            border-radius: {GUI_RADIUS}px; padding: 0 12px; text-align: left; }}
        QToolButton[studioNav='true']:hover {{ background: transparent; }}
        QToolButton[studioNav='true']:checked {{ background: transparent; border-color: transparent; color: {c["accentText"]}; font-weight: 500; }}
        QToolButton[studioNav='true']:pressed {{ background: transparent; }}
        QToolButton[studioNav='true']:focus {{ border-color: {c["accent"]}; }}
        QWidget#dropTarget {{ background: {c["glass"]}; border: 1px dashed {c["border"]}; border-radius: {GUI_RADIUS}px; }}
        QLabel#dropIcon {{ background: transparent; border: none; }}
        QWidget#workflowTabs QToolButton {{ background: transparent; border: 1px solid transparent;
            border-radius: {GUI_RADIUS}px; color: {c["muted"]}; font-size: 14px; padding: 0 16px; }}
        QWidget#workflowTabs QToolButton:hover {{ color: {c["text"]}; background: transparent; }}
        QWidget#workflowTabs QToolButton:checked {{ background: transparent; color: {c["accentText"]};
            border: 1px solid transparent; font-weight: 500; }}
        QWidget#workflowTabs QToolButton:focus {{ border-color: {c["accent"]}; }}
        QScrollArea {{ background: transparent; border: none; }}
        QScrollArea > QWidget > QWidget {{ background: transparent; }}
        QToolTip {{ font-family: {FONT_CSS}; font-size: 12px; color: {c["text"]}; background: {c["bg"]};
            border: 1px solid {c["border"]}; border-radius: {GUI_RADIUS}px; padding: 8px; }}
        QMenu {{ font-family: {FONT_CSS}; font-size: 14px; }}
    """


def control_styles(c):
    primary = c["accent"]
    primary_end = c["accentHover"]
    primary_text = "#ffffff"
    return f"""
        QPushButton, QAbstractSpinBox, PushButton, PrimaryPushButton, DropDownPushButton, ComboBox, ToolButton,
        TransparentDropDownPushButton, PillPushButton, LineEdit, SearchLineEdit,
        TableView, TableWidget, TextEdit, PlainTextEdit, SpinBox, DoubleSpinBox {{
            font-family: {FONT_CSS}; font-size: 14px; color: {c["text"]}; }}
        QPushButton, PushButton, PrimaryPushButton, DropDownPushButton, ComboBox {{ border-radius: {GUI_RADIUS}px; min-height: 28px; }}
        QPushButton, PushButton, DropDownPushButton, ComboBox {{ background: {c["field"]}; border: 1px solid {c["controlBorder"]};
            color: {c["text"]}; padding: 5px 16px; }}
        ComboBox {{ padding: 5px 36px 5px 16px; }}
        QPushButton:hover, PushButton:hover, ComboBox:hover, DropDownPushButton:hover {{ background: {c["hover"]}; }}
        QPushButton:pressed, PushButton:pressed {{ background: {c["tint"]}; }}
        QPushButton:disabled, PushButton:disabled {{ color: {c["muted"]}; background: {c["subtle"]}; }}
        PrimaryPushButton {{ background: {primary};
            border: 1px solid {primary}; color: {primary_text}; padding: 5px 20px; font-weight: 500; }}
        PrimaryPushButton:hover {{ background: {primary_end}; }}
        PrimaryPushButton:pressed {{ background: {primary}; border-color: {c["accent"]}; }}
        PrimaryPushButton:disabled {{ background: {c["subtle"]}; border-color: {c["border"]}; color: {c["muted"]}; }}
        PushButton:focus, PrimaryPushButton:focus, ComboBox:focus {{ border-color: {c["accent"]}; }}
        QPushButton[controlSize='tool'] {{ min-height: 24px; padding: 5px 12px; border-radius: {GUI_RADIUS}px; }}
        QPushButton[controlSize='compact'] {{ min-height: 22px; padding: 5px 10px; border-radius: {GUI_RADIUS}px; }}
        QPushButton[controlSize='primary'] {{ min-height: 30px; padding: 5px 20px; }}
        QPushButton[controlSize='tool'][hasIcon='true'],
        QPushButton[controlSize='compact'][hasIcon='true'] {{ padding-left: 36px; padding-right: 12px; }}
        QPushButton[controlSize='primary'][hasIcon='true'] {{ padding-left: 40px; padding-right: 16px; }}
        TransparentDropDownPushButton[controlSize='tool'][hasIcon='true'] {{ padding-left: 36px; padding-right: 32px; }}
        LineEdit, SearchLineEdit {{ background: {c["field"]}; color: {c["text"]};
            border: 1px solid {c["border"]}; border-radius: {GUI_RADIUS}px; padding: 0 12px; min-height: 38px; }}
        LineEdit:hover, SearchLineEdit:hover {{ border-color: {c["borderHover"]}; }}
        LineEdit:focus, SearchLineEdit:focus {{ border: 1px solid {c["focus"]}; background: {c["field"]}; }}
        TableView, TableWidget {{ background: {c["glass"]}; alternate-background-color: {c["subtle"]};
            color: {c["text"]}; border: 1px solid {c["border"]}; border-radius: {GUI_RADIUS}px; gridline-color: {c["border"]}; }}
        QHeaderView {{ background: transparent; }}
        QHeaderView::section {{ background: {c["subtle"]}; color: {c["muted"]};
            border: none; border-bottom: 1px solid {c["border"]}; padding: 12px 8px; font-size: 12px; font-weight: 500; }}
        QTableView::item {{ padding: 8px 12px; border-bottom: 1px solid {c["border"]}; }}
        QTableView::item:selected {{ color: {c["text"]}; background: {c["tint"]}; }}
        QTableView::item:hover {{ background: {c["hover"]}; }}
        TransparentDropDownPushButton {{ background: transparent; border: 1px solid transparent; border-radius: {GUI_RADIUS}px; padding: 0 12px; }}
        TransparentDropDownPushButton:hover {{ background: {c["subtle"]}; }}
        TransparentDropDownPushButton:pressed {{ background: {c["tint"]}; }}
        QAbstractSpinBox {{ background: {c["glass"]}; border: 1px solid {c["border"]}; border-radius: {GUI_RADIUS}px; padding: 4px 8px; min-height: 30px; }}
        QTextEdit, TextEdit, PlainTextEdit {{ background: {c["glass"]}; border: 1px solid {c["border"]}; border-radius: {GUI_RADIUS}px; }}
    """


def polish_controls(root):
    """Apply typography and material consistently to native and Fluent widgets."""
    if not hasattr(root, "_glass_filter"):
        root._glass_filter = GlassSurfaceFilter(root)
    light, dark = control_styles(LIGHT), control_styles(DARK)
    panel_names = {
        "transcription_command_container",
        "synthesis_command_container",
        "file_bar_container",
        "operation_bar_container",
    }
    for widget in root.findChildren(QWidget):
        role = widget.property("role")
        size = 20 if role in ("brand", "pageTitle") else 12 if role in ("muted", "caption") else 14
        bold = role in ("brand", "pageTitle", "section", "field", "cardTitle", "statusValue")
        widget.setFont(
            studio_font(
                size,
                QFont.DemiBold
                if role in ("brand", "pageTitle")
                else QFont.Medium
                if bold
                else QFont.Normal,
            )
        )
        if hasattr(widget, "_studio_icon"):
            widget.setIcon(studio_icon(widget._studio_icon, size=24, selected=widget.isChecked()))
        if isinstance(
            widget,
            (
                PushButton,
                PrimaryPushButton,
                LineEdit,
                ComboBox,
                TableView,
                TableWidget,
                TransparentDropDownPushButton,
                QToolButton,
                QPushButton,
                QAbstractSpinBox,
                QTextEdit,
            ),
        ):
            setCustomStyleSheet(widget, light, dark)
            if type(widget).__module__ == "PyQt5.QtWidgets":
                addStyleSheet(widget, CustomStyleSheet(widget))
        if isinstance(widget, SettingCardGroup):
            widget.titleLabel.setProperty("role", "section")
            widget.titleLabel.setFont(studio_font(14, QFont.DemiBold))
            widget.cardLayout.setSpacing(0)
            widget.installEventFilter(root._glass_filter)
        elif hasattr(widget, "contentLabel") and hasattr(widget, "titleLabel"):
            if hasattr(widget, "iconLabel"):
                original = getattr(widget.iconLabel, "_studio_source_icon", widget.iconLabel._icon)
                if isinstance(original, FluentIcon):
                    widget.iconLabel._studio_source_icon = original
                    widget.iconLabel.setIcon(studio_icon(original, size=24))
                    widget.iconLabel.setFixedSize(24, 24)
            content = widget.contentLabel.text()
            widget.titleLabel.setToolTip(content)
            widget.titleLabel.setStyleSheet(
                f"font-family: {FONT_CSS}; font-size: 14px; font-weight: 400;"
            )
            if not widget.property("keepContent"):
                widget.contentLabel.setMaximumHeight(0)
                widget.contentLabel.hide()
                if (
                    widget.minimumHeight() == widget.maximumHeight()
                    and widget.__class__.__name__ != "HeaderSettingCard"
                ):
                    widget.setFixedHeight(60)
            widget.setProperty("glassRow", isinstance(widget.parentWidget(), SettingCardGroup))
            transparent_card = "SettingCard { background: transparent; border: none; }"
            setCustomStyleSheet(widget, transparent_card, transparent_card)
            widget.installEventFilter(root._glass_filter)
        elif (
            isinstance(widget, CardWidget)
            or widget.property("panel")
            or widget.objectName() in panel_names
        ):
            widget.setProperty("glassRadius", GUI_RADIUS)
            widget.installEventFilter(root._glass_filter)
        if isinstance(widget, CardWidget):
            widget.setBorderRadius(GUI_RADIUS)
        if isinstance(widget, (TableView, TableWidget)):
            widget.setBorderRadius(GUI_RADIUS)
    for widget in root.findChildren(QLabel):
        role = widget.property("role")
        size = 20 if role in ("brand", "pageTitle") else 12 if role in ("caption", "muted") else 14
        weight = (
            600
            if role in ("brand", "pageTitle")
            else 500
            if role in ("section", "field", "cardTitle", "statusValue")
            else 400
        )
        if widget.objectName() == "dropIcon":
            continue
        widget.setStyleSheet(
            f"font-family: {FONT_CSS}; font-size: {size}px; font-weight: {weight}; background: transparent; border: none;"
        )
        widget.setFont(
            studio_font(
                size,
                QFont.DemiBold
                if weight == 600
                else QFont.Medium
                if weight == 500
                else QFont.Normal,
            )
        )
    if not hasattr(root, "_glass_button_filter"):
        root._glass_button_filter = GlassButtonFilter(root)
    button_css = """
        QPushButton, QToolButton, PushButton, PrimaryPushButton, ComboBox,
        DropDownPushButton, TransparentDropDownPushButton {
            background: transparent; border: 1px solid transparent;
        }
        QPushButton:hover, QPushButton:pressed, QPushButton:disabled,
        QToolButton:hover, QToolButton:pressed, QToolButton:checked,
        PushButton:hover, PushButton:pressed, PushButton:disabled,
        PrimaryPushButton:hover, PrimaryPushButton:pressed, PrimaryPushButton:disabled,
        ComboBox:hover, ComboBox:pressed {
            background: transparent; border-color: transparent;
        }
    """
    for button in root.findChildren((QPushButton, QToolButton)):
        if isinstance(button, PrimaryPushButton):
            button.setProperty("controlSize", "primary")
            button.setFixedHeight(42)
            button.setMinimumWidth(136)
            button.setIconSize(QSize(18, 18))
            source_icon = getattr(button, "_icon", None)
            if isinstance(source_icon, FluentIconBase):
                # Primary actions keep a light glyph against the blue face in both themes.
                button.setIcon(source_icon.icon(color=QColor("#ffffff")))
        elif isinstance(button, (PushButton, TransparentDropDownPushButton)):
            compact = button.property("controlSize") == "compact"
            button.setProperty("controlSize", "compact" if compact else "tool")
            button.setFixedHeight(34 if compact else 40)
            button.setIconSize(QSize(16, 16))
        if button.property("workflowTab"):
            continue
        # Spin-box steppers and editor tool buttons keep their compact affordances.
        if button.width() < 64 or button.height() < 28:
            continue
        button.installEventFilter(root._glass_button_filter)
        if button.graphicsEffect() is None:
            shadow = QGraphicsDropShadowEffect(button)
            shadow.setBlurRadius(20)
            shadow.setOffset(0, 2)
            shadow.setColor(QColor(12, 18, 30, 18))
            button.setGraphicsEffect(shadow)
        setCustomStyleSheet(button, light + button_css, dark + button_css)
        if type(button).__module__ == "PyQt5.QtWidgets":
            addStyleSheet(button, CustomStyleSheet(button))
    for group in root.findChildren(SettingCardGroup):
        group.adjustSize()


def polish_dialog(dialog):
    dialog.widget.setProperty("panel", True)
    if hasattr(dialog, "titleLabel"):
        dialog.titleLabel.setProperty("role", "field")
    polish_controls(dialog)
    dialog.buttonGroup.setStyleSheet("background: transparent; border: none;")
    dialog.setStyleSheet(dialog.styleSheet() + shell_styles())


class StudioPopupFilter(QObject):
    """Apply shared typography to popups created after the main window."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show:
            if isinstance(obj, (MessageBoxBase, ColorDialog)):
                polish_dialog(obj)
            elif isinstance(obj, RoundMenu):
                obj.view.setStyleSheet(
                    f"QListWidget {{ font-family: {FONT_CSS}; font-size: 14px; }}"
                )
                obj.view.setFont(studio_font())
                obj.view.setPalette(obj.palette())
        return super().eventFilter(obj, event)


class WorkflowTabButton(QToolButton):
    """Workflow tab whose icon and label share one centered content box."""

    def paintEvent(self, event):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = ""
        option.icon = QIcon()
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.CC_ToolButton, option)

        text = self.text()
        icon = self.icon()
        if not text and icon.isNull():
            return

        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        contents_width = 0
        icon_width = self.iconSize().width() if not icon.isNull() else 0
        icon_height = self.iconSize().height() if not icon.isNull() else 0
        gap = WORKFLOW_TAB_CONTENT_GAP if not icon.isNull() and text else 0
        font = studio_font(WORKFLOW_TAB_TEXT_SIZE)
        text_width = QFontMetrics(font).horizontalAdvance(text) if text else 0
        contents_width = icon_width + gap + text_width
        left = (self.width() - contents_width) / 2

        if not icon.isNull():
            icon_rect = QRectF(
                left,
                (self.height() - icon_height) / 2,
                icon_width,
                icon_height,
            )
            icon.paint(
                painter,
                icon_rect.toRect(),
                Qt.AlignCenter,
                QIcon.Normal if self.isEnabled() else QIcon.Disabled,
            )

        if text:
            if not self.isEnabled():
                color = QColor(colors()["muted"])
            elif self.isChecked():
                color = QColor(colors()["accentText"])
            elif self.underMouse():
                color = QColor(colors()["text"])
            else:
                color = QColor(colors()["muted"])
            painter.setPen(color)
            painter.setFont(font)
            text_rect = QRectF(
                left + icon_width + gap,
                0,
                text_width + 1,
                self.height(),
            )
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, text)


class WorkflowTabs(GlassPanel):
    """Icon tabs with one animated selection surface shared across the row."""

    def __init__(self, parent=None, shortcuts=True):
        super().__init__(parent)
        self.setObjectName("workflowTabs")
        self.shortcuts = shortcuts
        self.items = {}
        self._active_key = None
        self._indicator_rect = QRectF()
        self._animate_selection = False
        self._indicator_animation = QVariantAnimation(self)
        self._indicator_animation.setDuration(180)
        self._indicator_animation.setEasingCurve(QEasingCurve.OutCubic)
        self._indicator_animation.valueChanged.connect(self._set_indicator_rect)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.box = QHBoxLayout(self)
        self.box.setContentsMargins(6, 6, 6, 6)
        self.box.setSpacing(4)
        self.setFixedHeight(54)

    def addItem(self, routeKey, text, onClick):
        button = WorkflowTabButton(self)
        button.setProperty("workflowTab", True)
        button.setText(text)
        icons = {
            "TaskCreationInterface": FluentIcon.FOLDER_ADD,
            "TranscriptionInterface": FluentIcon.MICROPHONE,
            "SubtitleInterface": FluentIcon.EDIT,
            "VideoSynthesisInterface": FluentIcon.VIDEO,
            "services": FluentIcon.CLOUD,
            "processing": FluentIcon.EDIT,
            "application": FluentIcon.SETTING,
        }
        if routeKey in icons:
            button._studio_icon = icons[routeKey]
            button.setIcon(
                studio_icon(button._studio_icon, size=WORKFLOW_TAB_ICON_SIZE)
            )
            button.toggled.connect(
                lambda checked, item=button: item.setIcon(
                    studio_icon(
                        item._studio_icon,
                        size=WORKFLOW_TAB_ICON_SIZE,
                        selected=checked,
                    )
                )
            )
            button.setIconSize(
                QSize(WORKFLOW_TAB_ICON_SIZE, WORKFLOW_TAB_ICON_SIZE)
            )
            button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        button.setAccessibleName(text)
        button.setToolTip(f"{text}  Ctrl+{len(self.items) + 1}" if self.shortcuts else text)
        button.setCheckable(True)
        button.setCursor(Qt.PointingHandCursor)
        button.setFixedHeight(42)
        button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        button.installEventFilter(self)
        self.group.addButton(button)
        self.box.addWidget(button, 1)
        self.items[routeKey] = button
        button.clicked.connect(lambda: self.setCurrentItem(routeKey))
        button.clicked.connect(onClick)

    def eventFilter(self, obj, event):
        if obj.property("workflowTab"):
            if event.type() == QEvent.MouseButtonPress:
                self._animate_selection = event.button() == Qt.LeftButton
            elif event.type() == QEvent.KeyPress:
                self._animate_selection = False
        return super().eventFilter(obj, event)

    def setCurrentItem(self, key):
        if key not in self.items:
            return
        changed = key != self._active_key
        self._active_key = key
        self.items[key].setChecked(True)
        if changed:
            self._move_indicator(self._animate_selection and self.isVisible())
        self._animate_selection = False

    def _set_indicator_rect(self, rect):
        self._indicator_rect = QRectF(rect)
        self.update()

    def _move_indicator(self, animate=False):
        if self._active_key is None:
            return
        self.box.activate()
        target = QRectF(self.items[self._active_key].geometry())
        self._indicator_animation.stop()
        if animate and not self._indicator_rect.isEmpty():
            self._indicator_animation.setStartValue(self._indicator_rect)
            self._indicator_animation.setEndValue(target)
            self._indicator_animation.start()
        else:
            self._set_indicator_rect(target)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._move_indicator()

    def showEvent(self, event):
        super().showEvent(event)
        self._move_indicator()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._indicator_rect.isEmpty():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self._indicator_rect.adjusted(0.5, 0.5, -0.5, -0.5)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        start = QColor(colors()["accent"])
        start.setAlpha(68 if isDarkTheme() else 45)
        end = QColor("#a6a1ef")
        end.setAlpha(42 if isDarkTheme() else 32)
        gradient.setColorAt(0, start)
        gradient.setColorAt(1, end)
        painter.setBrush(gradient)
        edge = QColor(colors()["accent"])
        edge.setAlpha(62 if isDarkTheme() else 38)
        painter.setPen(QPen(edge, 1))
        painter.drawRoundedRect(rect, GUI_RADIUS, GUI_RADIUS)


class EmptyTableState(QLabel):
    def __init__(self, table, title, description=""):
        super().__init__(title, table.viewport())
        self.table = table
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setProperty("role", "muted")
        self.setToolTip(description)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        table.viewport().installEventFilter(self)
        model = table.model()
        model.layoutChanged.connect(self.refresh)
        model.modelReset.connect(self.refresh)
        model.rowsInserted.connect(self.refresh)
        model.rowsRemoved.connect(self.refresh)
        self.refresh()

    def refresh(self, *args):
        self.setGeometry(self.table.viewport().rect().adjusted(24, 16, -24, -16))
        self.setVisible(self.table.model().rowCount() == 0)
        self.raise_()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            self.refresh()
        return super().eventFilter(obj, event)

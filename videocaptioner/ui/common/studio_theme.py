"""Shared native glass surfaces, controls, and typography for Zhimu."""

import weakref
from functools import lru_cache

from PyQt5 import sip
from PyQt5.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PyQt5.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QRegion,
)
from PyQt5.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLineEdit,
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
    InfoBar,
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

from videocaptioner.ui.common.rust_glass import GlassScene
from videocaptioner.ui.common.rust_glass_material import (
    ACCENT,
    ACCENT_HOVER,
    ACCENT_PRESSED,
    backdrop_image,
    continuous_rect,
    frosted_source,
    ink_is_dark,
    material_color,
    palette,
    refract,
    relative_luminance,
    to_qimage,
)
from videocaptioner.ui.common.scrolling import configure_scrolling, is_scrolling
from videocaptioner.ui.common.typography import (
    FALLBACK_FONT_FAMILIES,
    GUI_FONT_FAMILY,
    ensure_gui_fonts_loaded,
    gui_font,
    gui_font_families,
)
from videocaptioner.ui.common.typography import available_font_weights as _available_font_weights

LIGHT = palette()
DARK = palette(True)
FONT_PREFERENCES = (GUI_FONT_FAMILY, *FALLBACK_FONT_FAMILIES)
FONT_FAMILIES = list(FONT_PREFERENCES)
FONT_CSS = "'Noto Sans SC'"
GUI_RADIUS = 28
WORKFLOW_TAB_ICON_SIZE = 28
WORKFLOW_TAB_TEXT_SIZE = 18
WORKFLOW_TAB_CONTENT_GAP = 6


def initialize_fonts():
    """Load the same Chinese-first UI family for Latin and Chinese glyphs."""
    global FONT_FAMILIES, FONT_CSS
    app = QApplication.instance()
    if not app.property("studioFontsLoaded"):
        app.setProperty("studioFontsLoaded", True)
        app._studio_popup_filter = StudioPopupFilter(app)
        app.installEventFilter(app._studio_popup_filter)
    ensure_gui_fonts_loaded()
    FONT_FAMILIES = gui_font_families()
    _available_font_weights.cache_clear()
    FONT_CSS = ", ".join(f"'{name}'" for name in FONT_FAMILIES)
    app.setFont(studio_font())


def studio_font(size=14, weight=QFont.Normal):
    return gui_font(size, weight)


def colors(widget=None):
    if widget is None:
        return dict(DARK if isDarkTheme() else LIGHT)
    backdrop = _backdrop(widget)
    if backdrop is None:
        return dict(DARK if isDarkTheme() else LIGHT)
    backdrop._prepare_images()
    point = backdrop.mapFromGlobal(widget.mapToGlobal(widget.rect().center()))
    cache_key = (id(backdrop), backdrop._material_key, backdrop._gpu_scene.frame_revision, point.x(), point.y())
    if getattr(widget, "_atrium_color_key", None) == cache_key:
        return dict(widget._atrium_colors)
    scene = backdrop._gpu_scene
    frame_valid = not scene.frame.isNull() and scene.frame_key == scene._size_key()
    image = scene.frame if frame_valid else backdrop._material
    ratio = image.width() / max(1, backdrop.width())
    x = min(max(round(point.x() * ratio), 0), image.width() - 1)
    y = min(max(round(point.y() * ratio), 0), image.height() - 1)
    previous = getattr(widget, "_atrium_dark_ink", not isDarkTheme())
    samples = [
        relative_luminance(
            image.pixelColor(
                min(max(x + dx, 0), image.width() - 1), min(max(y + dy, 0), image.height() - 1)
            )
        )
        for dx, dy in ((0, 0), (-12, 0), (12, 0), (0, -4), (0, 4))
    ]
    state = (not isDarkTheme()) if not frame_valid else ink_is_dark(sum(samples) / len(samples), previous)
    widget._atrium_dark_ink = state
    widget._atrium_color_key = cache_key
    widget._atrium_colors = dict(LIGHT if state else DARK)
    return dict(widget._atrium_colors)


def label(text, role="body", parent=None):
    widget = QLabel(text, parent)
    widget.setProperty("role", role)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.PlainText)
    return widget


def _backdrop(widget):
    parent = widget
    while parent is not None:
        if isinstance(parent, GlassBackdrop):
            return parent
        if hasattr(parent, "centralWidget"):
            root = parent.centralWidget()
            if isinstance(root, GlassBackdrop):
                return root
        parent = parent.parentWidget()
    # Detached menus/dialogs share the application scene, not a desktop capture.
    app = QApplication.instance()
    if app is not None:
        for window in app.topLevelWidgets():
            if hasattr(window, "centralWidget"):
                root = window.centralWidget()
                if isinstance(root, GlassBackdrop) and window.isVisible():
                    return root
    return None


def glass_tint():
    return QColor(22, 25, 31, 158) if isDarkTheme() else QColor(248, 250, 253, 155)


def paint_glass(widget, painter, radius=28, bounds=None, tint=None, draw_edge=True):
    """A cached background lens, thin dispersion rim and directional highlight."""
    painter.setRenderHint(QPainter.Antialiasing)
    rect = bounds or QRectF(widget.rect()).adjusted(1, 1, -1, -1)
    path = continuous_rect(rect, radius)
    backdrop = _backdrop(widget)
    painter.save()
    painter.setClipPath(path)
    if backdrop is not None:
        kind = "field" if isinstance(widget, (QLineEdit, QAbstractSpinBox)) else "control" if isinstance(widget, QAbstractButton) else "panel"
        if backdrop._gpu_scene.draw(widget, painter, rect, radius, kind):
            painter.restore()
            if widget.property("dragActive"):
                painter.setPen(QPen(QColor(ACCENT), 2))
                painter.drawPath(path)
            return
    if backdrop is not None and widget.width() > 0 and widget.height() > 0:
        backdrop._prepare_images()
        offset = backdrop.mapFromGlobal(widget.mapToGlobal(QPoint()))
        key = (
            id(backdrop),
            backdrop._material_key,
            offset.x(),
            offset.y(),
            widget.width(),
            widget.height(),
            round(radius),
        )
        if is_scrolling(widget) or (backdrop._gpu_scene.binary is not None and not backdrop._gpu_scene.failed):
            # During motion, sample the shared preblurred image. No per-control
            # PIL mesh, RGB split, conversion or texture allocation on a frame.
            painter.drawImage(
                QRectF(widget.rect()), backdrop._material,
                QRectF(offset.x(), offset.y(), widget.width(), widget.height()),
            )
        elif getattr(widget, "_atrium_lens_key", None) != key:
            # Edge-extend detached popups so their lens never samples black pixels.
            x = min(max(offset.x(), 0), max(0, backdrop.width() - widget.width()))
            y = min(max(offset.y(), 0), max(0, backdrop.height() - widget.height()))
            source = backdrop._source
            if widget.width() > source.width or widget.height() > source.height:
                source = source.resize(
                    (max(source.width, widget.width()), max(source.height, widget.height()))
                )
            widget._atrium_lens = refract(source, (x, y, widget.width(), widget.height()), radius)
            widget._atrium_lens_key = key
        if not is_scrolling(widget) and not (backdrop._gpu_scene.binary is not None and not backdrop._gpu_scene.failed):
            painter.drawImage(0, 0, widget._atrium_lens)
    else:
        painter.fillPath(path, material_color(colors()["surface"]))
    painter.fillPath(path, glass_tint() if tint is None else tint)
    painter.restore()
    if draw_edge:
        edge = QLinearGradient(rect.topLeft(), rect.bottomRight())
        edge.setColorAt(0, QColor(255, 255, 255, 220))
        edge.setColorAt(0.35, QColor(230, 248, 255, 90))
        edge.setColorAt(0.68, QColor(228, 237, 248, 36))
        edge.setColorAt(1, QColor(255, 255, 255, 130))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(edge, 1))
        painter.drawPath(path)
    if widget.property("dragActive"):
        painter.setPen(QPen(QColor(ACCENT), 2))
        painter.drawPath(path)


class GlassBackdrop(QWidget):
    """rust-glass GPU scene with a preblurred native compatibility material."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._material_key = None
        self._wallpaper = QImage()
        self._material = QImage()
        self._source = None
        self._gpu_scene = GlassScene(self)

    def _prepare_images(self):
        key = (self.width(), self.height(), isDarkTheme(), self.devicePixelRatioF())
        if key == self._material_key or min(key[:2]) <= 0:
            return
        width, height, dark, dpr = key
        self._wallpaper = backdrop_image(round(width * dpr), round(height * dpr), dark).copy()
        self._wallpaper.setDevicePixelRatio(dpr)
        logical_wallpaper = self._wallpaper.scaled(width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        logical_wallpaper.setDevicePixelRatio(1.0)
        self._source = frosted_source(logical_wallpaper)
        self._material = to_qimage(self._source)
        self._material_key = key
        self._gpu_scene.schedule()

    def material_image(self):
        self._prepare_images()
        return self._material

    def paintEvent(self, event):
        self._prepare_images()
        painter = QPainter(self)
        painter.drawImage(0, 0, self._wallpaper)


def studio_icon(icon, size=24, selected=False, widget=None):
    """Render a single, consistently weighted glyph with no decorative tile."""
    color = colors(widget)["accentText" if selected else "text"]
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
    def __init__(self, parent=None, radius=28):
        super().__init__(parent)
        self.radius = min(28, radius)

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_glass(self, painter, self.radius)


class GlassSurfaceFilter(QObject):
    """Apply the same material to existing Fluent cards without replacing controls."""

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Show, QEvent.Resize) and obj.objectName() == "centerWidget":
            path = continuous_rect(QRectF(obj.rect()), 24)
            obj.setMask(QRegion(path.toFillPolygon().toPolygon()))
        if event.type() == QEvent.Paint:
            painter = QPainter(obj)
            if obj.objectName() == "buttonGroup" and obj.parentWidget().property("panel"):
                parent = obj.parentWidget()
                rect = QRectF(parent.rect()).adjusted(1, 1, -1, -1)
                clip = continuous_rect(rect, 24)
                clip.translate(-obj.x(), -obj.y())
                painter.setClipPath(clip)
                paint_glass(obj, painter, 0, draw_edge=False)
            elif obj.property("glassRow"):
                group = obj.parentWidget()
                rect = QRectF(group.rect()).adjusted(1, 1, -1, -1)
                rect.setTop(36)
                clip = QPainterPath()
                clip.addRoundedRect(rect, 24, 24)
                clip.translate(-obj.x(), -obj.y())
                painter.setClipPath(clip)
                backdrop = _backdrop(obj)
                if backdrop is not None:
                    offset = backdrop.mapFromGlobal(obj.mapToGlobal(QPoint()))
                    backdrop._prepare_images()
                    scene = backdrop._gpu_scene
                    if not scene.frame.isNull() and scene.frame_key == scene._size_key():
                        painter.drawImage(QPointF(-offset.x(), -offset.y()), scene.frame)
                    else:
                        painter.drawImage(QPointF(-offset.x(), -offset.y()), backdrop.material_image())
                        painter.fillRect(obj.rect(), glass_tint())
                painter.setPen(QPen(material_color(colors()["border"]), 0.6))
                painter.drawLine(20, obj.height() - 1, obj.width() - 20, obj.height() - 1)
            else:
                rect = QRectF(obj.rect()).adjusted(1, 1, -1, -1)
                if isinstance(obj, SettingCardGroup):
                    rect.setTop(36)
                paint_glass(obj, painter, obj.property("glassRadius") or 28, rect)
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


def _animate_control_state(widget, name, target, duration=130, immediate=False):
    """Retarget from the current frame, without queued or perpetual animations."""
    attribute = "_studio_" + name.lower() + "_animation"
    animation = getattr(widget, attribute, None)
    if animation is None:
        animation = QVariantAnimation(widget)
        animation.setEasingCurve(QEasingCurve.OutCubic)

        def update(value):
            widget.setProperty("studio" + name, value)
            widget.update()

        animation.valueChanged.connect(update)
        setattr(widget, attribute, animation)
    if not immediate and animation.state() == QVariantAnimation.Running and animation.endValue() == target:
        return
    animation.stop()
    current = float(widget.property("studio" + name) or 0)
    if immediate or abs(current - target) < 0.001:
        widget.setProperty("studio" + name, target)
        widget.update()
        return
    animation.setDuration(duration)
    animation.setStartValue(current)
    animation.setEndValue(target)
    animation.start()


def animate_control_hover(widget, hovered):
    _animate_control_state(widget, "Hover", float(hovered and widget.isEnabled()))


def control_interaction_event(widget, event):
    """Visual feedback only; Qt retains click, drag, menu and keyboard semantics."""
    kind = event.type()
    if kind in (QEvent.Hide, QEvent.EnabledChange, QEvent.WindowDeactivate):
        _animate_control_state(widget, "Press", 0.0, immediate=True)
        _animate_control_state(widget, "Hover", 0.0, immediate=True)
    elif kind == QEvent.FocusOut:
        _animate_control_state(widget, "Press", 0.0, immediate=True)
    elif kind in (QEvent.Enter, QEvent.Leave):
        animate_control_hover(widget, kind == QEvent.Enter)
        if kind == QEvent.Leave:
            _animate_control_state(widget, "Press", 0.0, 160)
    elif widget.isEnabled():
        if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            widget.setProperty("studioKeyboardFocus", False)
            _animate_control_state(widget, "Press", 1.0, 80)
        elif kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            _animate_control_state(widget, "Press", 0.0, 180)
        elif kind == QEvent.MouseMove and event.buttons() & Qt.LeftButton:
            _animate_control_state(widget, "Press", float(widget.rect().contains(event.pos())), 80)
        elif kind in (QEvent.KeyPress, QEvent.KeyRelease):
            if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
                widget.setProperty("studioKeyboardFocus", True)
                _animate_control_state(widget, "Press", float(kind == QEvent.KeyPress), immediate=True)
    if kind == QEvent.FocusIn:
        widget.setProperty("studioKeyboardFocus", event.reason() != Qt.MouseFocusReason)
    if kind in (QEvent.FocusIn, QEvent.FocusOut):
        widget.update()


def _blend_color(first, second, amount):
    a, b = QColor(first), QColor(second)
    return QColor(*(round(x + (y - x) * amount) for x, y in zip(a.getRgb(), b.getRgb())))


def paint_control_feedback(widget, painter, rect, primary=False, selected=False, pressed=False,
                           face=True):
    """Bounded gradient rim and surface compression keep text on native pixels."""
    enabled = widget.isEnabled()
    hover = float(widget.property("studioHover") or 0) if enabled else 0
    press = float(widget.property("studioPress") or 0) if enabled else 0
    if widget.property("studioPress") is None and enabled:
        press = float(pressed)
    rect = rect.adjusted(0.7 * press, 0.7 * press, -0.7 * press, -0.7 * press)
    path = continuous_rect(rect, rect.height() / 2)
    c = colors(widget)
    if face:
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if primary:
            top = _blend_color(QColor(ACCENT).lighter(119), ACCENT_HOVER, hover * 0.55)
            bottom = QColor(ACCENT).darker(112)
            top = _blend_color(top, ACCENT_PRESSED, press * 0.7)
            bottom = _blend_color(bottom, QColor(ACCENT_PRESSED).darker(112), press)
        else:
            base = material_color(c["selected"] if selected else c["hover"])
            top, bottom = QColor(base), QColor(base)
            strength = 1.0 if selected else hover * 0.8 + press * 0.6
            top.setAlpha(min(255, round(base.alpha() * strength * (1.25 - press * 0.25))))
            bottom.setAlpha(min(255, round(base.alpha() * strength * (0.48 + press * 0.5))))
        gradient.setColorAt(0, top)
        gradient.setColorAt(1, bottom)
        painter.fillPath(path, gradient)
    intensity = min(1.0, hover * 0.8 + press * 0.65)
    if intensity or selected or primary:
        edge = QLinearGradient(
            rect.topLeft() + QPointF(rect.width() * press * 0.22, 0), rect.bottomRight()
        )
        edge.setColorAt(0, QColor(255, 255, 255, round(110 + 105 * intensity)))
        edge.setColorAt(0.38 + 0.18 * hover, QColor(213, 232, 255, round(50 + 100 * intensity)))
        edge.setColorAt(1, QColor(0, 122, 255, round(45 + 65 * intensity)))
        painter.setBrush(Qt.NoBrush)
        if intensity:
            # A few translucent strokes replace costly shadow/blur effects.
            for width, alpha in ((4.5, 18), (2.8, 30)):
                painter.setPen(QPen(QColor(68, 157, 255, round(alpha * intensity)), width))
                painter.drawPath(path)
        painter.setPen(QPen(edge, 1.1 + 0.3 * intensity))
        painter.drawPath(path)
    if widget.hasFocus() and enabled and widget.property("studioKeyboardFocus") is not False:
        painter.setPen(QPen(QColor(ACCENT), 1.6))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(continuous_rect(rect.adjusted(2, 2, -2, -2), rect.height() / 2 - 2))


def paint_control_face(painter, rect, radius, c):
    """One translucent face/rim for options, buttons and editable fields."""
    path = continuous_rect(rect, radius)
    base = material_color(c["field"])
    top, bottom = QColor(base), QColor(base)
    top.setAlpha(min(255, round(base.alpha() * 1.15)))
    bottom.setAlpha(round(base.alpha() * 0.75))
    face = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    face.setColorAt(0, top)
    face.setColorAt(1, bottom)
    painter.fillPath(path, face)
    # Directional light replaces the heavy, uniform grey capsule outline.
    edge = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    edge.setColorAt(0, QColor(255, 255, 255, 160))
    edge.setColorAt(0.45, material_color(c["controlBorder"]))
    edge.setColorAt(1, material_color(c["controlBorder"]))
    painter.setPen(QPen(edge, 1))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(path)


def _gpu_surface_ready(widget):
    backdrop = _backdrop(widget)
    if backdrop is None:
        return False
    scene = backdrop._gpu_scene
    return not scene.frame.isNull() and scene.frame_key == scene._size_key() and id(widget) in scene.frame_nodes


def paint_control_surface(widget, painter, primary=False, selected=False, pressed=False):
    """Capsule glass, gradient body, and smooth mouse feedback in both themes."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    if not widget.isEnabled():
        painter.setOpacity(0.45)
    radius = (widget.height() - 2) / 2
    paint_glass(widget, painter, radius)
    rect = QRectF(widget.rect()).adjusted(2, 2, -2, -2)
    if not _gpu_surface_ready(widget):
        paint_control_face(painter, rect, radius, colors(widget))
    paint_control_feedback(widget, painter, rect, primary, selected, pressed)
    painter.restore()


class GlassInputFilter(QObject):
    def eventFilter(self, obj, event):
        if event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            obj.update()
        if event.type() == QEvent.Paint:
            painter = QPainter(obj)
            paint_glass(obj, painter, obj.height() / 2)
            path = continuous_rect(QRectF(obj.rect()).adjusted(1, 1, -1, -1), obj.height() / 2)
            c = colors(obj)
            if not _gpu_surface_ready(obj):
                paint_control_face(painter, path.boundingRect(), obj.height() / 2, c)
            if obj.hasFocus():
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(ACCENT), 1.5))
                painter.drawRoundedRect(
                    QRectF(obj.rect()).adjusted(1, 1, -1, -1),
                    (obj.height() - 2) / 2,
                    (obj.height() - 2) / 2,
                )
            painter.end()
            QLineEdit.paintEvent(obj, event)
            return True
        return False


class GlassButtonFilter(QObject):
    def eventFilter(self, obj, event):
        control_interaction_event(obj, event)
        if event.type() == QEvent.Paint:
            painter = QPainter(obj)
            paint_control_surface(
                obj,
                painter,
                primary=isinstance(obj, PrimaryPushButton),
                selected=obj.isChecked(),
                pressed=obj.isDown(),
            )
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
        QLabel[role='statusValue'] {{ font-size: 14px; font-weight: 400; }}
        QToolButton[studioNav='true'] {{ background: transparent; border: 1px solid transparent;
            border-radius: 23px; padding: 0 12px; text-align: left; }}
        QToolButton[studioNav='true']:hover {{ background: transparent; }}
        QToolButton[studioNav='true']:checked {{ background: transparent; border-color: transparent; color: {c["accentText"]}; font-weight: 400; }}
        QToolButton[studioNav='true']:pressed {{ background: transparent; }}
        QToolButton[studioNav='true']:focus {{ border-color: {c["accent"]}; }}
        QWidget#dropTarget {{ background: {c["glass"]}; border: 1px dashed {c["border"]}; border-radius: 28px; }}
        QLabel#dropIcon {{ background: transparent; border: none; }}
        QWidget#workflowTabs QToolButton {{ background: transparent; border: 1px solid transparent;
            border-radius: 21px; color: {c["muted"]}; font-size: 14px; padding: 0 16px; }}
        QWidget#workflowTabs QToolButton:hover {{ color: {c["text"]}; background: transparent; }}
        QWidget#workflowTabs QToolButton:checked {{ background: transparent; color: {c["accentText"]};
            border: 1px solid transparent; font-weight: 400; }}
        QWidget#workflowTabs QToolButton:focus {{ border-color: {c["accent"]}; }}
        QScrollArea {{ background: transparent; border: none; }}
        QScrollArea > QWidget > QWidget {{ background: transparent; }}
        QToolTip {{ font-family: {FONT_CSS}; font-size: 12px; color: {c["text"]}; background: {c["bg"]};
            border: 1px solid {c["border"]}; border-radius: 8px; padding: 8px; }}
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
        QPushButton, PushButton, PrimaryPushButton, DropDownPushButton, ComboBox {{ border-radius: 20px; min-height: 28px; }}
        QPushButton, PushButton, DropDownPushButton, ComboBox {{ background: {c["field"]}; border: 1px solid {c["controlBorder"]};
            color: {c["text"]}; padding: 5px 16px; }}
        ComboBox {{ padding: 5px 36px 5px 16px; }}
        QPushButton:hover, PushButton:hover, ComboBox:hover, DropDownPushButton:hover {{ background: {c["hover"]}; }}
        QPushButton:pressed, PushButton:pressed {{ background: {c["tint"]}; }}
        QPushButton:disabled, PushButton:disabled {{ color: {c["muted"]}; background: {c["subtle"]}; }}
        PrimaryPushButton {{ background: {primary};
            border: 1px solid {primary}; color: {primary_text}; padding: 5px 20px; font-weight: 400; }}
        PrimaryPushButton:hover {{ background: {primary_end}; }}
        PrimaryPushButton:pressed {{ background: {primary}; border-color: {c["accent"]}; }}
        PrimaryPushButton:disabled {{ background: {c["subtle"]}; border-color: {c["border"]}; color: {c["muted"]}; }}
        PushButton:focus, PrimaryPushButton:focus, ComboBox:focus {{ border-color: {c["accent"]}; }}
        QPushButton[controlSize='tool'] {{ min-height: 24px; padding: 5px 12px; border-radius: 20px; }}
        QPushButton[controlSize='compact'] {{ min-height: 22px; padding: 5px 10px; border-radius: 17px; }}
        QPushButton[controlSize='primary'] {{ min-height: 30px; padding: 5px 20px; }}
        QPushButton[controlSize='tool'][hasIcon='true'],
        QPushButton[controlSize='compact'][hasIcon='true'] {{ padding-left: 36px; padding-right: 12px; }}
        QPushButton[controlSize='primary'][hasIcon='true'] {{ padding-left: 40px; padding-right: 16px; }}
        TransparentDropDownPushButton[controlSize='tool'][hasIcon='true'] {{ padding-left: 36px; padding-right: 32px; }}
        LineEdit, SearchLineEdit {{ background: {c["field"]}; color: {c["text"]};
            border: 1px solid {c["border"]}; border-radius: 20px; padding: 0 12px; min-height: 32px; }}
        LineEdit:hover, SearchLineEdit:hover {{ border-color: {c["borderHover"]}; }}
        LineEdit:focus, SearchLineEdit:focus {{ border: 1px solid {c["focus"]}; background: {c["field"]}; }}
        TableView, TableWidget {{ background: {c["glass"]}; alternate-background-color: {c["subtle"]};
            color: {c["text"]}; border: 1px solid {c["border"]}; border-radius: 28px; gridline-color: {c["border"]}; }}
        QHeaderView {{ background: transparent; }}
        QHeaderView::section {{ background: {c["subtle"]}; color: {c["muted"]};
            border: none; border-bottom: 1px solid {c["border"]}; padding: 12px 8px; font-size: 12px; font-weight: 400; }}
        QTableView::item {{ padding: 8px 12px; border-bottom: 1px solid {c["border"]}; }}
        QTableView::item:selected {{ color: {c["text"]}; background: {c["tint"]}; }}
        QTableView::item:hover {{ background: {c["hover"]}; }}
        TransparentDropDownPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 16px; padding: 0 12px; }}
        TransparentDropDownPushButton:hover {{ background: {c["subtle"]}; }}
        TransparentDropDownPushButton:pressed {{ background: {c["tint"]}; }}
        QAbstractSpinBox {{ background: {c["glass"]}; border: 1px solid {c["border"]}; border-radius: 20px; padding: 4px 8px; min-height: 30px; }}
        QTextEdit, TextEdit, PlainTextEdit {{ background: {c["glass"]}; border: 1px solid {c["border"]}; border-radius: 20px; }}
        QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
        QScrollBar::handle:vertical {{ background: {c["controlBorder"]}; border-radius: 3px; min-height: 28px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        QSlider::groove:horizontal {{ background: {c["subtle"]}; height: 4px; border-radius: 2px; }}
        QSlider::sub-page:horizontal {{ background: {c["accent"]}; border-radius: 2px; }}
        QSlider::handle:horizontal {{ background: white; border: 1px solid {c["border"]};
            width: 18px; height: 18px; margin: -7px 0; border-radius: 9px; }}
        QProgressBar {{ background: {c["subtle"]}; border: none; border-radius: 3px; }}
        QProgressBar::chunk {{ background: {c["accent"]}; border-radius: 3px; }}

    """


def polish_controls(root):
    """Apply typography and material consistently to native and Fluent widgets."""
    if not hasattr(root, "_glass_filter"):
        root._glass_filter = GlassSurfaceFilter(root)
    if not hasattr(root, "_glass_input_filter"):
        root._glass_input_filter = GlassInputFilter(root)
    configure_scrolling(root)
    light, dark = control_styles(LIGHT), control_styles(DARK)
    panel_names = {
        "transcription_command_container",
        "synthesis_command_container",
        "file_bar_container",
        "operation_bar_container",
    }
    for widget in root.findChildren(QWidget):
        configure_scrolling(widget)
        widget._atrium_ink_key = None
        role = widget.property("role")
        size = 20 if role in ("brand", "pageTitle") else 12 if role in ("muted", "caption") else 14
        widget.setFont(
            studio_font(
                size,
                QFont.Bold if role in ("brand", "pageTitle") else QFont.Normal,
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
                QLineEdit,
                QAbstractItemView,
                QTextEdit,
            ),
        ):
            setCustomStyleSheet(widget, light, dark)
            if type(widget).__module__ == "PyQt5.QtWidgets":
                addStyleSheet(widget, CustomStyleSheet(widget))
        if isinstance(widget, QLineEdit) and not isinstance(
            widget.parentWidget(), QAbstractSpinBox
        ):
            widget.installEventFilter(root._glass_input_filter)
            widget.setProperty("atriumInput", True)
        if isinstance(widget, SettingCardGroup):
            widget.titleLabel.setProperty("role", "section")
            widget.titleLabel.setFont(studio_font(14))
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
            widget.setProperty("glassRadius", 28)
            widget.installEventFilter(root._glass_filter)
        if isinstance(widget, CardWidget):
            widget.setBorderRadius(28)
        if isinstance(widget, (TableView, TableWidget)):
            widget.setBorderRadius(28)
    for widget in root.findChildren(QLabel):
        role = widget.property("role")
        size = 20 if role in ("brand", "pageTitle") else 12 if role in ("caption", "muted") else 14
        weight = 600 if role in ("brand", "pageTitle") else 400
        if widget.objectName() == "dropIcon":
            continue
        widget.setStyleSheet(
            f"font-family: {FONT_CSS}; font-size: {size}px; font-weight: {weight}; background: transparent; border: none;"
        )
        widget.setFont(
            studio_font(
                size,
                QFont.Bold if weight == 600 else QFont.Normal,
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
        # Edge highlights carry depth without offscreen effects on text.
        setCustomStyleSheet(button, light + button_css, dark + button_css)
        if type(button).__module__ == "PyQt5.QtWidgets":
            addStyleSheet(button, CustomStyleSheet(button))
    app = QApplication.instance()
    if not hasattr(app, "_atrium_ink_filter"):
        app._atrium_ink_filter = AdaptiveInkFilter(app)
        app.installEventFilter(app._atrium_ink_filter)
    app._atrium_ink_filter.register(root)
    for group in root.findChildren(SettingCardGroup):
        group.adjustSize()


def polish_dialog(dialog):
    dialog.widget.setProperty("panel", True)
    dialog.widget.setStyleSheet(
        "QFrame#centerWidget { background: transparent; border: none; border-radius: 24px; }"
    )
    dialog.widget.setAttribute(Qt.WA_TranslucentBackground)
    dialog.buttonGroup.setProperty("panel", True)
    dialog.buttonGroup.setAttribute(Qt.WA_TranslucentBackground)
    dialog.setShadowEffect(24, (0, 4), QColor(0, 0, 0, 30))
    if hasattr(dialog, "titleLabel"):
        dialog.titleLabel.setProperty("role", "field")
    polish_controls(dialog)
    dialog.buttonGroup.setStyleSheet(
        "QFrame#buttonGroup { background: transparent; border: none; }"
    )
    dialog.setStyleSheet(dialog.styleSheet() + shell_styles())


class AdaptiveInkFilter(QObject):
    """Debounced regional ink updates, without retaining deleted Qt wrappers."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.widgets = weakref.WeakSet()
        self._refreshing = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(45)
        self.timer.timeout.connect(self.refresh)

    def register(self, root):
        for widget in [root, *root.findChildren(QWidget)]:
            if isinstance(
                widget,
                (QLabel, QPushButton, QToolButton, QLineEdit, QTextEdit, QAbstractSpinBox, QAbstractItemView),
            ):
                self.widgets.add(widget)
        self.timer.start()

    def eventFilter(self, obj, event):
        if self._refreshing:
            return False
        if event.type() in (QEvent.Wheel, QEvent.Move) and is_scrolling(obj):
            self.timer.start(150)
        elif event.type() in (
            QEvent.Show, QEvent.Move, QEvent.Resize, QEvent.PaletteChange,
            QEvent.MouseButtonRelease,
        ) and isinstance(obj, QWidget) and obj in self.widgets:
            if not self.timer.isActive():
                self.timer.start(45)
        return False

    def refresh(self):
        self._refreshing = True
        try:
            self._refresh_widgets()
        finally:
            self._refreshing = False

    def _refresh_widgets(self):
        for widget in list(self.widgets):
            if sip.isdeleted(widget) or not widget.isVisible() or is_scrolling(widget):
                continue
            c = colors(widget)
            primary = isinstance(widget, PrimaryPushButton)
            selected = isinstance(widget, QToolButton) and widget.isChecked()
            foreground = "#ffffff" if primary and widget.isEnabled() else c["text"]
            key = (foreground, c["muted"], selected, widget.isEnabled())
            if getattr(widget, "_atrium_ink_key", None) == key:
                continue
            widget._atrium_ink_key = key
            source_icon = getattr(widget, "_studio_source_icon", None)
            if source_icon is not None:
                widget.setIcon(studio_icon(source_icon, 24, widget=widget))
            qp = widget.palette()
            for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
                qp.setColor(role, QColor(foreground))
            qp.setColor(QPalette.PlaceholderText, material_color(c["muted"]))
            widget.setPalette(qp)
            base = widget.styleSheet().split("/* atrium ink */")[0]
            if isinstance(widget, QLabel):
                ink = c["muted"] if widget.property("role") in ("caption", "muted") else foreground
                css = f"QLabel {{ color: {ink}; }}"
            else:
                selector = type(widget).__name__
                css = f"{selector} {{ color: {foreground}; }}"
                if isinstance(widget, (QPushButton, QToolButton)):
                    css += f"""{selector}, {selector}:hover, {selector}:pressed,
                        {selector}:checked, {selector}:disabled {{ background: transparent;
                        border: 1px solid transparent; color: {foreground}; }}"""
                elif isinstance(widget, QLineEdit) and widget.property("atriumInput"):
                    radius = max(1, (widget.height() - 2) // 2)
                    css += f"""QLineEdit, QLineEdit:hover, QLineEdit:focus,
                        {selector}, {selector}:hover, {selector}:focus {{ background: transparent;
                        border: 1px solid transparent; border-radius: {radius}px;
                        color: {foreground}; selection-background-color: {ACCENT};
                        selection-color: white; padding-left: 12px; }}"""
                elif isinstance(widget, QAbstractSpinBox):
                    css += f"""QAbstractSpinBox {{ color: {foreground}; background: {c["field"]};
                        border: 1px solid {c["border"]}; border-radius: 18px; }}"""
            widget.setStyleSheet(base + "/* atrium ink */" + css)
            icon = getattr(widget, "_studio_icon", None)
            if icon is not None:
                widget.setIcon(studio_icon(icon, widget.iconSize().width(), selected, widget))
            widget.update()


class StudioPopupFilter(QObject):
    """Apply shared typography to popups created after the main window."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show:
            if isinstance(obj, (MessageBoxBase, ColorDialog)):
                polish_dialog(obj)
            elif isinstance(obj, RoundMenu):
                c = colors(obj)
                obj.setStyleSheet("RoundMenu { background: transparent; border: none; }")
                obj.view.viewport().setAutoFillBackground(False)
                obj.view.setAttribute(Qt.WA_TranslucentBackground)
                obj.view.setStyleSheet(f"""
                    QListWidget {{ font-family: {FONT_CSS}; font-size: 13px;
                        color: {c["text"]}; background: transparent; border: none;
                        padding: 6px; outline: none; }}
                    QListWidget::item {{ height: 32px; border-radius: 16px; padding: 0 12px; }}
                    QListWidget::item:selected {{ background: {c["hover"]}; color: {c["text"]}; }}
                """)
                obj.view.setFont(studio_font(13))
                obj.installEventFilter(self)
            elif isinstance(obj, InfoBar):
                obj.setStyleSheet("InfoBar { background: transparent; border: none; }")
                obj.installEventFilter(self)
                app = QApplication.instance()
                if hasattr(app, "_atrium_ink_filter"):
                    app._atrium_ink_filter.register(obj)
        if event.type() == QEvent.Paint and isinstance(obj, (InfoBar, RoundMenu)):
            painter = QPainter(obj)
            paint_glass(obj, painter, 20 if isinstance(obj, RoundMenu) else 24)
            painter.end()
            return True
        return super().eventFilter(obj, event)


class WorkflowTabButton(QToolButton):
    """Workflow tab whose icon and label share one centered content box."""

    def event(self, event):
        control_interaction_event(self, event)
        return super().event(event)

    def paintEvent(self, event):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = ""
        option.icon = QIcon()
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.CC_ToolButton, option)
        painter.setRenderHint(QPainter.Antialiasing)
        paint_control_feedback(self, painter, QRectF(self.rect()).adjusted(2, 2, -2, -2),
                               selected=False, pressed=self.isDown())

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
                color = QColor(colors(self)["muted"])
            elif self.isChecked():
                color = QColor(colors(self)["accentText"])
            elif self.underMouse():
                color = QColor(colors(self)["text"])
            else:
                color = QColor(colors(self)["muted"])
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
        super().__init__(parent, radius=27)
        self.radius = 27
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
            button.setIcon(studio_icon(button._studio_icon, size=WORKFLOW_TAB_ICON_SIZE))
            button.toggled.connect(
                lambda checked, item=button: item.setIcon(
                    studio_icon(item._studio_icon, size=WORKFLOW_TAB_ICON_SIZE, selected=checked)
                )
            )
            button.setIconSize(QSize(WORKFLOW_TAB_ICON_SIZE, WORKFLOW_TAB_ICON_SIZE))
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
        paint_control_feedback(self, painter, rect, selected=True)
        painter.end()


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

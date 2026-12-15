"""Responsive wheel/touchpad scrolling and cheap glass rendering while in motion."""

from PyQt5.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt, QTimer
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QApplication,
    QScrollArea,
    QWidget,
)


class ScrollActivity(QObject):
    """One short, retargetable animation per axis; pixel gestures stay direct."""

    def __init__(self, area):
        super().__init__(area)
        self.area = area
        self.active = False
        self.handle_wheel = isinstance(area, (QScrollArea, QAbstractItemView))
        self.animations = {}
        self.remainders = {}
        self.settle = QTimer(self)
        self.settle.setSingleShot(True)
        self.settle.setInterval(150)
        self.settle.timeout.connect(self.finish)
        for bar in (area.verticalScrollBar(), area.horizontalScrollBar()):
            animation = QPropertyAnimation(bar, b"value", self)
            animation.setDuration(140)
            animation.setEasingCurve(QEasingCurve.OutCubic)
            self.animations[bar] = animation
            bar.valueChanged.connect(self.touch)
            bar.sliderPressed.connect(animation.stop)
        # Replace Fluent's queue-based wheel delegate, not its scrollbar UI.
        for name in ("scrollDelagate", "delegate"):
            delegate = getattr(area, name, None)
            if delegate is not None and self.handle_wheel:
                area.viewport().removeEventFilter(delegate)
        area.viewport().installEventFilter(self)
        area.installEventFilter(self)

    def touch(self, *_):
        self.active = True
        self.settle.start()

    def finish(self):
        self.active = False
        self.area.viewport().update()
        for child in self.area.viewport().findChildren(QWidget):
            child.update()
        ink = getattr(QApplication.instance(), "_atrium_ink_filter", None)
        if ink is not None:
            ink.timer.start(0)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress:
            for animation in self.animations.values():
                animation.stop()
            self.remainders.clear()
        if not self.handle_wheel or event.type() != QEvent.Wheel or event.modifiers() & Qt.ControlModifier:
            return False
        pixels = event.pixelDelta()
        delta = pixels if not pixels.isNull() else event.angleDelta()
        dx, dy = delta.x(), delta.y()
        if event.modifiers() & Qt.ShiftModifier and not dx:
            dx, dy = dy, 0
        moved = False
        for bar, amount in ((self.area.horizontalScrollBar(), dx),
                            (self.area.verticalScrollBar(), dy)):
            if not amount:
                continue
            animation = self.animations[bar]
            distance = -amount
            if pixels.isNull():
                distance *= QApplication.wheelScrollLines() * max(16, bar.singleStep()) / 120
            start = bar.value()
            # Continue toward the current target, but reverse immediately.
            pending = animation.endValue() if animation.state() == animation.Running else start
            base = pending if (pending - start) * distance > 0 else start
            remainder = self.remainders.get(bar, 0)
            if remainder * distance < 0:
                remainder = 0
            desired = base + distance + remainder
            target = max(bar.minimum(), min(bar.maximum(), round(desired)))
            self.remainders[bar] = desired - target if bar.minimum() < desired < bar.maximum() else 0
            animation.stop()
            if target == start:
                if self.remainders[bar]:
                    moved = True
                continue
            self.touch()
            if not pixels.isNull():
                bar.setValue(target)
            else:
                animation.setStartValue(start)
                animation.setEndValue(target)
                animation.start()
            moved = True
        event.setAccepted(moved)
        if not moved:
            # Forward explicitly: Qt's viewport filter (and synthetic events)
            # does not reliably propagate an ignored wheel to nested areas.
            parent = self.area.parentWidget()
            while parent is not None:
                activity = getattr(parent, "_atrium_scroll_activity", None)
                if activity is not None and activity.handle_wheel:
                    return activity.eventFilter(parent.viewport(), event)
                parent = parent.parentWidget()
        return True


def configure_scrolling(widget):
    """Idempotent, including dynamically created tables, editors and popups."""
    if not isinstance(widget, QAbstractScrollArea):
        return
    if hasattr(widget, "_atrium_scroll_activity"):
        return
    if isinstance(widget, QAbstractItemView):
        widget.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        widget.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    widget._atrium_scroll_activity = ScrollActivity(widget)


def is_scrolling(widget):
    if not isinstance(widget, QWidget):
        return False
    while widget is not None:
        activity = getattr(widget, "_atrium_scroll_activity", None)
        if activity is not None and activity.active:
            return True
        widget = widget.parentWidget()
    return False

"""Consistent labelled choices and switches for workflow pages."""
from PyQt5.QtCore import QRectF, QSize, Qt
from PyQt5.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import QVBoxLayout, QWidget
from qfluentwidgets import CheckBox, ComboBox

from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.studio_theme import (
    GUI_RADIUS,
    animate_control_hover,
    colors,
    label,
    paint_control_surface,
    studio_font,
)


def option_field(title, control, parent=None):
    field = QWidget(parent)
    field.setMinimumWidth(0)
    layout = QVBoxLayout(field)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    caption = label(title, 'caption', field)
    caption.setBuddy(control)
    layout.addWidget(caption)
    layout.addWidget(control)
    control.setAccessibleName(title)
    control.setMinimumHeight(40)
    return field


class ConfigCombo(ComboBox):
    def __init__(self, item, choices, parent=None):
        super().__init__(parent)
        self.config_item = item
        self.choices = list(choices)
        self.addItems([text for text, value in self.choices])
        self.sync(item.value)
        self.currentIndexChanged.connect(self._commit)
        item.valueChanged.connect(self.sync)

    def sync(self, value):
        index = next((i for i, (_, option) in enumerate(self.choices) if option == value), -1)
        self.blockSignals(True)
        self.setCurrentIndex(index)
        self.blockSignals(False)

    def _commit(self, index):
        if 0 <= index < len(self.choices):
            cfg.set(self.config_item, self.choices[index][1])


class ConfigCheckBox(CheckBox):
    def __init__(self, text, item, parent=None):
        super().__init__(parent)
        self.setFont(studio_font(14))
        self.setFixedHeight(40)
        self.setText(text)
        self.setAccessibleName(text)
        self.setChecked(item.value)
        self.stateChanged.connect(lambda state: cfg.set(item, bool(state)))
        item.valueChanged.connect(self.sync)

    def sync(self, value):
        self.blockSignals(True)
        self.setChecked(value)
        self.blockSignals(False)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 62, 40)

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def enterEvent(self, event):
        super().enterEvent(event)
        animate_control_hover(self, True)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        animate_control_hover(self, False)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        paint_control_surface(self, painter, selected=self.isChecked(), pressed=self.isDown())
        if not self.isEnabled():
            painter.setOpacity(.45)
        box = QRectF(14, (self.height() - 18) / 2, 18, 18)
        box_radius = min(GUI_RADIUS, box.width() / 2, box.height() / 2)
        if self.isChecked():
            gradient = QLinearGradient(box.topLeft(), box.bottomRight())
            gradient.setColorAt(0, QColor("#526fe5"))
            gradient.setColorAt(1, QColor("#7660d0"))
            painter.setPen(Qt.NoPen)
            painter.setBrush(gradient)
            painter.drawRoundedRect(box, box_radius, box_radius)
            check = QPainterPath()
            check.moveTo(box.left() + 4, box.top() + 9)
            check.lineTo(box.left() + 7.5, box.top() + 12.5)
            check.lineTo(box.left() + 14, box.top() + 5.5)
            painter.setPen(QPen(Qt.white, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(check)
        else:
            painter.setPen(QPen(QColor(colors()["muted"]), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(box, box_radius, box_radius)
        painter.setFont(self.font())
        painter.setPen(QColor(colors()["text"]))
        painter.drawText(self.rect().adjusted(42, 0, -12, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        painter.end()

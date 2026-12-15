"""Asynchronous rust-glass GPU backing plates for native Qt controls.

Only app artwork and control geometry cross the process boundary. Text, video,
files, API credentials and business state stay in their existing Qt widgets.
"""
from __future__ import annotations

import json
import logging
import os
import struct
import sys
import weakref
from pathlib import Path

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, QPoint, QPointF, QProcess, QRectF, Qt, QTimer
from PyQt5.QtGui import QImage
from PyQt5.QtWidgets import QApplication, QWidget
from qfluentwidgets import isDarkTheme

logger = logging.getLogger(__name__)
MAX_FRAME_BYTES = 8192 * 8192 * 4


def renderer_path():
    """Find the bundled renderer or a developer's local release build."""
    name = "zhimu-glass.exe" if sys.platform == "win32" else "zhimu-glass"
    root = Path(__file__).resolve().parents[3]
    candidates = [
        Path(getattr(sys, "_MEIPASS", root)) / "resource" / "bin" / name,
        root / "resource" / "bin" / name,
        root / "native" / "rust-glass-bridge" / "target" / "release" / name,
    ]
    override = os.environ.get("ZHIMU_GLASS_RENDERER")
    if override:
        candidates.insert(0, Path(override))
    return next((p for p in candidates if p.is_file()), None)


def clipped_bounds(widget, root, rect):
    """Clip scrolling controls to every ancestor, in root logical coordinates."""
    offset = root.mapFromGlobal(widget.mapToGlobal(QPoint()))
    bounds = QRectF(rect).translated(offset)
    clip = QRectF(root.rect())
    parent = widget.parentWidget()
    while parent is not None and parent is not root:
        position = root.mapFromGlobal(parent.mapToGlobal(QPoint()))
        clip = clip.intersected(QRectF(parent.rect()).translated(position))
        parent = parent.parentWidget()
    return bounds, clip


class GlassScene(QObject):
    """Render once after layout settles; idle windows have no render timer."""
    def __init__(self, backdrop):
        super().__init__(backdrop)
        self.root = backdrop
        self.surfaces = weakref.WeakKeyDictionary()
        self.frame = QImage()
        self.frame_nodes = {}
        self.frame_key = None
        self.last_key = None
        self.pending = None
        self.serial = 0
        self.frame_revision = 0
        self.buffer = bytearray()
        self.metadata = None
        self.failed = False
        self.diagnostics = {"engine": "qt-fallback", "reason": "renderer not built"}
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(self._stderr)
        self.process.errorOccurred.connect(self._failed)
        self.process.finished.connect(self._exited)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(90)
        self.timer.timeout.connect(self._render)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.setInterval(20000)
        self.timeout.timeout.connect(self._failed)
        self.binary = renderer_path()
        if os.environ.get("ZHIMU_GLASS_DISABLE") == "1":
            self.binary = None
        app = QApplication.instance()
        app.installEventFilter(self)
        app.aboutToQuit.connect(self.close)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Show, QEvent.Hide, QEvent.Resize, QEvent.Move,
                            QEvent.Wheel, QEvent.LayoutRequest, QEvent.PaletteChange):
            if obj is self.root or (isinstance(obj, QWidget) and obj in self.surfaces):
                self.schedule()
        return False

    def schedule(self):
        if self.binary and not self.failed:
            self.timer.start()

    def register(self, widget, rect, radius, kind):
        node = (tuple(round(v, 2) for v in (rect.x(), rect.y(), rect.width(), rect.height())),
                round(radius, 2), kind)
        if self.surfaces.get(widget) != node:
            self.surfaces[widget] = node
            self.schedule()

    def draw(self, widget, painter, rect, radius, kind="panel"):
        if not self.binary or self.failed or not self.root.isAncestorOf(widget):
            return False
        self.register(widget, rect, radius, kind)
        bounds, clip = clipped_bounds(widget, self.root, rect)
        signature = (*tuple(bounds.getRect()), *tuple(clip.getRect()), radius, kind)
        if self.frame.isNull() or self.frame_key != self._size_key() or self.frame_nodes.get(id(widget)) != signature:
            self.schedule_if_idle()
            return False
        point = self.root.mapFromGlobal(widget.mapToGlobal(QPoint()))
        painter.drawImage(QPointF(-point.x(), -point.y()), self.frame)
        return True

    def schedule_if_idle(self):
        if not self.timer.isActive() and self.pending is None:
            self.schedule()

    def _size_key(self):
        return (self.root.width(), self.root.height(), self.root.devicePixelRatioF(), isDarkTheme())

    def _nodes(self):
        items = []
        signatures = {}
        for widget, (coords, radius, kind) in list(self.surfaces.items()):
            if sip.isdeleted(widget) or not widget.isVisible() or not self.root.isAncestorOf(widget):
                continue
            bounds, clip = clipped_bounds(widget, self.root, QRectF(*coords))
            if bounds.intersected(clip).isEmpty():
                continue
            depth = 0
            parent = widget.parentWidget()
            while parent is not None and parent is not self.root:
                depth += 1
                parent = parent.parentWidget()
            identifier = id(widget)
            signatures[identifier] = (*tuple(bounds.getRect()), *tuple(clip.getRect()), radius, kind)
            items.append((depth, {"id": identifier, "x": bounds.x(), "y": bounds.y(),
                "w": bounds.width(), "h": bounds.height(), "radius": radius,
                "clip": list(clip.getRect()), "kind": kind}))
        items.sort(key=lambda item: item[0])
        return [item[1] for item in items], signatures

    def _render(self):
        if self.pending is not None or self.failed or not self.root.isVisible():
            return
        w, h, dpr, dark = self._size_key()
        if w <= 0 or h <= 0:
            return
        if max(round(w * dpr), round(h * dpr)) > 8192:
            self._failed("viewport exceeds renderer limits")
            return
        self.root._prepare_images()
        nodes, signatures = self._nodes()
        key = (self._size_key(), tuple((identifier, signature) for identifier, signature in signatures.items()))
        if key == self.last_key:
            return
        if self.process.state() == QProcess.NotRunning:
            self.process.start(str(self.binary), [])
        self.serial += 1
        image = self.root._wallpaper.scaled(round(w*dpr), round(h*dpr),
            Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGBA8888)
        count = image.byteCount()
        bits = image.constBits()
        bits.setsize(count)
        request = {"id": self.serial, "width": image.width(), "height": image.height(),
                   "dpr": dpr, "dark": dark, "background_bytes": count, "nodes": nodes}
        metadata = json.dumps(request, separators=(",", ":")).encode()
        self.pending = (self.serial, key, signatures, self._size_key())
        self.process.write(struct.pack("<I", len(metadata)) + metadata + bytes(bits))
        self.timeout.start()

    def _read(self):
        self.buffer.extend(bytes(self.process.readAllStandardOutput()))
        while True:
            if self.metadata is None:
                if len(self.buffer) < 4:
                    return
                length = struct.unpack_from("<I", self.buffer)[0]
                if length > 16384:
                    self._failed()
                    return
                if len(self.buffer) < length + 4:
                    return
                try:
                    self.metadata = json.loads(bytes(self.buffer[4:length+4]))
                    if not isinstance(self.metadata, dict):
                        raise ValueError("invalid response metadata")
                except (ValueError, UnicodeDecodeError):
                    self._failed()
                    return
                del self.buffer[:length+4]
            meta = self.metadata
            size = meta.get("bytes", -1)
            if (not isinstance(size, int) or not 0 <= size <= MAX_FRAME_BYTES
                    or not all(isinstance(meta.get(k), int) and 0 <= meta[k] <= 8192
                               for k in ("width", "height"))):
                self._failed()
                return
            if len(self.buffer) < size:
                return
            pixels = bytes(self.buffer[:size])
            del self.buffer[:size]
            self.metadata = None
            self.timeout.stop()
            pending, self.pending = self.pending, None
            if meta.get("error") or size != meta.get("width", 0) * meta.get("height", 0) * 4:
                self._failed(meta.get("error", "invalid frame"))
                return
            if pending and meta.get("id") == pending[0] and pending[3] == self._size_key():
                self.frame = QImage(pixels, meta["width"], meta["height"],
                                    meta["width"] * 4, QImage.Format_RGBA8888).copy()
                self.frame.setDevicePixelRatio(pending[3][2])
                self.last_key, self.frame_nodes, self.frame_key = pending[1:]
                self.frame_revision += 1
                self.diagnostics = meta
                ink_filter = getattr(QApplication.instance(), "_atrium_ink_filter", None)
                if ink_filter is not None:
                    ink_filter.timer.start(20)
                self.root.update()
                for widget in list(self.surfaces):
                    if not sip.isdeleted(widget) and widget.isVisible():
                        widget.update()
            self.schedule()

    def _stderr(self):
        message = bytes(self.process.readAllStandardError()).decode("utf-8", "replace").strip()
        if message:
            logger.debug("rust-glass: %s", message[-2000:])

    def _failed(self, reason=None, *args):
        if self.failed:
            return
        self.failed = True
        self.pending = None
        self.frame = QImage()
        self.frame_revision += 1
        self.timeout.stop()
        self.timer.stop()
        self.diagnostics = {"engine": "qt-fallback", "reason": str(reason or self.process.errorString())}
        logger.warning("GPU glass unavailable, using native material: %s", self.diagnostics["reason"])
        self.process.kill()
        if not sip.isdeleted(self.root):
            self.root.update()

    def _exited(self, *args):
        if not self.failed:
            self._failed("renderer exited")

    def close(self):
        self.failed = True
        self.timer.stop()
        self.timeout.stop()
        if self.process.state() != QProcess.NotRunning:
            self.process.closeWriteChannel()
            if not self.process.waitForFinished(200):
                self.process.kill()
                self.process.waitForFinished(200)

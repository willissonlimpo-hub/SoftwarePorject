"""Rendering boundary tests: clipping, failure recovery, theme changes and idle GPU."""
import json
import struct
import time

import pytest
from PyQt5.QtCore import QRectF
from PyQt5.QtGui import QImage
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget
from qfluentwidgets import Theme, setTheme

from videocaptioner.ui.common.rust_glass import clipped_bounds, renderer_path
from videocaptioner.ui.common.studio_theme import GlassBackdrop, GlassPanel, colors


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def scene(qapp):
    setTheme(Theme.LIGHT, save=False)
    root = GlassBackdrop()
    root.resize(460, 340)
    panel = GlassPanel(root)
    panel.setGeometry(24, 24, 400, 270)
    root.show()
    qapp.processEvents()
    yield root, panel, root._gpu_scene
    root._gpu_scene.close()
    root.hide()
    root.deleteLater()
    qapp.processEvents()
    setTheme(Theme.LIGHT, save=False)


def test_nested_clipping_uses_viewport_instead_of_control_bounds(qapp):
    root = QWidget()
    root.resize(600, 400)
    viewport = QWidget(root)
    viewport.setGeometry(50, 60, 300, 200)
    content = QWidget(viewport)
    content.setGeometry(0, -100, 300, 800)
    control = QWidget(content)
    control.setGeometry(10, 90, 200, 80)
    bounds, clip = clipped_bounds(control, root, QRectF(control.rect()))
    assert bounds == QRectF(60, 50, 200, 80)
    assert clip == QRectF(50, 60, 300, 200)
    assert bounds.intersected(clip) == QRectF(60, 60, 200, 70)
    root.deleteLater()


def test_hidden_and_scrolled_out_controls_are_excluded(scene):
    root, panel, engine = scene
    engine.register(panel, QRectF(panel.rect()), 28, "panel")
    assert id(panel) in engine._nodes()[1]
    panel.hide()
    assert id(panel) not in engine._nodes()[1]
    panel.show()
    panel.move(0, root.height() + 10)
    assert id(panel) not in engine._nodes()[1]


def test_initial_paint_and_gpu_failure_keep_native_panel_usable(scene):
    root, panel, engine = scene
    engine.timer.stop()
    engine._failed("test renderer unavailable")
    image = panel.grab().toImage()
    assert not image.isNull()
    assert engine.failed
    assert engine.diagnostics["engine"] == "qt-fallback"
    assert engine.pending is None
    assert not engine.timer.isActive()


class ResponseProcess:
    def __init__(self, chunks):
        self.chunks = iter(chunks)
        self.killed = False

    def readAllStandardOutput(self):
        return next(self.chunks)

    def kill(self):
        self.killed = True

    def errorString(self):
        return "test protocol"


@pytest.mark.parametrize("meta", [[], {"bytes": -1}, {"bytes": 4, "width": "bad", "height": 1}])
def test_malformed_response_falls_back_without_raising(scene, meta):
    root, panel, engine = scene
    engine.timer.stop()
    process = engine.process
    data = json.dumps(meta).encode()
    engine.process = ResponseProcess([struct.pack("<I", len(data)) + data])
    engine._read()
    assert engine.failed
    assert engine.process.killed
    engine.process = process


def test_fragmented_response_and_stale_resize_are_safe(scene):
    root, panel, engine = scene
    engine.timer.stop()
    process = engine.process
    frame = b"\x44\x55\x66\xff"
    meta = json.dumps({"id": 11, "width": 1, "height": 1, "bytes": 4}).encode()
    packet = struct.pack("<I", len(meta)) + meta + frame
    engine.process = ResponseProcess([packet[:2], packet[2:-2], packet[-2:]])
    engine.pending = (11, (), {}, (1, 1, 1.0, False))
    engine._read()
    assert engine.pending is not None
    engine._read()
    assert engine.pending is not None
    engine._read()
    assert engine.pending is None
    assert engine.frame.isNull()  # resized root must never display the old frame
    engine.process = process


def test_native_gpu_roundtrip_dpi_theme_and_no_idle_frames(scene):
    root, panel, engine = scene
    if renderer_path() is None or engine.binary is None:
        pytest.skip("build the optional native renderer to run GPU validation")

    def settle():
        deadline = time.monotonic() + 20
        engine.schedule()
        while time.monotonic() < deadline:
            QTest.qWait(30)
            if engine.failed:
                pytest.fail(str(engine.diagnostics))
            if not engine.frame.isNull() and engine.pending is None and not engine.timer.isActive():
                return
        pytest.fail("native renderer timed out")

    settle()
    assert engine.diagnostics["engine"] == "rust-glass/0.4.0"
    assert engine.diagnostics["adapter"]
    assert engine.frame.width() == round(root.width() * root.devicePixelRatioF())
    point = panel.geometry().center()
    dpr = root.devicePixelRatioF()
    light = engine.frame.pixelColor(round(point.x() * dpr), round(point.y() * dpr)).lightnessF()
    setTheme(Theme.DARK, save=False)
    root._prepare_images()
    panel.update()
    settle()
    dark = engine.frame.pixelColor(round(point.x() * dpr), round(point.y() * dpr)).lightnessF()
    assert light - dark > 0.25
    assert engine.frame.format() == QImage.Format_RGBA8888
    serial = engine.serial
    QTest.qWait(300)
    assert engine.serial == serial
    assert not engine.timer.isActive()


def test_accepted_frames_refresh_stationary_text_contrast_and_failure(scene):
    root, panel, engine = scene
    engine.timer.stop()
    original_process = engine.process
    serial = engine.serial
    revision = engine.frame_revision

    def deliver(value):
        key = engine._size_key()
        width, height = round(root.width() * key[2]), round(root.height() * key[2])
        pixels = bytes((value, value, value, 255)) * width * height
        metadata = json.dumps({"id": serial, "width": width, "height": height,
                               "bytes": len(pixels)}).encode()
        engine.pending = (serial, (), {}, key)
        engine.process = ResponseProcess([struct.pack("<I", len(metadata)) + metadata + pixels])
        engine._read()
        engine.timer.stop()
        return colors(panel)

    try:
        light = deliver(245)
        assert engine.frame_revision == revision + 1
        assert panel._atrium_dark_ink
        dark = deliver(20)
        assert engine.frame_revision == revision + 2
        assert engine.serial == serial
        assert not panel._atrium_dark_ink
        assert dark["text"] != light["text"]
        engine._failed("test fallback after accepted frame")
        assert engine.frame_revision == revision + 3
        assert colors(panel)["text"] == light["text"]
    finally:
        engine.process = original_process

import json
import os
import platform
import queue
import sys
import threading
import traceback
from contextlib import contextmanager

from PyQt5.QtCore import QObject, Qt, QTranslator, pyqtSignal
from PyQt5.QtWidgets import QApplication
from qfluentwidgets import FluentTranslator

from videocaptioner.config import APP_DISPLAY_NAME, TRANSLATIONS_PATH
from videocaptioner.core.utils.cache import disable_cache, enable_cache
from videocaptioner.core.utils.logger import setup_logger
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.studio_theme import initialize_fonts
from videocaptioner.ui.view.main_window import MainWindow

from .handlers import HANDLERS
from .protocol import PROTOCOL_VERSION, BridgeError, ProtocolWriter

_EOF = object()


class _StdinNotifier(QObject):
    notified = pyqtSignal()


class _MainThreadInvoker(QObject):
    invoke = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.invoke.connect(self._run, Qt.QueuedConnection)

    def _run(self, callback):
        try:
            callback()
        except Exception:
            traceback.print_exc(file=sys.stderr)


def _reject_json_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


class BridgeService:
    def __init__(self, writer: ProtocolWriter):
        self.writer = writer
        self.ready = False
        self.config_revision = 0
        self.app = None
        self.window = None
        self._queue = queue.Queue()
        self._notifier = None
        self._invoker = None
        self._pending_events = []
        self._draining = False
        self._executing = False
        self._shutdown_requested = False
        self._shutdown_done = False
        self._translator = None
        self._config_cache = {}
        self._config_event_source = "qt"
        self._config_events_suppressed = 0
        self._threads = set()
        self._preview_threads = set()
        self.preview_cache = {}
        self.preview_request_seq = 0
        self.aux_windows = {}
        self._aux_counters = {}
        self.aux_tracker = None
        self.workflow = {}
        self.subtitle_job = {}
        self.synthesis_job = {}
        self.shutdown_cleanup = None
        self.state = {
            "busy": False,
            "stage": "idle",
            "task_id": None,
            "source": None,
            "video_path": None,
            "subtitle_path": None,
            "subtitle_loaded": False,
            "subtitle_processing": False,
            "output_paths": [],
            "workflow_mode": "review",
            "batch_active": False,
        }
        try:
            workflow_mode = cfg.get(cfg.workflow_mode)
            if workflow_mode in ("review", "auto"):
                self.state["workflow_mode"] = workflow_mode
        except Exception:
            pass

    def state_snapshot(self) -> dict:
        try:
            workflow_mode = cfg.get(cfg.workflow_mode)
        except Exception:
            workflow_mode = self.state.get("workflow_mode", "review")
        if workflow_mode not in ("review", "auto"):
            workflow_mode = "review"
        self.state["workflow_mode"] = workflow_mode
        snapshot = dict(self.state)
        snapshot["output_paths"] = list(self.state.get("output_paths") or [])
        snapshot["workflow_mode"] = workflow_mode
        return snapshot

    def update_state(self, **changes) -> bool:
        changed = False
        for key, value in changes.items():
            if key == "output_paths":
                value = list(value or [])
            if self.state.get(key) != value:
                self.state[key] = value
                changed = True
        if changed:
            self.emit_event("state.changed", self.state_snapshot())
        return changed

    def toast(self, level: str, title: str, message: str, timeout_ms=None) -> None:
        if level not in ("info", "success", "warning", "error"):
            level = "info"
        data = {"level": level, "title": str(title), "message": str(message)}
        if timeout_ms is not None:
            data["timeout_ms"] = int(timeout_ms)
        self.emit_event("toast", data)

    def call_in_main(self, callback) -> None:
        invoker = self._invoker
        if invoker is None:
            callback()
        else:
            invoker.invoke.emit(callback)

    def next_config_revision(self) -> int:
        self.config_revision += 1
        return self.config_revision

    def refresh_config_cache(self) -> None:
        from .handlers_common import config_items, serialize_item

        self._config_cache = {
            key: serialize_item(item) for key, item in config_items().items()
        }

    @contextmanager
    def suppress_config_events(self):
        self._config_events_suppressed += 1
        try:
            yield
        finally:
            self._config_events_suppressed -= 1

    @contextmanager
    def config_source(self, source: str):
        previous = self._config_event_source
        self._config_event_source = source
        try:
            yield
        finally:
            self._config_event_source = previous

    def record_config_change(self, changed, values, source: str) -> int:
        from .handlers_common import is_secret_key

        revision = self.next_config_revision()
        event_changed = [key for key in changed if not is_secret_key(key)]
        event_values = {
            key: value for key, value in values.items() if key in event_changed
        }
        if event_changed:
            self.emit_event(
                "config.changed",
                {
                    "values": event_values,
                    "changed": event_changed,
                    "source": source,
                    "revision": revision,
                },
            )
        if "workflow_mode" in changed:
            self.emit_event("state.changed", self.state_snapshot())
        return revision

    def _on_config_item_changed(self, key: str) -> None:
        from .handlers_common import config_items, is_secret_key, serialize_item

        item = config_items().get(key)
        if item is None:
            return
        value = serialize_item(item)
        old = self._config_cache.get(key)
        if key in self._config_cache and old == value:
            return
        self._config_cache[key] = value
        if self._config_events_suppressed > 0:
            return
        if is_secret_key(key):
            return
        self.record_config_change(
            [key], {key: value}, self._config_event_source or "qt"
        )

    def emit_event(self, event: str, data: dict) -> None:
        if self._executing:
            self._pending_events.append((event, data))
        else:
            self.writer.event(event, data)

    def _flush_pending_events(self) -> None:
        pending = self._pending_events
        self._pending_events = []
        for event, data in pending:
            self.writer.event(event, data)

    def request_shutdown(self) -> None:
        self._shutdown_requested = True

    def _init_qt(self) -> None:
        lib_folder = "Lib" if platform.system() == "Windows" else "lib"
        plugin_path = os.path.join(
            sys.prefix, lib_folder, "site-packages", "PyQt5", "Qt5", "plugins"
        )
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = plugin_path

        logger = setup_logger("VideoCaptioner")

        def exception_hook(exctype, value, tb):
            logger.error("".join(traceback.format_exception(exctype, value, tb)))
            sys.__excepthook__(exctype, value, tb)

        sys.excepthook = exception_hook

        if cfg.get(cfg.cache_enabled):
            enable_cache()
        else:
            disable_cache()

        if cfg.get(cfg.dpiScale) == "Auto":
            QApplication.setHighDpiScaleFactorRoundingPolicy(
                Qt.HighDpiScaleFactorRoundingPolicy.PassThrough  # type: ignore
            )
            QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)  # type: ignore
        else:
            os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
            os.environ["QT_SCALE_FACTOR"] = str(cfg.get(cfg.dpiScale))
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)  # type: ignore

        app = QApplication(sys.argv)
        app.setApplicationDisplayName(APP_DISPLAY_NAME)
        app.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings, True)  # type: ignore
        app.setQuitOnLastWindowClosed(False)
        initialize_fonts()

        locale = cfg.get(cfg.language).value
        app.installTranslator(FluentTranslator(locale))
        my_translator = QTranslator()
        my_translator.load(
            str(TRANSLATIONS_PATH / f"VideoCaptioner_{locale.name()}.qm")
        )
        app.installTranslator(my_translator)
        self._translator = my_translator
        self.app = app
        self._invoker = _MainThreadInvoker()

        self.window = MainWindow()
        self.window.hide()

        from .handlers import install_service_hooks

        install_service_hooks(self)

    def start(self) -> None:
        self._init_qt()
        self._notifier = _StdinNotifier()
        self._notifier.notified.connect(self._on_notify, Qt.QueuedConnection)
        threading.Thread(
            target=self._stdin_loop, name="bridge-stdin", daemon=True
        ).start()

    def run(self) -> int:
        self.start()
        code = self.app.exec_()
        return int(code or 0)

    def _notify_main_thread(self) -> None:
        try:
            self._notifier.notified.emit()
        except Exception:
            traceback.print_exc(file=sys.stderr)

    def _stdin_loop(self) -> None:
        stream = getattr(sys.stdin, "buffer", sys.stdin)
        try:
            if stream is None:
                return
            while True:
                raw = stream.readline()
                if not raw:
                    break
                if isinstance(raw, str):
                    raw = raw.encode("utf-8")
                self._queue.put(raw)
                self._notify_main_thread()
        except Exception:
            traceback.print_exc(file=sys.stderr)
        finally:
            self._queue.put(_EOF)
            self._notify_main_thread()

    def _on_notify(self) -> None:
        self._drain()

    def _drain(self) -> None:
        if self._draining or self._executing or self._shutdown_done:
            return
        self._draining = True
        try:
            while not self._shutdown_done:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is _EOF:
                    self._shutdown()
                    break
                self._executing = True
                try:
                    self._handle_line(item)
                finally:
                    self._executing = False
                if self._shutdown_requested and not self._shutdown_done:
                    self._shutdown()
                    break
        finally:
            self._draining = False

    def _validate_request(self, obj: dict):
        req_id = obj.get("id") if isinstance(obj.get("id"), str) else None
        if "v" not in obj:
            raise BridgeError("BAD_REQUEST", "缺少协议版本字段 v")
        version = obj["v"]
        if type(version) is not int:
            raise BridgeError("BAD_REQUEST", "字段 v 必须是整数")
        if version != PROTOCOL_VERSION:
            raise BridgeError(
                "UNSUPPORTED_VERSION",
                "不支持的协议版本",
                {"supported": PROTOCOL_VERSION, "received": version},
            )
        if obj.get("type") != "req":
            raise BridgeError("BAD_REQUEST", "字段 type 必须为 req")
        if not isinstance(obj.get("id"), str):
            raise BridgeError("BAD_REQUEST", "字段 id 必须是字符串")
        method = obj.get("method")
        if not isinstance(method, str) or not method:
            raise BridgeError("BAD_REQUEST", "字段 method 必须是非空字符串")
        params = obj.get("params")
        if not isinstance(params, dict):
            raise BridgeError("BAD_REQUEST", "字段 params 必须是对象")
        return req_id, method, params

    def _handle_line(self, raw: bytes) -> None:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            print("[bridge] invalid UTF-8 request line", file=sys.stderr, flush=True)
            self.writer.error(None, "BAD_REQUEST", "请求不是合法的 UTF-8 文本")
            return

        text = text.rstrip("\r\n")
        if not text.strip():
            return

        try:
            obj = json.loads(text, parse_constant=_reject_json_constant)
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"[bridge] invalid JSON: {exc}", file=sys.stderr, flush=True)
            self.writer.error(None, "BAD_REQUEST", "请求不是合法的 JSON")
            return

        if not isinstance(obj, dict):
            self.writer.error(None, "BAD_REQUEST", "请求必须是 JSON 对象")
            return

        req_id = obj.get("id") if isinstance(obj.get("id"), str) else None
        try:
            req_id, method, params = self._validate_request(obj)
        except BridgeError as exc:
            self.writer.error(req_id, exc.code, exc.message, exc.details)
            return

        self._pending_events = []
        try:
            if method not in ("app.hello", "app.ping") and not self.ready:
                raise BridgeError("NOT_READY", "请先调用 app.hello 完成握手")
            handler = HANDLERS.get(method)
            if handler is None:
                raise BridgeError(
                    "UNKNOWN_METHOD", f"不支持的方法: {method}", {"method": method}
                )
            result = handler(self, params)
        except BridgeError as exc:
            self._pending_events = []
            self.writer.error(req_id, exc.code, exc.message, exc.details)
            return
        except Exception:
            self._pending_events = []
            traceback.print_exc(file=sys.stderr)
            self.writer.error(req_id, "INTERNAL", "内部错误")
            return

        self.writer.response(req_id, result if isinstance(result, dict) else {})
        self._flush_pending_events()

    def _shutdown(self) -> None:
        if self._shutdown_done:
            return
        self._shutdown_done = True
        try:
            if callable(self.shutdown_cleanup):
                self.shutdown_cleanup()
        except Exception:
            traceback.print_exc(file=sys.stderr)
        try:
            cfg.save()
        except Exception:
            traceback.print_exc(file=sys.stderr)
        try:
            if self.window is not None:
                self.window.hide()
                self.window.stop()
        except Exception:
            traceback.print_exc(file=sys.stderr)
        if self.app is not None:
            self.app.quit()


def run_service(writer: ProtocolWriter) -> int:
    try:
        return BridgeService(writer).run()
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return 1

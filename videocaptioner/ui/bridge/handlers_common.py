import os
import sys
import tempfile
import traceback
from enum import Enum
from pathlib import Path
from urllib.parse import urlparse

from PyQt5.QtCore import QEvent, QObject
from qfluentwidgets import ConfigItem, FolderValidator, OptionsValidator, RangeValidator

from videocaptioner.core.asr.asr_data import ASRData
from videocaptioner.core.entities import SupportedAudioFormats, SupportedVideoFormats
from videocaptioner.core.subtitle import get_subtitle_style
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import absolute_path

from .protocol import BridgeError

_config_items_cache = None


def config_items() -> dict:
    global _config_items_cache
    if _config_items_cache is None:
        items = {}
        for name in dir(type(cfg)):
            if name.startswith("__"):
                continue
            try:
                item = getattr(type(cfg), name)
            except Exception:
                continue
            if isinstance(item, ConfigItem):
                items[name] = item
        _config_items_cache = items
    return _config_items_cache


def json_value(value):
    if isinstance(value, Enum):
        return json_value(value.value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def serialize_item(item: ConfigItem):
    try:
        value = item.serialize()
    except Exception:
        value = item.value
    return json_value(value)


def is_secret_key(key: str) -> bool:
    lowered = key.lower()
    return any(
        part in lowered for part in ("api_key", "secret", "token", "password")
    )


def invalid_param(key: str, message: str):
    raise BridgeError("INVALID_PARAMS", message, {"key": key})


def values_match(expected, raw) -> bool:
    if isinstance(expected, bool) or isinstance(raw, bool):
        return type(expected) is type(raw) and expected == raw
    if isinstance(expected, (int, float)):
        return type(raw) in (int, float) and expected == raw
    if isinstance(expected, str):
        return isinstance(raw, str) and expected == raw
    return type(expected) is type(raw) and expected == raw


def expected_type_ok(expected, value) -> bool:
    if isinstance(expected, bool):
        return type(value) is bool
    if isinstance(expected, int):
        return type(value) is int
    if isinstance(expected, float):
        return type(value) in (int, float) and not isinstance(value, bool)
    if isinstance(expected, str):
        return isinstance(value, str)
    if isinstance(expected, os.PathLike):
        return isinstance(value, str)
    return True


def prepare_config_value(item: ConfigItem, raw, key: str):
    validator = item.validator

    if isinstance(validator, RangeValidator):
        if isinstance(raw, bool) or type(raw) not in (int, float):
            invalid_param(key, f"配置项 {key} 必须是数值")
        current = item.value
        if type(current) is int:
            if type(raw) is not int:
                invalid_param(key, f"配置项 {key} 必须是整数")
        else:
            raw = float(raw)
        try:
            internal = item.serializer.deserialize(raw)
        except Exception as exc:
            raise BridgeError(
                "INVALID_PARAMS", f"配置项 {key} 的值不合法", {"key": key}
            ) from exc
        if not validator.validate(internal):
            invalid_param(key, f"配置项 {key} 超出允许范围")
        return internal

    if isinstance(validator, OptionsValidator):
        options = validator.options
        matched = False
        for option in options:
            try:
                serialized = item.serializer.serialize(option)
            except Exception:
                serialized = option
            if values_match(serialized, raw):
                matched = True
                break
        if not matched:
            invalid_param(key, f"配置项 {key} 的值不在允许选项中")
        try:
            internal = item.serializer.deserialize(raw)
        except Exception as exc:
            raise BridgeError(
                "INVALID_PARAMS", f"配置项 {key} 的值不合法", {"key": key}
            ) from exc
        if not validator.validate(internal):
            invalid_param(key, f"配置项 {key} 的值不在允许选项中")
        return internal

    if isinstance(validator, FolderValidator):
        if not isinstance(raw, str) or not raw.strip():
            invalid_param(key, f"配置项 {key} 必须是非空路径字符串")
        return raw

    try:
        internal = item.serializer.deserialize(raw)
    except Exception as exc:
        raise BridgeError(
            "INVALID_PARAMS", f"配置项 {key} 的值不合法", {"key": key}
        ) from exc

    if not expected_type_ok(item.value, internal):
        invalid_param(key, f"配置项 {key} 的值类型不正确")
    if key == "workflow_mode" and internal not in ("review", "auto"):
        invalid_param(key, "workflow_mode 必须是 review 或 auto")
    if not validator.validate(internal):
        invalid_param(key, f"配置项 {key} 的值不合法")
    return internal


def require_str(params: dict, name: str, allow_empty: bool = False) -> str:
    value = params.get(name)
    if not isinstance(value, str):
        raise BridgeError("INVALID_PARAMS", f"{name} 必须是字符串")
    if not allow_empty and not value.strip():
        raise BridgeError("INVALID_PARAMS", f"{name} 不能为空")
    return value


def optional_str(params: dict, name: str, default=None):
    if name not in params or params[name] is None:
        return default
    value = params[name]
    if not isinstance(value, str):
        raise BridgeError("INVALID_PARAMS", f"{name} 必须是字符串")
    return value


def optional_bool(params: dict, name: str, default=False) -> bool:
    if name not in params or params[name] is None:
        return default
    value = params[name]
    if type(value) is not bool:
        raise BridgeError("INVALID_PARAMS", f"{name} 必须是布尔值")
    return value


def optional_int(params: dict, name: str, default=None, minimum=None):
    if name not in params or params[name] is None:
        return default
    value = params[name]
    if type(value) is not int:
        raise BridgeError("INVALID_PARAMS", f"{name} 必须是整数")
    if minimum is not None and value < minimum:
        raise BridgeError("INVALID_PARAMS", f"{name} 必须大于等于 {minimum}")
    return value


def require_list(params: dict, name: str, item_check=None) -> list:
    if name not in params:
        raise BridgeError("INVALID_PARAMS", f"缺少 {name} 参数")
    value = params[name]
    if not isinstance(value, list):
        raise BridgeError("INVALID_PARAMS", f"{name} 必须是数组")
    if item_check is not None:
        for item in value:
            if not item_check(item):
                raise BridgeError("INVALID_PARAMS", f"{name} 的元素类型不正确")
    return value


def is_url(source: str) -> bool:
    try:
        result = urlparse(source)
        return result.scheme in ("http", "https") and bool(result.netloc)
    except ValueError:
        return False


def is_audio_path(path: str) -> bool:
    lowered = str(path).lower()
    return lowered.endswith(tuple("." + f.value for f in SupportedAudioFormats))


def is_video_path(path: str) -> bool:
    lowered = str(path).lower()
    return lowered.endswith(tuple("." + f.value for f in SupportedVideoFormats))


def output_kind_for_path(path) -> str:
    lowered = str(path or "").lower()
    if lowered.endswith(tuple("." + f.value for f in SupportedVideoFormats)):
        return "video"
    if lowered.endswith((".srt", ".ass", ".vtt")):
        return "subtitle"
    return "other"


def connect_to_main(service, signal, callback):
    signal.connect(lambda *args: service.call_in_main(lambda: callback(*args)))


def subtitle_interface(service):
    return service.window.homeInterface.subtitle_optimization_interface


def segments_from_data(data: dict) -> list:
    segments = []
    for key, seg in (data or {}).items():
        segments.append(
            {
                "id": str(key),
                "start_ms": int(seg.get("start_time", 0)),
                "end_ms": int(seg.get("end_time", 0)),
                "original": seg.get("original_subtitle", ""),
                "translated": seg.get("translated_subtitle", ""),
            }
        )
    return segments


def model_segments(service) -> list:
    interface = subtitle_interface(service)
    return segments_from_data(getattr(interface.model, "_data", {}))


def load_subtitle_model(service, path: str, update_state: bool = True) -> str:
    if not isinstance(path, str) or not path.strip():
        raise BridgeError("INVALID_PARAMS", "path 必须是非空字符串")
    abs_path = absolute_path(path.strip().strip('"'))
    if not Path(abs_path).is_file():
        raise BridgeError("FILE_NOT_FOUND", f"字幕文件不存在: {abs_path}", {"path": abs_path})
    ext = Path(abs_path).suffix.lower().lstrip(".")
    if ext not in ("srt", "ass", "vtt", "json"):
        raise BridgeError("INVALID_PARAMS", f"不支持的字幕格式: {ext or '无扩展名'}")
    interface = subtitle_interface(service)
    try:
        interface.load_subtitle_file(abs_path)
    except FileNotFoundError as exc:
        raise BridgeError("FILE_NOT_FOUND", f"字幕文件不存在: {abs_path}") from exc
    except Exception as exc:
        raise BridgeError("INVALID_PARAMS", f"无法加载字幕文件: {exc}") from exc
    if update_state:
        service.update_state(
            task_id=None,
            subtitle_path=abs_path,
            subtitle_loaded=True,
            subtitle_processing=False,
            output_paths=[],
            stage="subtitle_ready",
            busy=False,
        )
    return abs_path


def build_temp_subtitle(service):
    interface = subtitle_interface(service)
    data = getattr(interface.model, "_data", None)
    if not data:
        return None
    try:
        asr_data = ASRData.from_json(data)
        style_str = get_subtitle_style(cfg.subtitle_style_name.value) or ""
        path = os.path.join(tempfile.gettempdir(), "VideoCaptioner_bridge_subtitle.ass")
        asr_data.save(path, layout=cfg.subtitle_layout.value, ass_style=style_str)
        return path
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return None


def refresh_video_subtitles(service):
    video_windows = [
        entry.get("widget")
        for entry in service.aux_windows.values()
        if entry.get("kind") == "video" and entry.get("widget") is not None
    ]
    if not video_windows:
        return
    path = build_temp_subtitle(service)
    if not path:
        return
    for widget in video_windows:
        try:
            widget.addSubtitle(path)
        except Exception:
            traceback.print_exc(file=sys.stderr)


class AuxWindowTracker(QObject):
    def __init__(self, service):
        super().__init__()
        self.service = service
        self._watched = {}

    def watch(self, widget, window_id, kind):
        self._watched[widget] = (window_id, kind)
        widget.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Close:
            info = self._watched.pop(obj, None)
            if info:
                window_id, kind = info
                entry = self.service.aux_windows.pop(window_id, None)
                if entry is not None:
                    name = entry.get("name") or ""
                    if not name:
                        try:
                            name = obj.windowTitle()
                        except Exception:
                            name = ""
                    data = {"window_id": window_id, "kind": kind}
                    if name:
                        data["name"] = name
                    self.service.emit_event("aux_window.closed", data)
                    try:
                        obj.deleteLater()
                    except Exception:
                        pass
        return False


def ensure_aux_tracker(service):
    tracker = getattr(service, "aux_tracker", None)
    if tracker is None:
        tracker = AuxWindowTracker(service)
        service.aux_tracker = tracker
    return tracker


def register_aux_window(service, kind: str, widget, name: str = "") -> str:
    counters = service._aux_counters
    counter = counters.get(kind, 0) + 1
    counters[kind] = counter
    window_id = f"{kind}-{counter}"
    service.aux_windows[window_id] = {
        "kind": kind,
        "widget": widget,
        "name": name or "",
    }
    ensure_aux_tracker(service).watch(widget, window_id, kind)
    return window_id


def find_aux_window(service, kind: str, window_id=None):
    for wid, entry in service.aux_windows.items():
        if entry.get("kind") != kind or entry.get("widget") is None:
            continue
        if window_id is None or window_id == wid:
            return wid, entry
    return None


def close_all_aux_windows(service):
    for entry in list(service.aux_windows.values()):
        widget = entry.get("widget")
        if widget is None:
            continue
        try:
            widget.close()
        except Exception:
            traceback.print_exc(file=sys.stderr)

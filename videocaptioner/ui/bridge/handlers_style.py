import json
import shutil
import sys
import tempfile
import traceback
from contextlib import nullcontext
from pathlib import Path

from PyQt5.QtGui import QFontDatabase

from videocaptioner.config import SUBTITLE_STYLE_PATH
from videocaptioner.core.entities import SubtitleRenderModeEnum
from videocaptioner.core.subtitle import get_builtin_fonts
from videocaptioner.core.subtitle.font_utils import import_font_file
from videocaptioner.core.subtitle.style_manager import (
    StyleMode,
    SubtitleStyle,
    style_id_from_filename,
)
from videocaptioner.core.subtitle.styles import RoundedBgStyle
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import absolute_path
from videocaptioner.ui.view.subtitle_style_interface import (
    DEFAULT_BG_LANDSCAPE,
    PERVIEW_TEXTS,
    AssPreviewThread,
    RoundedBgPreviewThread,
)

from .handlers_common import (
    connect_to_main,
    optional_str,
    prepare_config_value,
    require_list,
    require_str,
)
from .protocol import BridgeError

ROUNDED_CFG_FIELDS = {
    "font_name": "rounded_bg_font_name",
    "font_size": "rounded_bg_font_size",
    "text_color": "rounded_bg_text_color",
    "bg_color": "rounded_bg_color",
    "corner_radius": "rounded_bg_corner_radius",
    "padding_h": "rounded_bg_padding_h",
    "padding_v": "rounded_bg_padding_v",
    "margin_bottom": "rounded_bg_margin_bottom",
    "line_spacing": "rounded_bg_line_spacing",
    "letter_spacing": "rounded_bg_letter_spacing",
}


def _current_mode():
    value = cfg.subtitle_render_mode.value
    if isinstance(value, SubtitleRenderModeEnum):
        return "rounded" if value == SubtitleRenderModeEnum.ROUNDED_BG else "ass"
    text = getattr(value, "value", value)
    if text in ("rounded", "圆角背景") or text == SubtitleRenderModeEnum.ROUNDED_BG.value:
        return "rounded"
    return "ass"


def _mode_enum(mode):
    return (
        SubtitleRenderModeEnum.ROUNDED_BG
        if mode == "rounded"
        else SubtitleRenderModeEnum.ASS_STYLE
    )


def _prefix(mode):
    return "rounded-" if mode == "rounded" else "ass-"


def _resolve_style_file(name, mode):
    if not name or any(ch in name for ch in '/\\:*?"<>|'):
        return None
    prefixed = SUBTITLE_STYLE_PATH / f"{_prefix(mode)}{name}.json"
    if prefixed.is_file():
        return prefixed
    exact = SUBTITLE_STYLE_PATH / f"{name}.json"
    if exact.is_file():
        try:
            data = json.loads(exact.read_text(encoding="utf-8"))
            if data.get("mode", "ass") == mode:
                return exact
        except Exception:
            return None
    return None


def _default_style_data(mode, name="default"):
    style = SubtitleStyle(
        name=name,
        mode=StyleMode.ROUNDED if mode == "rounded" else StyleMode.ASS,
    )
    return style.to_json_dict()


def _read_style_data(name, mode):
    path = _resolve_style_file(name, mode)
    if path is None:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise BridgeError("INTERNAL", f"读取样式失败: {exc}") from exc
    if not isinstance(data, dict):
        raise BridgeError("INVALID_PARAMS", "样式文件格式不正确")
    data["name"] = data.get("name") or name
    data["mode"] = mode
    return data


def _normalize_style_data(data, name, mode):
    merged = dict(data)
    merged["name"] = name
    merged["mode"] = mode
    try:
        style = SubtitleStyle.from_json(merged)
    except Exception as exc:
        raise BridgeError("INVALID_PARAMS", f"样式字段不合法: {exc}") from exc
    style.name = name
    style.mode = StyleMode.ROUNDED if mode == "rounded" else StyleMode.ASS
    return style.to_json_dict()


def _validate_style_name(name):
    name = name.strip()
    if not name:
        raise BridgeError("INVALID_PARAMS", "样式名称不能为空")
    if name in (".", "..") or any(ch in name for ch in '/\\:*?"<>|'):
        raise BridgeError("INVALID_PARAMS", "样式名称包含非法字符")
    return name


def _resolve_style_name(service, explicit_name, mode):
    if explicit_name is not None:
        name = explicit_name.strip()
        if not name:
            raise BridgeError("INVALID_PARAMS", "name 不能为空")
        if _resolve_style_file(name, mode) is None and name != "default":
            raise BridgeError("NOT_FOUND", f"样式不存在: {name}", {"name": name})
        return name
    name = cfg.subtitle_style_name.value or "default"
    if _resolve_style_file(name, mode) is None and name != "default":
        return "default"
    return name


def handle_style_list(service, params):
    mode = _current_mode()
    styles = []
    if SUBTITLE_STYLE_PATH.exists():
        for path in sorted(SUBTITLE_STYLE_PATH.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if data.get("mode", "ass") != mode:
                continue
            style_id = style_id_from_filename(path.name)
            if style_id not in styles:
                styles.append(style_id)
    if "default" in styles:
        styles.remove("default")
    styles.insert(0, "default")
    current = cfg.subtitle_style_name.value or "default"
    if current not in styles:
        current = "default"
    return {"mode": mode, "current": current, "styles": styles}


def handle_style_get(service, params):
    name_param = optional_str(params, "name")
    mode = _current_mode()
    name = _resolve_style_name(service, name_param, mode)
    data = _read_style_data(name, mode)
    if data is None:
        if name != "default":
            raise BridgeError("NOT_FOUND", f"样式不存在: {name}", {"name": name})
        data = _default_style_data(mode, name)
    normalized = _normalize_style_data(data, name, mode)
    values = {
        key: value
        for key, value in normalized.items()
        if key not in ("name", "mode")
    }
    return {"name": name, "mode": mode, "values": values}


def handle_style_save(service, params):
    name = _validate_style_name(require_str(params, "name"))
    values = params.get("values")
    if not isinstance(values, dict):
        raise BridgeError("INVALID_PARAMS", "values 必须是对象")
    mode = optional_str(params, "mode")
    if mode is not None:
        if mode not in ("ass", "rounded"):
            raise BridgeError("INVALID_PARAMS", "mode 必须是 ass 或 rounded")
    else:
        value_mode = values.get("mode")
        mode = value_mode if value_mode in ("ass", "rounded") else _current_mode()

    existing = {}
    path = SUBTITLE_STYLE_PATH / f"{_prefix(mode)}{name}.json"
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}
    merged = dict(existing)
    merged.update(values)
    merged["name"] = name
    merged["mode"] = mode
    normalized = _normalize_style_data(merged, name, mode)

    prepared_cfg = {}
    if mode == "rounded":
        for key, attr in ROUNDED_CFG_FIELDS.items():
            if key in normalized:
                item = getattr(cfg, attr)
                prepared_cfg[attr] = prepare_config_value(item, normalized[key], attr)

    try:
        SUBTITLE_STYLE_PATH.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(normalized, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        raise BridgeError("INTERNAL", f"保存样式失败: {exc}") from exc

    context = (
        service.config_source("rust")
        if hasattr(service, "config_source")
        else nullcontext()
    )
    with context:
        cfg.set(cfg.subtitle_style_name, name, save=False)
        cfg.set(cfg.subtitle_render_mode, _mode_enum(mode), save=False)
        for attr, internal in prepared_cfg.items():
            cfg.set(getattr(cfg, attr), internal, save=False)
    try:
        cfg.save()
    except Exception:
        traceback.print_exc(file=sys.stderr)

    preview_pending = False
    try:
        _start_preview(service, name, mode)
        preview_pending = True
    except Exception:
        traceback.print_exc(file=sys.stderr)
    return {"name": name, "mode": mode, "preview_pending": preview_pending}


def handle_style_fonts(service, params):
    builtin_fonts = get_builtin_fonts()
    builtin_names = list(dict.fromkeys(face["name"] for face in builtin_fonts))
    for path in dict.fromkeys(face["path"] for face in builtin_fonts):
        QFontDatabase.addApplicationFont(path)
    families = QFontDatabase().families()
    system_fonts = [
        name
        for name in families
        if not name.startswith((".", "@")) and name not in builtin_names
    ]
    return {"fonts": builtin_names + sorted(system_fonts)}


def handle_style_import_fonts(service, params):
    paths = require_list(params, "paths", lambda item: isinstance(item, str))
    families = []
    errors = []
    for path in paths:
        try:
            faces = import_font_file(path)
            QFontDatabase.addApplicationFont(faces[0]["path"])
            families.extend(face["name"] for face in faces)
        except Exception as error:
            errors.append(Path(path).name + "：" + str(error))
    families = list(dict.fromkeys(families))
    return {"families": families, "errors": errors}


def handle_style_preview(service, params):
    name_param = optional_str(params, "name")
    preview_text = optional_str(params, "preview_text")
    background_path = optional_str(params, "background_path")
    mode = _current_mode()
    name = _resolve_style_name(service, name_param, mode)

    if preview_text is not None and not preview_text:
        preview_text = None
    background = None
    if background_path is not None:
        if not background_path.strip():
            raise BridgeError("INVALID_PARAMS", "background_path 不能为空")
        background = absolute_path(background_path.strip().strip('"'))
        if not Path(background).is_file():
            raise BridgeError("FILE_NOT_FOUND", f"背景图片不存在: {background}")

    request_id = _start_preview(service, name, mode, preview_text, background)
    return {"request_id": request_id, "style_name": name}


def _start_preview(service, name, mode, preview_text=None, background_path=None):
    data = _read_style_data(name, mode)
    if data is None:
        if name != "default":
            raise BridgeError("NOT_FOUND", f"样式不存在: {name}", {"name": name})
        data = _default_style_data(mode, name)
    style_obj = SubtitleStyle.from_json({**data, "name": name, "mode": mode})

    layout = cfg.subtitle_layout.value
    layout_text = layout.value if hasattr(layout, "value") else str(layout)
    if preview_text is not None:
        main_text, sub_text = preview_text, None
    else:
        main_text, sub_text = PERVIEW_TEXTS["长文本"]
        if layout_text == "译文在上":
            main_text, sub_text = sub_text, main_text
        elif layout_text == "仅译文":
            main_text, sub_text = sub_text, None
        elif layout_text == "仅原文":
            main_text, sub_text = main_text, None

    if background_path:
        bg_path = background_path
    else:
        user_bg = cfg.get(cfg.subtitle_preview_image)
        if user_bg and Path(user_bg).is_file():
            bg_path = str(user_bg)
        else:
            bg_path = str(DEFAULT_BG_LANDSCAPE["path"])

    if mode == "rounded":
        vals = style_obj.to_rounded_dict()
        rounded_style = RoundedBgStyle(
            font_name=str(vals.get("font_name", "")),
            font_size=int(vals.get("font_size", 52)),
            bg_color=str(vals.get("bg_color", "#191919C8")),
            text_color=str(vals.get("text_color", "#FFFFFF")),
            corner_radius=int(vals.get("corner_radius", 12)),
            padding_h=int(vals.get("padding_h", 28)),
            padding_v=int(vals.get("padding_v", 14)),
            margin_bottom=int(vals.get("margin_bottom", 60)),
            line_spacing=int(vals.get("line_spacing", 10)),
            letter_spacing=int(vals.get("letter_spacing", 0)),
        )
        thread = RoundedBgPreviewThread(
            preview_text=(main_text, sub_text),
            style=rounded_style,
            bg_image_path=str(bg_path),
        )
    else:
        thread = AssPreviewThread(
            preview_text=(main_text, sub_text),
            style_str=style_obj.to_ass_string(),
            bg_image_path=str(bg_path),
        )

    seq = int(getattr(service, "preview_request_seq", 0) or 0) + 1
    service.preview_request_seq = seq
    request_id = f"preview-{seq}"
    if not isinstance(getattr(service, "preview_cache", None), dict):
        service.preview_cache = {}
    cache_entry = {
        "request_id": request_id,
        "style_name": name,
        "mode": mode,
        "image_path": None,
    }
    service.preview_cache[request_id] = cache_entry

    def on_ready(path):
        try:
            source = Path(str(path))
            if not source.is_file():
                print(
                    f"[bridge] preview image not found: {path}",
                    file=sys.stderr,
                    flush=True,
                )
                return
            dest_dir = Path(tempfile.gettempdir()) / "VideoCaptioner_bridge_preview"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / f"{request_id}.png"
            if source.resolve() != dest.resolve():
                shutil.copyfile(source, dest)
            image_path = str(dest)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            return
        cache_entry["image_path"] = image_path
        service.emit_event(
            "preview.ready",
            {
                "request_id": request_id,
                "style_name": name,
                "mode": mode,
                "image_path": image_path,
            },
        )

    def on_finished():
        try:
            if cache_entry.get("image_path") is None:
                service.toast("error", "预览失败", "无法生成字幕样式预览")
            threads = getattr(service, "_preview_threads", None)
            if threads is not None:
                threads.discard(thread)
            thread.deleteLater()
        except Exception:
            traceback.print_exc(file=sys.stderr)

    connect_to_main(service, thread.previewReady, on_ready)
    connect_to_main(service, thread.finished, on_finished)
    if not isinstance(getattr(service, "_preview_threads", None), set):
        service._preview_threads = set()
    service._preview_threads.add(thread)
    thread.start()
    return request_id


HANDLERS = {
    "style.list": handle_style_list,
    "style.get": handle_style_get,
    "style.save": handle_style_save,
    "style.fonts": handle_style_fonts,
    "style.import_fonts": handle_style_import_fonts,
    "style.preview": handle_style_preview,
}

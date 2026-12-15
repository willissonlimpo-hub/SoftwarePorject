import os
import sys
import time
import traceback

from PyQt5.QtWidgets import QFileDialog

from videocaptioner.config import VERSION
from videocaptioner.ui.common.config import cfg

from .handlers_common import (
    config_items,
    optional_bool,
    optional_str,
    prepare_config_value,
    serialize_item,
)
from .protocol import PROTOCOL_VERSION, BridgeError

CAPABILITIES = [
    "config",
    "dialogs",
    "shell",
    "workflow",
    "subtitle",
    "style",
    "batch",
    "llm_logs",
    "video",
    "logs",
]


def handle_hello(service, params):
    result = {
        "protocol_version": PROTOCOL_VERSION,
        "app_version": VERSION,
        "platform": sys.platform,
        "capabilities": list(CAPABILITIES),
        "state": service.state_snapshot(),
    }
    service.ready = True
    return result


def handle_ping(service, params):
    nonce = params.get("nonce")
    if "nonce" in params and not isinstance(nonce, str):
        raise BridgeError("INVALID_PARAMS", "nonce 必须是字符串")
    result = {"pong": True, "time_ms": int(time.time() * 1000)}
    if "nonce" in params:
        result["nonce"] = nonce
    return result


def handle_state_get(service, params):
    return {"state": service.state_snapshot()}


def handle_config_get(service, params):
    items = config_items()
    if "keys" in params:
        keys = params["keys"]
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise BridgeError("INVALID_PARAMS", "keys 必须是字符串数组")
        for key in keys:
            if key not in items:
                raise BridgeError(
                    "INVALID_PARAMS", f"未知配置项: {key}", {"key": key}
                )
        selected_keys = keys
    else:
        selected_keys = list(items.keys())
    values = {key: serialize_item(items[key]) for key in selected_keys}
    return {"values": values, "revision": service.config_revision}


def handle_config_set(service, params):
    if "values" not in params:
        raise BridgeError("INVALID_PARAMS", "缺少 values 参数")
    values = params["values"]
    if not isinstance(values, dict):
        raise BridgeError("INVALID_PARAMS", "values 必须是对象")

    items = config_items()
    prepared = []
    for key, raw in values.items():
        if not isinstance(key, str) or key not in items:
            raise BridgeError(
                "INVALID_PARAMS", f"未知配置项: {key}", {"key": key}
            )
        item = items[key]
        internal = prepare_config_value(item, raw, key)
        prepared.append((key, item, internal))

    old_values = {key: serialize_item(item) for key, item, _ in prepared}
    with service.suppress_config_events():
        for key, item, internal in prepared:
            try:
                cfg.set(item, internal, save=False)
            except Exception as exc:
                raise BridgeError(
                    "INVALID_PARAMS", f"配置项 {key} 设置失败", {"key": key}
                ) from exc

    changed = []
    result_values = {}
    restart_required = False
    for key, item, _ in prepared:
        new_value = serialize_item(item)
        result_values[key] = new_value
        if new_value != old_values[key]:
            changed.append(key)
            if getattr(item, "restart", False):
                restart_required = True

    if changed:
        cfg.save()
        service.refresh_config_cache()
        revision = service.record_config_change(changed, result_values, "rust")
    else:
        revision = service.config_revision

    return {
        "values": result_values,
        "changed": changed,
        "revision": revision,
        "restart_required": restart_required,
    }


def handle_dialog_pick_file(service, params):
    title = optional_str(params, "title") or "选择文件"
    filters = optional_str(params, "filters") or ""
    initial_dir = optional_str(params, "initial_dir") or ""
    default_path = optional_str(params, "default_path") or ""
    multiple = optional_bool(params, "multiple")
    save = optional_bool(params, "save")

    start = default_path or initial_dir
    if initial_dir and default_path and not os.path.isabs(default_path):
        start = os.path.join(initial_dir, default_path)

    if save:
        path, _ = QFileDialog.getSaveFileName(None, title, start, filters)
        if path:
            return {"paths": [path], "cancelled": False}
        return {"paths": [], "cancelled": True}

    if multiple:
        paths, _ = QFileDialog.getOpenFileNames(None, title, start, filters)
        paths = list(paths)
        return {"paths": paths, "cancelled": not paths}

    path, _ = QFileDialog.getOpenFileName(None, title, start, filters)
    if path:
        return {"paths": [path], "cancelled": False}
    return {"paths": [], "cancelled": True}


def handle_shutdown(service, params):
    service.request_shutdown()
    return {"bye": True}


HANDLERS = {
    "app.hello": handle_hello,
    "app.ping": handle_ping,
    "state.get": handle_state_get,
    "config.get": handle_config_get,
    "config.set": handle_config_set,
    "dialog.pick_file": handle_dialog_pick_file,
    "app.shutdown": handle_shutdown,
}


def _merge_submodule_handlers():
    from . import (
        handlers_batch,
        handlers_config,
        handlers_logs,
        handlers_style,
        handlers_subtitle,
        handlers_video,
        handlers_workflow,
    )

    for module in (
        handlers_config,
        handlers_workflow,
        handlers_subtitle,
        handlers_style,
        handlers_batch,
        handlers_logs,
        handlers_video,
    ):
        HANDLERS.update(module.HANDLERS)


_merge_submodule_handlers()


def install_service_hooks(service):
    from .handlers_batch import install_batch_hooks
    from .handlers_common import close_all_aux_windows
    from .handlers_config import install_config_hooks

    install_config_hooks(service)
    install_batch_hooks(service)

    def cleanup():
        close_all_aux_windows(service)
        try:
            service.window.stop()
        except Exception:
            traceback.print_exc(file=sys.stderr)
        try:
            batch = service.window.batchProcessInterface
            batch.batch_thread.stop_all()
        except Exception:
            traceback.print_exc(file=sys.stderr)
        try:
            job = getattr(service, "subtitle_job", {}) or {}
            thread = job.get("thread")
            if thread is not None and thread.isRunning() and hasattr(thread, "stop"):
                job["cancelled"] = True
                thread.stop()
        except Exception:
            traceback.print_exc(file=sys.stderr)
        try:
            sub = service.window.homeInterface.subtitle_optimization_interface
            thread = getattr(sub, "subtitle_optimization_thread", None)
            if thread is not None and thread.isRunning() and hasattr(thread, "stop"):
                thread.stop()
        except Exception:
            traceback.print_exc(file=sys.stderr)

    service.shutdown_cleanup = cleanup

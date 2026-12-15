import sys
import traceback
from pathlib import Path

from PyQt5.QtCore import Qt

from videocaptioner.core.asr.asr_data import ASRData
from videocaptioner.core.llm.context import generate_task_id
from videocaptioner.core.subtitle import get_subtitle_style
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import absolute_path
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.subtitle_thread import RetranslateThread

from .handlers_common import (
    connect_to_main,
    load_subtitle_model,
    model_segments,
    optional_str,
    refresh_video_subtitles,
    require_list,
    require_str,
    subtitle_interface,
)
from .protocol import BridgeError

FORMATS = ("srt", "ass", "vtt", "json", "txt")


def _interface(service):
    return subtitle_interface(service)


def _subtitle_path(service):
    interface = _interface(service)
    return interface.subtitle_path or service.state.get("subtitle_path")


def _job_running(service):
    job = getattr(service, "subtitle_job", None) or {}
    thread = job.get("thread")
    return bool(thread is not None and thread.isRunning())


def _ensure_idle(service, message="已有字幕处理任务正在运行"):
    interface = _interface(service)
    if _job_running(service):
        raise BridgeError("BUSY", message)
    try:
        if interface._is_processing():
            raise BridgeError("BUSY", message)
    except BridgeError:
        raise
    except Exception:
        pass


def _segments_result(service):
    segments = model_segments(service)
    return {"segments": segments, "count": len(segments)}


def _require_ids(params):
    ids = require_list(params, "ids", lambda item: isinstance(item, str))
    if not ids:
        raise BridgeError("INVALID_PARAMS", "ids 不能为空")
    return ids


def _rows_for_ids(service, ids):
    keys = list(_interface(service).model._data.keys())
    rows = []
    seen = set()
    for sid in ids:
        if sid in seen:
            continue
        seen.add(sid)
        if sid not in keys:
            raise BridgeError("NOT_FOUND", f"字幕行不存在: {sid}", {"id": sid})
        rows.append(keys.index(sid))
    return sorted(rows)


def handle_subtitle_load(service, params):
    path = require_str(params, "path")
    _ensure_idle(service, "字幕处理中，无法加载新字幕")
    abs_path = load_subtitle_model(service, path)
    try:
        refresh_video_subtitles(service)
    except Exception:
        traceback.print_exc(file=sys.stderr)
    result = {
        "path": abs_path,
        "layout": cfg.subtitle_layout.value.value,
    }
    video_path = service.state.get("video_path")
    if video_path:
        result["video_path"] = video_path
    result.update(_segments_result(service))
    return result


def handle_subtitle_get(service, params):
    path = _subtitle_path(service)
    processing = bool(service.state.get("subtitle_processing")) or _interface(service)._is_processing()
    result = {
        "path": path,
        "processing": processing,
    }
    video_path = service.state.get("video_path")
    if video_path:
        result["video_path"] = video_path
    result.update(_segments_result(service))
    return result


def handle_subtitle_update(service, params):
    segments = params.get("segments")
    if not isinstance(segments, list):
        raise BridgeError("INVALID_PARAMS", "segments 必须是数组")
    if _interface(service)._is_processing():
        raise BridgeError("BUSY", "字幕处理中，无法编辑")
    model = _interface(service).model
    keys = list(model._data.keys())

    validated = []
    for raw in segments:
        if not isinstance(raw, dict):
            raise BridgeError("INVALID_PARAMS", "segments 的元素必须是对象")
        sid = raw.get("id")
        if not isinstance(sid, str):
            raise BridgeError("INVALID_PARAMS", "segment.id 必须是字符串")
        if sid not in keys:
            raise BridgeError("NOT_FOUND", f"字幕行不存在: {sid}", {"id": sid})
        row = keys.index(sid)
        seg = model._data[sid]
        patch = {}
        if "start_ms" in raw:
            value = raw["start_ms"]
            if type(value) is not int or value < 0:
                raise BridgeError("INVALID_PARAMS", "start_ms 必须是非负整数")
            patch["start_time"] = value
        if "end_ms" in raw:
            value = raw["end_ms"]
            if type(value) is not int or value < 0:
                raise BridgeError("INVALID_PARAMS", "end_ms 必须是非负整数")
            patch["end_time"] = value
        if "original" in raw:
            value = raw["original"]
            if not isinstance(value, str):
                raise BridgeError("INVALID_PARAMS", "original 必须是字符串")
            patch["original_subtitle"] = value
        if "translated" in raw:
            value = raw["translated"]
            if not isinstance(value, str):
                raise BridgeError("INVALID_PARAMS", "translated 必须是字符串")
            patch["translated_subtitle"] = value
        start = patch.get("start_time", seg.get("start_time", 0))
        end = patch.get("end_time", seg.get("end_time", 0))
        if end < start:
            raise BridgeError("INVALID_PARAMS", f"字幕行 {sid} 的结束时间早于开始时间")
        validated.append((sid, row, patch))

    changed = False
    for sid, row, patch in validated:
        seg = model._data[sid]
        time_changed = False
        if "start_time" in patch:
            seg["start_time"] = patch["start_time"]
            time_changed = True
        if "end_time" in patch:
            seg["end_time"] = patch["end_time"]
            time_changed = True
        if "original_subtitle" in patch:
            model.setData(model.index(row, 2), patch["original_subtitle"], Qt.EditRole)
            changed = True
        if "translated_subtitle" in patch:
            model.setData(model.index(row, 3), patch["translated_subtitle"], Qt.EditRole)
            changed = True
        if time_changed:
            model.dataChanged.emit(
                model.index(row, 0),
                model.index(row, 1),
                [Qt.DisplayRole, Qt.EditRole],
            )
            changed = True
        if patch:
            changed = True

    if changed or validated:
        try:
            refresh_video_subtitles(service)
        except Exception:
            traceback.print_exc(file=sys.stderr)
    return _segments_result(service)


def handle_subtitle_merge(service, params):
    ids = _require_ids(params)
    if len(set(ids)) < 2:
        raise BridgeError("INVALID_PARAMS", "至少需要选择 2 行字幕进行合并")
    _ensure_idle(service, "字幕处理中，无法合并")
    rows = _rows_for_ids(service, ids)
    if len(rows) < 2:
        raise BridgeError("INVALID_PARAMS", "至少需要选择 2 行字幕进行合并")
    _interface(service).merge_selected_rows(rows)
    try:
        refresh_video_subtitles(service)
    except Exception:
        traceback.print_exc(file=sys.stderr)
    return _segments_result(service)


def handle_subtitle_delete(service, params):
    ids = _require_ids(params)
    _ensure_idle(service, "字幕处理中，无法删除")
    rows = _rows_for_ids(service, ids)
    if not rows:
        raise BridgeError("INVALID_PARAMS", "ids 不能为空")
    _interface(service).delete_selected_rows(rows)
    try:
        refresh_video_subtitles(service)
    except Exception:
        traceback.print_exc(file=sys.stderr)
    return _segments_result(service)


def _register_job(service, job):
    service.subtitle_job = job
    service.update_state(
        subtitle_processing=True,
        busy=True,
        stage="subtitle_processing",
        task_id=job["task_id"],
    )


def _clear_job(service, job):
    if getattr(service, "subtitle_job", None) is job:
        service.subtitle_job = {}


def handle_subtitle_retranslate(service, params):
    ids = _require_ids(params)
    _ensure_idle(service)
    interface = _interface(service)
    if not interface.model._data:
        raise BridgeError("INVALID_PARAMS", "字幕数据为空")
    rows = _rows_for_ids(service, ids)
    keys = list(interface.model._data.keys())
    selected_data = {keys[row]: dict(interface.model._data[keys[row]]) for row in rows}

    subtitle_path = interface.subtitle_path or ""
    task = TaskFactory.create_subtitle_task(file_path=subtitle_path)
    config = task.subtitle_config
    if not config:
        raise BridgeError("INVALID_PARAMS", "翻译配置不可用")

    task_id = generate_task_id()
    file_name = Path(subtitle_path).name if subtitle_path else ""
    thread = RetranslateThread(selected_data, config, file_name)
    thread.task_id = task_id
    try:
        interface._retranslate_thread = thread
    except Exception:
        pass

    job = {
        "task_id": task_id,
        "thread": thread,
        "cancelled": False,
        "mode": "retranslate",
        "subtitle_path": subtitle_path,
    }

    def current():
        return job.get("cancelled") or getattr(service, "subtitle_job", None) is not job

    def on_progress(percent, message):
        if current():
            return
        data = {
            "task_id": task_id,
            "stage": "subtitle",
            "percent": max(0, min(100, int(percent))),
            "message": str(message),
        }
        if subtitle_path:
            data["file_path"] = subtitle_path
        service.emit_event("task.progress", data)

    def on_finished(result):
        if current():
            return
        try:
            interface.model.update_data(result)
        except Exception:
            traceback.print_exc(file=sys.stderr)
        updates = [
            {"id": str(key), "translated": str(value or "")}
            for key, value in (result or {}).items()
        ]
        service.emit_event(
            "subtitle.updated",
            {"task_id": task_id, "mode": "patch", "updates": updates},
        )
        try:
            refresh_video_subtitles(service)
        except Exception:
            traceback.print_exc(file=sys.stderr)
        data = {
            "task_id": task_id,
            "stage": "subtitle",
            "action": "retranslate",
            "outputs": [],
            "summary": "重新翻译完成",
        }
        if subtitle_path:
            data["file_path"] = subtitle_path
        service.emit_event("task.finished", data)
        service.update_state(
            subtitle_processing=False,
            busy=False,
            stage="subtitle_ready",
        )
        _clear_job(service, job)

    def on_error(message):
        if current():
            return
        data = {
            "task_id": task_id,
            "stage": "subtitle",
            "message": str(message),
        }
        if subtitle_path:
            data["file_path"] = subtitle_path
        service.emit_event("task.error", data)
        service.update_state(
            subtitle_processing=False,
            busy=False,
            stage="error",
        )
        _clear_job(service, job)

    _register_job(service, job)
    connect_to_main(service, thread.progress, on_progress)
    connect_to_main(service, thread.finished, on_finished)
    connect_to_main(service, thread.error, on_error)
    thread.start()
    return {"task_id": task_id}


def handle_subtitle_process(service, params):
    _ensure_idle(service)
    interface = _interface(service)
    if not interface.subtitle_path:
        raise BridgeError("INVALID_PARAMS", "请先加载字幕文件")
    if not interface.model._data:
        raise BridgeError("INVALID_PARAMS", "字幕数据为空")

    old_thread = getattr(interface, "subtitle_optimization_thread", None)
    interface.start_subtitle_optimization(True)
    thread = getattr(interface, "subtitle_optimization_thread", None)
    if thread is None or thread is old_thread:
        raise BridgeError("INTERNAL", "字幕处理任务启动失败")

    task = interface.task
    task_id = getattr(task, "task_id", None) or generate_task_id()
    subtitle_path = interface.subtitle_path or ""
    job = {
        "task_id": task_id,
        "thread": thread,
        "cancelled": False,
        "mode": "process",
        "subtitle_path": subtitle_path,
    }

    def current():
        return job.get("cancelled") or getattr(service, "subtitle_job", None) is not job

    def on_progress(percent, message):
        if current():
            return
        data = {
            "task_id": task_id,
            "stage": "subtitle",
            "percent": max(0, min(100, int(percent))),
            "message": str(message),
        }
        if subtitle_path:
            data["file_path"] = subtitle_path
        service.emit_event("task.progress", data)

    def on_update(patch):
        if current():
            return
        updates = [
            {"id": str(key), "translated": str(value or "")}
            for key, value in (patch or {}).items()
        ]
        if not updates:
            return
        service.emit_event(
            "subtitle.updated",
            {"task_id": task_id, "mode": "patch", "updates": updates},
        )
        try:
            refresh_video_subtitles(service)
        except Exception:
            traceback.print_exc(file=sys.stderr)

    def on_update_all(data):
        if current():
            return
        service.emit_event(
            "subtitle.updated",
            {
                "task_id": task_id,
                "mode": "replace",
                "segments": model_segments(service),
            },
        )
        try:
            refresh_video_subtitles(service)
        except Exception:
            traceback.print_exc(file=sys.stderr)

    def on_finished(video_path, output_path):
        if current():
            return
        service.emit_event(
            "subtitle.updated",
            {
                "task_id": task_id,
                "mode": "replace",
                "segments": model_segments(service),
            },
        )
        outputs = []
        if output_path:
            outputs.append({"kind": "subtitle", "path": output_path})
        data = {
            "task_id": task_id,
            "stage": "subtitle",
            "action": "subtitle",
            "outputs": outputs,
            "summary": "字幕处理完成",
        }
        file_path = video_path or output_path or subtitle_path
        if file_path:
            data["file_path"] = file_path
        service.emit_event("task.finished", data)
        new_subtitle_path = output_path or subtitle_path
        if output_path:
            interface.subtitle_path = output_path
            service.workflow["subtitle_path"] = output_path
        changes = {
            "subtitle_processing": False,
            "busy": False,
            "stage": "subtitle_ready",
        }
        if new_subtitle_path:
            changes["subtitle_path"] = new_subtitle_path
        if output_path:
            changes["output_paths"] = [output_path]
        service.update_state(**changes)
        _clear_job(service, job)

    def on_error(message):
        if current():
            return
        data = {
            "task_id": task_id,
            "stage": "subtitle",
            "message": str(message),
        }
        if subtitle_path:
            data["file_path"] = subtitle_path
        service.emit_event("task.error", data)
        service.update_state(
            subtitle_processing=False,
            busy=False,
            stage="error",
        )
        _clear_job(service, job)

    _register_job(service, job)
    connect_to_main(service, thread.progress, on_progress)
    connect_to_main(service, thread.update, on_update)
    connect_to_main(service, thread.update_all, on_update_all)
    connect_to_main(service, thread.finished, on_finished)
    connect_to_main(service, thread.error, on_error)
    return {"task_id": task_id}


def handle_subtitle_cancel(service, params):
    job = getattr(service, "subtitle_job", None) or {}
    thread = job.get("thread")
    if thread is None or not thread.isRunning():
        return {"cancelled": False}
    if not hasattr(thread, "stop"):
        return {"cancelled": False}
    task_id = job.get("task_id")
    job["cancelled"] = True
    try:
        interface = _interface(service)
        if (
            job.get("mode") == "process"
            and getattr(interface, "subtitle_optimization_thread", None) is thread
            and hasattr(interface, "cancel_optimization")
        ):
            interface.cancel_optimization()
        else:
            thread.stop()
    except Exception:
        traceback.print_exc(file=sys.stderr)
    service.subtitle_job = {}
    service.emit_event(
        "task.cancelled",
        {"task_id": task_id, "stage": "subtitle"},
    )
    service.update_state(
        subtitle_processing=False,
        busy=False,
        stage="cancelled",
    )
    return {"cancelled": True}


def handle_subtitle_save(service, params):
    path = require_str(params, "path").strip()
    fmt = optional_str(params, "format")
    if fmt is not None:
        fmt = fmt.strip().lower()
        if fmt not in FORMATS:
            raise BridgeError("INVALID_PARAMS", f"不支持的格式: {fmt}")
        if Path(path).suffix.lower() != f".{fmt}":
            path = str(Path(path).with_suffix(f".{fmt}"))
    else:
        fmt = Path(path).suffix.lower().lstrip(".")
        if fmt not in FORMATS:
            raise BridgeError("INVALID_PARAMS", f"不支持的字幕格式: {fmt or '无扩展名'}")

    interface = _interface(service)
    if not interface.model._data:
        raise BridgeError("INVALID_PARAMS", "当前没有字幕数据")
    abs_path = absolute_path(path)
    try:
        asr_data = ASRData.from_json(interface.model._data)
        layout = cfg.subtitle_layout.value
        if fmt == "ass":
            style_str = get_subtitle_style(cfg.subtitle_style_name.value)
            asr_data.to_ass(style_str, layout, abs_path)
        else:
            asr_data.save(abs_path, layout=layout)
    except Exception as exc:
        raise BridgeError("INTERNAL", f"保存字幕失败: {exc}") from exc
    return {"path": abs_path}


HANDLERS = {
    "subtitle.load": handle_subtitle_load,
    "subtitle.get": handle_subtitle_get,
    "subtitle.update": handle_subtitle_update,
    "subtitle.merge": handle_subtitle_merge,
    "subtitle.delete": handle_subtitle_delete,
    "subtitle.retranslate": handle_subtitle_retranslate,
    "subtitle.process": handle_subtitle_process,
    "subtitle.cancel": handle_subtitle_cancel,
    "subtitle.save": handle_subtitle_save,
}

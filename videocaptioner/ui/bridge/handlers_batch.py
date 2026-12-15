import os

from PyQt5.QtCore import Qt

from videocaptioner.core.entities import (
    BatchTaskStatus,
    BatchTaskType,
    SupportedSubtitleFormats,
    SupportedVideoFormats,
)
from videocaptioner.ui.common.file_paths import absolute_path
from videocaptioner.ui.components.OverwriteConfirmDialog import confirm_overwrite

from .handlers_common import connect_to_main, require_list, require_str
from .protocol import BridgeError

TASK_TYPE_BY_ASCII = {
    "transcribe": BatchTaskType.TRANSCRIBE,
    "subtitle": BatchTaskType.SUBTITLE,
    "trans_sub": BatchTaskType.TRANS_SUB,
    "full_process": BatchTaskType.FULL_PROCESS,
}
ASCII_BY_TASK_TYPE = {value: key for key, value in TASK_TYPE_BY_ASCII.items()}
STATUS_BY_ENUM = {
    BatchTaskStatus.WAITING: "waiting",
    BatchTaskStatus.RUNNING: "running",
    BatchTaskStatus.COMPLETED: "completed",
    BatchTaskStatus.FAILED: "failed",
}


def _interface(service):
    return service.window.batchProcessInterface


def _task_type_ascii(task_type):
    return ASCII_BY_TASK_TYPE.get(task_type, "full_process")


def _current_task_type_ascii(interface):
    try:
        task_type = BatchTaskType(interface.task_type_combo.currentText())
    except ValueError:
        return "full_process"
    return _task_type_ascii(task_type)


def _norm_path(value):
    if not value:
        return ""
    try:
        return os.path.normcase(absolute_path(value))
    except Exception:
        return os.path.normcase(str(value))


def _row_path(interface, row):
    item = interface.task_table.item(row, 0)
    return item.toolTip() if item is not None else None


def _row_status_text(interface, row):
    item = interface.task_table.item(row, 2)
    return item.text() if item is not None else ""


def _row_status_tooltip(interface, row):
    item = interface.task_table.item(row, 2)
    return item.toolTip() if item is not None else ""


def _row_progress(interface, row):
    widget = interface.task_table.cellWidget(row, 1)
    if widget is not None and hasattr(widget, "value"):
        try:
            return int(widget.value())
        except (TypeError, ValueError):
            return 0
    return 0


def _row_outputs(interface, row):
    item = interface.task_table.item(row, 4)
    if item is None:
        return []
    data = item.data(Qt.UserRole)
    if isinstance(data, list):
        return [str(path) for path in data if path]
    return []


def _find_row(interface, file_path):
    target = _norm_path(file_path)
    for row in range(interface.task_table.rowCount()):
        if _norm_path(_row_path(interface, row)) == target:
            return row
    return None


def _output_entries(paths):
    result = []
    seen = set()
    video_exts = tuple("." + fmt.value for fmt in SupportedVideoFormats)
    for raw in paths or []:
        if not raw:
            continue
        path = str(raw)
        key = os.path.normcase(path)
        if key in seen:
            continue
        seen.add(key)
        lowered = path.lower()
        name = os.path.basename(lowered)
        if lowered.endswith(video_exts):
            kind = "video"
        elif "_转录原文" in name:
            kind = "transcript"
        elif lowered.endswith((".srt", ".ass", ".vtt")):
            kind = "subtitle"
        else:
            kind = "other"
        result.append({"kind": kind, "path": path})
    return result


def _status_value(interface, row, batch_task):
    if batch_task is not None:
        return STATUS_BY_ENUM.get(batch_task.status, "waiting")
    text = _row_status_text(interface, row)
    if text in (str(BatchTaskStatus.WAITING), "排队中"):
        return "waiting"
    if text == str(BatchTaskStatus.RUNNING):
        return "running"
    if text == str(BatchTaskStatus.COMPLETED):
        return "completed"
    if text == str(BatchTaskStatus.FAILED):
        return "failed"
    if text in ("已取消", "取消"):
        return "cancelled"
    return "waiting"


def _task_snapshot(interface):
    tasks = []
    thread = interface.batch_thread
    task_type = _current_task_type_ascii(interface)
    for row in range(interface.task_table.rowCount()):
        file_path = _row_path(interface, row)
        if not file_path:
            continue
        batch_task = thread.current_tasks.get(file_path)
        status = _status_value(interface, row, batch_task)
        progress = _row_progress(interface, row)
        if status == "completed" and progress < 100:
            progress = 100
        item = {
            "file_path": file_path,
            "task_type": task_type,
            "status": status,
            "progress": progress,
        }
        if batch_task is not None and batch_task.error_message:
            item["error"] = batch_task.error_message
        elif status == "failed":
            tooltip = _row_status_tooltip(interface, row)
            if tooltip:
                item["error"] = tooltip
        paths = (
            list(batch_task.output_paths)
            if batch_task is not None and batch_task.output_paths
            else _row_outputs(interface, row)
        )
        if paths:
            item["outputs"] = _output_entries(paths)
        tasks.append(item)
    return tasks


def _compute_batch_active(interface):
    thread = interface.batch_thread
    for task in list(thread.current_tasks.values()):
        if task.status in (BatchTaskStatus.WAITING, BatchTaskStatus.RUNNING):
            return True
    for row in range(interface.task_table.rowCount()):
        file_path = _row_path(interface, row)
        if file_path in thread.current_tasks:
            continue
        text = _row_status_text(interface, row)
        if text in (str(BatchTaskStatus.WAITING), "排队中", str(BatchTaskStatus.RUNNING)):
            return True
    return False


def _sync_batch_state(service):
    interface = _interface(service)
    active = _compute_batch_active(interface)
    service.update_state(batch_active=active)
    return active


def _on_batch_progress(service, interface, file_path, progress, message):
    try:
        percent = max(0, min(100, int(progress)))
    except (TypeError, ValueError):
        percent = 0
    service.emit_event(
        "task.progress",
        {
            "task_id": None,
            "stage": "batch",
            "file_path": str(file_path),
            "percent": percent,
            "message": str(message or ""),
            "task_type": _current_task_type_ascii(interface),
        },
    )
    _sync_batch_state(service)


def _on_batch_completed(service, interface, file_path):
    file_path = str(file_path)
    batch_task = interface.batch_thread.current_tasks.get(file_path)
    paths = list(batch_task.output_paths) if batch_task is not None else []
    if not paths:
        row = _find_row(interface, file_path)
        if row is not None:
            paths = _row_outputs(interface, row)
    service.emit_event(
        "task.finished",
        {
            "task_id": None,
            "stage": "batch",
            "file_path": file_path,
            "action": "batch",
            "outputs": _output_entries(paths),
            "summary": "处理完成",
        },
    )
    active = _sync_batch_state(service)
    if not active:
        service.toast("success", "批量处理完成", "队列中的任务已处理完毕")


def _on_batch_error(service, interface, file_path, error):
    file_path = str(file_path)
    message = str(error or "处理失败")
    service.emit_event(
        "task.error",
        {
            "task_id": None,
            "stage": "batch",
            "file_path": file_path,
            "message": message,
        },
    )
    _sync_batch_state(service)
    service.toast(
        "error", "批量处理失败", f"{os.path.basename(file_path)}: {message}"
    )


def install_batch_hooks(service):
    if getattr(service, "_batch_hooks_installed", False):
        return None
    service._batch_hooks_installed = True
    window = getattr(service, "window", None)
    interface = getattr(window, "batchProcessInterface", None)
    if interface is None:
        return None
    thread = interface.batch_thread
    connect_to_main(
        service,
        thread.task_progress,
        lambda fp, progress, message: _on_batch_progress(
            service, interface, fp, progress, message
        ),
    )
    connect_to_main(
        service,
        thread.task_error,
        lambda fp, error: _on_batch_error(service, interface, fp, error),
    )
    connect_to_main(
        service,
        thread.task_completed,
        lambda fp: _on_batch_completed(service, interface, fp),
    )
    return None


def _parse_task_type(params):
    raw = params.get("task_type")
    if not isinstance(raw, str) or raw not in TASK_TYPE_BY_ASCII:
        raise BridgeError(
            "INVALID_PARAMS",
            "task_type 必须是 transcribe/subtitle/trans_sub/full_process",
        )
    return TASK_TYPE_BY_ASCII[raw]


def _expand_paths(paths):
    skipped = []
    expanded = []
    for raw in paths:
        path = raw.strip().strip('"')
        if not path:
            skipped.append({"path": raw, "reason": "路径为空"})
            continue
        if os.path.isdir(path):
            found = False
            for root, dirs, files in os.walk(path):
                depth = root.replace(path, "").count(os.sep)
                if depth >= 3:
                    dirs.clear()
                    continue
                for name in files:
                    expanded.append(os.path.join(root, name))
                    found = True
            if not found:
                skipped.append({"path": path, "reason": "目录中没有文件"})
        elif os.path.exists(path):
            expanded.append(path)
        else:
            skipped.append({"path": path, "reason": "文件不存在"})
    expanded.sort(key=lambda value: os.path.basename(value).lower())
    return expanded, skipped


def handle_add(service, params):
    paths = require_list(params, "paths", lambda value: isinstance(value, str))
    task_type = _parse_task_type(params)
    interface = _interface(service)
    expanded, skipped = _expand_paths(paths)
    if expanded and interface.task_table.rowCount() == 0:
        first = expanded[0].lower()
        if any(first.endswith("." + fmt.value) for fmt in SupportedSubtitleFormats):
            task_type = BatchTaskType.SUBTITLE
    valid = []
    for path in expanded:
        if interface.filter_files([path], task_type):
            valid.append(path)
        else:
            skipped.append({"path": path, "reason": "不支持的文件类型"})
    desired = str(task_type)
    if interface.task_type_combo.currentText() != desired:
        if interface._has_active_tasks():
            raise BridgeError("BUSY", "批处理运行中，无法切换任务类型")
        interface.task_type_combo.setCurrentText(desired)
        if interface.task_type_combo.currentText() != desired:
            raise BridgeError("INVALID_PARAMS", "当前队列包含不兼容的文件类型")
    existing = set()
    for row in range(interface.task_table.rowCount()):
        existing.add(_norm_path(_row_path(interface, row)))
    added = []
    for path in valid:
        actual = absolute_path(path)
        key = os.path.normcase(actual)
        if key in existing:
            skipped.append({"path": path, "reason": "任务已存在"})
            continue
        interface.add_task_to_table(path)
        added.append(actual)
        existing.add(key)
    _sync_batch_state(service)
    return {"added": added, "skipped": skipped, "tasks": _task_snapshot(interface)}


def handle_list(service, params):
    return {"tasks": _task_snapshot(_interface(service))}


def handle_remove(service, params):
    file_path = require_str(params, "file_path").strip().strip('"')
    interface = _interface(service)
    row = _find_row(interface, file_path)
    if row is None:
        return {"removed": False}
    actual = _row_path(interface, row)
    batch_task = interface.batch_thread.current_tasks.get(actual)
    if batch_task is not None and batch_task.status in (
        BatchTaskStatus.WAITING,
        BatchTaskStatus.RUNNING,
    ):
        return {"removed": False}
    if _row_status_text(interface, row) in (
        "排队中",
        str(BatchTaskStatus.RUNNING),
    ):
        return {"removed": False}
    interface.remove_task(actual)
    if batch_task is not None:
        interface.batch_thread.current_tasks.pop(actual, None)
    _sync_batch_state(service)
    return {"removed": True}


def handle_clear(service, params):
    interface = _interface(service)
    if interface._has_active_tasks():
        raise BridgeError("BUSY", "批处理运行中有活动任务，无法清空队列")
    interface.clear_tasks()
    _sync_batch_state(service)
    return {"cleared": True}


def handle_start(service, params):
    interface = _interface(service)
    paths_param = None
    if "paths" in params and params["paths"] is not None:
        paths_param = require_list(params, "paths", lambda value: isinstance(value, str))
    task_type = BatchTaskType(interface.task_type_combo.currentText())
    selected = []
    if paths_param is None:
        for row in range(interface.task_table.rowCount()):
            if _row_status_text(interface, row) == str(BatchTaskStatus.WAITING):
                path = _row_path(interface, row)
                if path:
                    selected.append(path)
    else:
        seen = set()
        for raw in paths_param:
            path = raw.strip().strip('"')
            if not path:
                continue
            row = _find_row(interface, path)
            if row is None or row in seen:
                continue
            if _row_status_text(interface, row) in (
                str(BatchTaskStatus.WAITING),
                str(BatchTaskStatus.FAILED),
            ):
                selected.append(_row_path(interface, row))
                seen.add(row)
    if not selected:
        return {"started": [], "cancelled": False}
    conflicts = interface._collect_output_conflicts(selected, task_type)
    if conflicts and not confirm_overwrite(interface, conflicts):
        return {"started": [], "cancelled": True}
    overwrite = bool(conflicts)
    started = []
    for source in selected:
        row = _find_row(interface, source)
        if row is None:
            continue
        if _row_status_text(interface, row) not in (
            str(BatchTaskStatus.WAITING),
            str(BatchTaskStatus.FAILED),
        ):
            continue
        interface._enqueue_task(source, task_type, overwrite_existing=overwrite)
        started.append(source)
    _sync_batch_state(service)
    return {"started": started, "cancelled": False}


def handle_cancel(service, params):
    file_path = require_str(params, "file_path").strip().strip('"')
    interface = _interface(service)
    row = _find_row(interface, file_path)
    if row is None:
        return {"cancelled": False}
    actual = _row_path(interface, row)
    thread = interface.batch_thread
    batch_task = thread.current_tasks.get(actual)
    if batch_task is not None:
        if not thread.stop_task(actual):
            return {"cancelled": False}
    elif _row_status_text(interface, row) != str(BatchTaskStatus.WAITING):
        return {"cancelled": False}
    interface.remove_task(actual)
    if batch_task is not None:
        thread.current_tasks.pop(actual, None)
    service.emit_event(
        "task.cancelled",
        {"task_id": None, "stage": "batch", "file_path": actual},
    )
    _sync_batch_state(service)
    return {"cancelled": True}


def handle_stop_all(service, params):
    interface = _interface(service)
    cancelled_paths = []
    for row in range(interface.task_table.rowCount()):
        text = _row_status_text(interface, row)
        if text in (
            str(BatchTaskStatus.WAITING),
            "排队中",
            str(BatchTaskStatus.RUNNING),
        ):
            path = _row_path(interface, row)
            if path:
                cancelled_paths.append(path)
    interface.batch_thread.stop_all()
    for path in cancelled_paths:
        row = _find_row(interface, path)
        if row is not None:
            interface.task_table.removeRow(row)
    interface.show_selected_locations()
    interface.update_controls()
    for path in cancelled_paths:
        service.emit_event(
            "task.cancelled",
            {"task_id": None, "stage": "batch", "file_path": path},
        )
    _sync_batch_state(service)
    return {"stopped": True}


HANDLERS = {
    "batch.add": handle_add,
    "batch.list": handle_list,
    "batch.remove": handle_remove,
    "batch.clear": handle_clear,
    "batch.start": handle_start,
    "batch.cancel": handle_cancel,
    "batch.stop_all": handle_stop_all,
}

import json

from videocaptioner.config import LLM_LOG_FILE
from videocaptioner.core.llm.log_metrics import (
    function_records,
    metrics,
    outcome,
    stage_name,
)

from .handlers_common import (
    find_aux_window,
    optional_int,
    optional_str,
    register_aux_window,
    require_str,
)
from .protocol import BridgeError

_STATUS_VALUES = {"success", "error", "running", "skipped", "incomplete"}


def _load_logs():
    logs = []
    try:
        with LLM_LOG_FILE.open(encoding="utf-8") as file:
            for line_no, line in enumerate(file, start=1):
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    item["_bridge_line"] = line_no
                    logs.append(item)
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise BridgeError("INTERNAL", f"读取日志失败: {exc}") from exc
    logs.sort(key=lambda item: item.get("time", ""), reverse=True)
    return logs


def _records(mode, logs):
    if mode == "operations":
        return function_records(logs)
    return [item for item in logs if item.get("kind") != "operation"]


def _entry_id(entry):
    if entry.get("kind") == "operation" and entry.get("operation_id"):
        return f"op-{entry['operation_id']}"
    line = entry.get("_bridge_line")
    if line is not None:
        return f"log-{line}"
    return f"entry-{entry.get('time', '')}"


def _strip_private(value):
    if isinstance(value, dict):
        return {
            key: _strip_private(item)
            for key, item in value.items()
            if not str(key).startswith("_")
        }
    if isinstance(value, list):
        return [_strip_private(item) for item in value]
    return value


def _entry_model(entry):
    model = entry.get("models")
    if not model:
        request = entry.get("request")
        if isinstance(request, dict):
            model = request.get("model")
    return str(model or "—")


def _entry_outcome(entry):
    try:
        return outcome(entry)
    except TypeError:
        return "error" if entry.get("error") else "success"


def _tokens(entry):
    data = metrics(entry)
    return {
        "input": data.get("input"),
        "output": data.get("output"),
        "total": data.get("total"),
        "cached": data.get("cached"),
        "reasoning": data.get("reasoning"),
    }


def _public_entry(entry):
    result = _strip_private(entry)
    result["id"] = _entry_id(entry)
    result["stage_name"] = stage_name(entry)
    result["model"] = _entry_model(entry)
    result["outcome"] = _entry_outcome(entry)
    result["duration_ms"] = entry.get("duration_ms")
    result["tokens"] = _tokens(entry)
    return result


def handle_llm_logs_query(service, params):
    mode = optional_str(params, "mode", "operations")
    if mode not in ("operations", "all"):
        raise BridgeError(
            "INVALID_PARAMS", 'mode 必须是 "operations" 或 "all"', {"mode": mode}
        )
    keyword = optional_str(params, "keyword", "") or ""
    stage = optional_str(params, "stage")
    status = optional_str(params, "status")
    if status not in (None, "") and status not in _STATUS_VALUES:
        raise BridgeError(
            "INVALID_PARAMS", "status 取值不合法", {"status": status}
        )
    page = optional_int(params, "page", 1, minimum=1)
    page_size = optional_int(params, "page_size", 50, minimum=1)

    logs = _load_logs()
    records = _records(mode, logs)

    text = keyword.strip().casefold()
    filtered = []
    for item in records:
        if stage and item.get("stage") != stage:
            continue
        if status and _entry_outcome(item) != status:
            continue
        if text:
            haystack = (
                stage_name(item) + json.dumps(item, ensure_ascii=False)
            ).casefold()
            if text not in haystack:
                continue
        filtered.append(item)

    total = len(filtered)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, pages)
    start = (page - 1) * page_size
    entries = [_public_entry(item) for item in filtered[start : start + page_size]]

    durations = [
        item["duration_ms"]
        for item in filtered
        if isinstance(item.get("duration_ms"), (int, float))
        and not isinstance(item.get("duration_ms"), bool)
    ]
    total_tokens = 0
    for item in filtered:
        if item.get("token_applicable") is False:
            continue
        value = metrics(item).get("total")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total_tokens += int(value)

    return {
        "entries": entries,
        "total": total,
        "page": page,
        "pages": pages,
        "summary": {
            "count": total,
            "duration_ms": int(sum(durations)),
            "total_tokens": total_tokens,
            "errors": sum(_entry_outcome(item) == "error" for item in filtered),
        },
    }


def handle_llm_logs_open_detail(service, params):
    entry_id = require_str(params, "id")
    logs = _load_logs()
    target = None
    for item in _records("operations", logs):
        if _entry_id(item) == entry_id:
            target = item
            break
    if target is None:
        for item in logs:
            if item.get("kind") != "operation" and _entry_id(item) == entry_id:
                target = item
                break
    if target is None:
        raise BridgeError(
            "NOT_FOUND", f"日志条目不存在: {entry_id}", {"id": entry_id}
        )

    from videocaptioner.ui.view.llm_logs_interface import LogDetailDialog

    dialog = LogDetailDialog(_strip_private(target), None)
    from videocaptioner.ui.common.studio_theme import polish_dialog

    polish_dialog(dialog)
    dialog.exec_()
    return {"opened": True}


def handle_llm_logs_clear(service, params):
    from qfluentwidgets import MessageBox

    from videocaptioner.ui.common.studio_theme import polish_dialog

    dialog = MessageBox("清空运行记录", "确定清空所有记录？此操作无法撤销。", None)
    polish_dialog(dialog)
    if not dialog.exec():
        return {"cleared": False}
    try:
        LLM_LOG_FILE.unlink(missing_ok=True)
    except OSError as exc:
        raise BridgeError("INTERNAL", f"清空失败: {exc}") from exc
    return {"cleared": True}


def handle_log_open_window(service, params):
    found = find_aux_window(service, "log")
    if found is not None:
        window_id, entry = found
        widget = entry["widget"]
        if widget.isMinimized():
            widget.showNormal()
        else:
            widget.show()
        widget.raise_()
        widget.activateWindow()
        return {"window_id": window_id, "opened": True}

    from videocaptioner.ui.view.log_window import LogWindow

    widget = LogWindow(None)
    window_id = register_aux_window(service, "log", widget, "日志查看器")
    widget.show()
    widget.raise_()
    widget.activateWindow()
    return {"window_id": window_id, "opened": True}


HANDLERS = {
    "llm_logs.query": handle_llm_logs_query,
    "llm_logs.open_detail": handle_llm_logs_open_detail,
    "llm_logs.clear": handle_llm_logs_clear,
    "log.open_window": handle_log_open_window,
}

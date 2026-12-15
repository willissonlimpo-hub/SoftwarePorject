"""Presentation metrics shared by logs UI and tests; legacy JSONL remains readable."""
STAGES = {"transcribe": "语音转录", "split": "字幕断句", "optimize": "字幕校正",
          "translate": "字幕翻译", "synthesis": "视频导出", "connection": "连接测试",
          "subtitle": "字幕处理"}


def stage_name(entry):
    return STAGES.get(entry.get("stage"), entry.get("stage") or "其他请求")


def usage(entry):
    response = entry.get("response")
    data = response.get("usage") if isinstance(response, dict) else {}
    data = data if isinstance(data, dict) else {}
    def number(key):
        value = data.get(key)
        return value if isinstance(value, (int, float)) and value >= 0 else None
    prompt, completion = number("prompt_tokens"), number("completion_tokens")
    total = number("total_tokens")
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    def detail(group, key):
        details = data.get(group)
        value = details.get(key) if isinstance(details, dict) else None
        return value if isinstance(value, (int, float)) and value >= 0 else None
    return {"input": prompt, "output": completion, "total": total,
            "cached": detail("prompt_tokens_details", "cached_tokens"),
            "reasoning": detail("completion_tokens_details", "reasoning_tokens")}


def outcome(entry):
    return entry.get("outcome") or ("error" if entry.get("error") or entry.get("status", 200) >= 400 else "success")


def aggregate_usage(requests):
    values = [usage(item) for item in requests]
    result = {}
    for key in ("input", "output", "total", "cached", "reasoning"):
        known = [value[key] for value in values if value[key] is not None]
        result[key] = sum(known) if known else None
    result["missing"] = sum(value["total"] is None for value in values)
    return result


def function_records(logs):
    requests = [item for item in logs if item.get("kind") != "operation"]
    operations = [dict(item) for item in logs if item.get("kind") == "operation"]
    by_operation = {}
    for item in requests:
        if item.get("operation_id"):
            by_operation.setdefault(item["operation_id"], []).append(item)
    completed_ids = {item.get("operation_id") for item in operations}
    for op_id, children in by_operation.items():
        if op_id not in completed_ids:
            first = min(children, key=lambda item: item.get("time", ""))
            operations.append({**first, "kind": "operation", "outcome": "incomplete",
                               "duration_ms": None, "response": {}, "request": {}})
    for item in operations:
        children = by_operation.get(item.get("operation_id"), [])
        item["children"] = children
        item["metrics"] = item.get("metrics") or aggregate_usage(children)
        item["request_count"] = item.get("request_count", len(children))
        item["failed_requests"] = item.get("failed_requests", sum(outcome(child) == "error" for child in children))
        item["models"] = item.get("models") or ", ".join(sorted({child.get("request", {}).get("model", "") for child in children} - {""}))
    # Historical requests cannot recover a whole function's wall time.
    operations.extend(item for item in requests if not item.get("operation_id"))
    return sorted(operations, key=lambda item: item.get("time", ""), reverse=True)


def metrics(entry):
    return entry.get("metrics") or usage(entry)


def token_text(entry, key):
    value = metrics(entry).get(key)
    if entry.get("token_applicable") is False:
        return "不适用"
    if value is None:
        if entry.get("kind") == "operation" and not entry.get("request_count"):
            return "无模型请求"
        return "未返回"
    suffix = "+" if metrics(entry).get("missing") else ""
    return f"{value:,}{suffix}"


def duration_text(value):
    if value is None:
        return "—"
    seconds = value / 1000
    if seconds < 1:
        return f"{value:,.0f} ms"
    if seconds < 60:
        return f"{seconds:.2f} s"
    return f"{int(seconds // 60)} 分 {seconds % 60:.1f} 秒"

"""Exact per-attempt HTTP records and end-to-end operation measurements."""
import json
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict
from urllib.parse import urlsplit, urlunsplit

import httpx

from videocaptioner.config import LOG_PATH
from videocaptioner.core.llm.context import TaskContext, _current_context, get_task_context
from videocaptioner.core.llm.log_metrics import outcome, usage

LLM_LOG_FILE = LOG_PATH / "llm_requests.jsonl"
MAX_LOG_SIZE = 10 * 1024 * 1024
_log_lock = threading.Lock()


def _rotate_if_needed():
    if LLM_LOG_FILE.exists() and LLM_LOG_FILE.stat().st_size >= MAX_LOG_SIZE:
        backup = LLM_LOG_FILE.with_suffix(".jsonl.old")
        backup.unlink(missing_ok=True)
        LLM_LOG_FILE.rename(backup)


def _write_log(entry: Dict[str, Any]) -> None:
    from videocaptioner.core.data.session import current_user, record_event
    if current_user():
        record_event(entry)
        return
    try:
        with _log_lock:
            LLM_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            _rotate_if_needed()
            with LLM_LOG_FILE.open("a", encoding="utf-8") as file:
                file.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass  # Logging must not interrupt subtitle processing.


def _identity(ctx):
    return {"task_id": ctx.task_id if ctx else "", "file_name": ctx.file_name if ctx else "",
            "stage": ctx.stage if ctx else "connection", "operation_id": ctx.operation_id if ctx else ""}


class _OperationUsage:
    """Keep full totals even when detailed JSONL requests rotate mid-function."""
    def __init__(self):
        self.lock = threading.Lock()
        self.totals = dict.fromkeys(("input", "output", "total", "cached", "reasoning"))
        self.count = self.failed = self.missing = 0
        self.models = set()

    def record(self, entry):
        values = usage(entry)
        with self.lock:
            self.count += 1
            self.failed += outcome(entry) == "error"
            self.missing += values["total"] is None
            model = entry.get("request", {}).get("model")
            if model:
                self.models.add(model)
            for key, value in values.items():
                if isinstance(value, (int, float)):
                    self.totals[key] = (self.totals[key] or 0) + value

    def snapshot(self):
        with self.lock:
            return {"metrics": {**self.totals, "missing": self.missing}, "request_count": self.count,
                    "failed_requests": self.failed, "models": ", ".join(sorted(self.models))}


@contextmanager
def measure_operation(stage, task_id=None, file_name=None, **details):
    """Wall time for a complete function; child requests carry its unique ID."""
    previous = get_task_context()
    operation_id = uuid.uuid4().hex
    tracker = _OperationUsage()
    ctx = TaskContext(task_id if task_id is not None else previous.task_id if previous else "",
                      file_name if file_name is not None else previous.file_name if previous else "",
                      stage, operation_id, tracker)
    token = _current_context.set(ctx)
    entry = {"kind": "operation", "time": datetime.now().isoformat(timespec="seconds"),
             **_identity(ctx), "outcome": "success", **details}
    from videocaptioner.core.data.session import current_user
    user = current_user()
    if user:
        try:
            user.operation_started(ctx.task_id, stage)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("任务状态更新失败")
    started = time.perf_counter()
    try:
        yield entry
    except BaseException as error:
        entry["error"] = str(error)
        raise
    finally:
        entry["duration_ms"] = round((time.perf_counter() - started) * 1000)
        entry["ended_at"] = datetime.now().isoformat(timespec="seconds")
        if entry.get("error"):
            entry["outcome"] = "error"
        entry.update(tracker.snapshot())
        _write_log(entry)
        _current_context.reset(token)


class _LoggedStream(httpx.SyncByteStream):
    def __init__(self, stream, finish):
        self.stream, self.finish = stream, finish
        self.parts = []
        self.done = False

    def _finish(self, error=None):
        if not self.done:
            self.done = True
            self.finish(b"".join(self.parts), error)

    def __iter__(self):
        try:
            for part in self.stream:
                self.parts.append(part)
                yield part
        except Exception as error:
            self._finish(str(error))
            raise
        else:
            self._finish()

    def close(self):
        try:
            self.stream.close()
        finally:
            self._finish("响应读取提前结束" if not self.done else None)


class LoggingHTTPClient(httpx.Client):
    def send(self, request, *, stream=False, **kwargs):
        if "/chat/completions" not in request.url.path:
            return super().send(request, stream=stream, **kwargs)
        ctx = get_task_context()
        try:
            body = json.loads(request.content)
        except (ValueError, UnicodeDecodeError):
            body = {}
        url = urlsplit(str(request.url))
        entry = {"kind": "request", "request_id": uuid.uuid4().hex,
                 "time": datetime.now().isoformat(timespec="seconds"), **_identity(ctx),
                 "url": urlunsplit((url.scheme, url.netloc.split("@")[-1], url.path, "", "")),
                 "request": body, "retry_index": request.headers.get("x-stainless-retry-count", "0")}
        started = time.perf_counter()
        finished = False

        def finish(data=b"", error=None):
            nonlocal finished
            if finished:
                return
            finished = True
            entry["duration_ms"] = round((time.perf_counter() - started) * 1000)
            entry["ended_at"] = datetime.now().isoformat(timespec="seconds")
            try:
                if entry.get("content_encoding") and data:
                    decoded = httpx.Response(200, headers={"content-encoding": entry["content_encoding"]}, content=data)
                    data = decoded.content
            except httpx.DecodingError as decode_error:
                error = error or str(decode_error)
                data = b""
            try:
                response_data = json.loads(data)
            except (ValueError, UnicodeDecodeError):
                response_data = {}
                # Streaming completion: retain the last usage and merge text deltas.
                text = []
                for line in data.splitlines():
                    if line.startswith(b"data: "):
                        try:
                            chunk = json.loads(line[6:])
                            if chunk.get("usage"):
                                response_data["usage"] = chunk["usage"]
                            for choice in chunk.get("choices", []):
                                text.append(choice.get("delta", {}).get("content") or "")
                        except (ValueError, AttributeError):
                            continue
                if text:
                    response_data["text"] = "".join(text)
            if not isinstance(response_data, dict):
                response_data = {"raw": response_data}
            entry["response"] = response_data
            entry["outcome"] = "error" if error or entry.get("status", 0) >= 400 else "success"
            if error:
                entry["error"] = error
            elif entry["outcome"] == "error":
                entry["error"] = str(response_data.get("error", "HTTP 请求失败"))
            if ctx and ctx.usage_tracker:
                ctx.usage_tracker.record(entry)
            _write_log(entry)

        try:
            response = super().send(request, stream=True, **kwargs)
            entry["status"] = response.status_code
            entry["content_encoding"] = response.headers.get("content-encoding", "")
            entry["server_request_id"] = response.headers.get("x-request-id", "")
            if response.is_stream_consumed:
                entry.pop("content_encoding", None)
                finish(response.content)
            else:
                response.stream = _LoggedStream(response.stream, finish)
            if not stream:
                response.read()
            return response
        except Exception as error:
            finish(error=str(error))
            raise


def create_logging_http_client() -> httpx.Client:
    return LoggingHTTPClient()

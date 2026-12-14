import gzip
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(Path(sys.prefix) / "Lib/site-packages/PyQt5/Qt5/plugins")

import httpx
import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from videocaptioner.core.llm import request_logger as logger
from videocaptioner.core.llm.context import (
    clear_task_context,
    get_task_context,
    set_task_context,
    submit_with_context,
)
from videocaptioner.core.llm.log_metrics import function_records, metrics, token_text


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def records(monkeypatch, tmp_path):
    log = tmp_path / "requests.jsonl"
    monkeypatch.setattr(logger, "LLM_LOG_FILE", log)
    clear_task_context()
    yield lambda: [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    clear_task_context()


def test_parallel_responses_keep_task_function_and_usage(records):
    barrier = threading.Barrier(2)
    def respond(request):
        name = json.loads(request.content)["model"]
        barrier.wait(timeout=3)
        if name == "slow":
            time.sleep(.03)
        return httpx.Response(200, json={"model": name, "usage": {"prompt_tokens": len(name), "completion_tokens": 2, "total_tokens": len(name) + 2}})
    with logger.LoggingHTTPClient(transport=httpx.MockTransport(respond)) as client, ThreadPoolExecutor(2) as pool:
        def run(name):
            set_task_context(name, name + ".srt", "translate")
            with logger.measure_operation("translate"):
                client.post("https://example.test/v1/chat/completions", json={"model": name})
        list(pool.map(run, ["slow", "fast"]))
    logs = records()
    assert len(logs) == 4
    for item in logs:
        if item["kind"] == "request":
            assert item["task_id"] == item["request"]["model"] == item["response"]["model"]
            assert item["operation_id"]
    functions = function_records(logs)
    assert len(functions) == 2
    assert all(item["request_count"] == 1 and metrics(item)["total"] == 6 for item in functions)


def test_worker_context_is_snapshotted_and_restored(records):
    with ThreadPoolExecutor(1) as pool:
        set_task_context("A", "a.srt", "translate")
        with logger.measure_operation("optimize"):
            future = submit_with_context(pool, get_task_context)
            assert future.result().stage == "optimize"
            assert future.result().operation_id == get_task_context().operation_id
        assert get_task_context().stage == "translate"
        assert pool.submit(get_task_context).result() is None


class SlowStream(httpx.SyncByteStream):
    def __init__(self, data, fail=False):
        self.data, self.fail = data, fail
    def __iter__(self):
        time.sleep(.04)
        yield self.data
        if self.fail:
            raise httpx.ReadError("body interrupted")


@pytest.mark.parametrize("compressed", [False, True])
def test_duration_includes_body_and_compression(records, compressed):
    data = json.dumps({"usage": {"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11}}).encode()
    if compressed:
        data = gzip.compress(data)
    def respond(request):
        return httpx.Response(200, headers={"content-encoding": "gzip"} if compressed else {}, stream=SlowStream(data))
    with logger.LoggingHTTPClient(transport=httpx.MockTransport(respond)) as client:
        assert client.post("https://example.test/chat/completions", json={"model": "test"}).json()["usage"]["total_tokens"] == 11
    assert records()[0]["duration_ms"] >= 35
    assert token_text(records()[0], "total") == "11"


@pytest.mark.parametrize("failure", ["http", "transport", "body"])
def test_failed_attempts_are_logged_once(records, failure):
    def respond(request):
        if failure == "transport":
            raise httpx.ConnectError("offline", request=request)
        if failure == "body":
            return httpx.Response(200, stream=SlowStream(b"{", fail=True))
        return httpx.Response(429, json={"error": {"message": "rate limit"}})
    with logger.LoggingHTTPClient(transport=httpx.MockTransport(respond)) as client:
        try:
            client.post("https://example.test/chat/completions?api_key=secret", headers={"authorization": "Bearer secret", "x-stainless-retry-count": "2"}, json={"model": "test"})
        except httpx.HTTPError:
            pass
    entries = records()
    assert len(entries) == 1 and entries[0]["outcome"] == "error"
    assert entries[0]["retry_index"] == "2"
    assert "secret" not in json.dumps(entries)
    assert token_text(entries[0], "total") == "未返回"


def test_stream_usage_and_early_close(records):
    payload = b'data: {"usage":{"prompt_tokens":1,"completion_tokens":2,"total_tokens":3}}\n\ndata: [DONE]\n'
    with logger.LoggingHTTPClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=SlowStream(payload)))) as client:
        with client.stream("POST", "https://example.test/chat/completions", json={"stream": True}) as response:
            list(response.iter_bytes())
        with client.stream("POST", "https://example.test/chat/completions", json={"stream": True}):
            pass
    entries = records()
    assert entries[0]["response"]["usage"]["total_tokens"] == 3
    assert entries[1]["outcome"] == "error"


def test_operation_failure_and_partial_usage_no_double_count(records):
    set_task_context("A", "course.srt", "translate")
    with pytest.raises(ValueError), logger.measure_operation("translate"):
        raise ValueError("missing translations")
    op = records()[0]
    assert op["outcome"] == "error" and op["error"] == "missing translations"
    # Simulate an old operation that did not persist independent totals.
    for key in ("metrics", "request_count", "failed_requests", "models"):
        op.pop(key, None)
    requests = [{"operation_id": op["operation_id"], "response": {"usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "prompt_tokens_details": {"cached_tokens": 8}, "completion_tokens_details": {"reasoning_tokens": 2}}}},
                {"operation_id": op["operation_id"], "status": 429, "response": {}}]
    rows = function_records([op, *requests])
    assert len(rows) == 1 and rows[0]["failed_requests"] == 1
    assert token_text(rows[0], "total") == "15+"
    assert metrics(rows[0])["cached"] == 8 and metrics(rows[0])["reasoning"] == 2
    assert token_text({"response": {"usage": {"prompt_tokens": 0, "completion_tokens": 0}}}, "total") == "0"
    assert token_text({"token_applicable": False}, "total") == "不适用"


def test_legacy_and_unfinished_operations():
    rows = function_records([{"stage": "translate", "time": "2026-12-15 10:00:00", "response": {}},
                             {"operation_id": "running", "stage": "split", "response": {}}])
    assert len(rows) == 2
    pending = next(item for item in rows if item.get("kind") == "operation")
    assert pending["outcome"] == "incomplete" and pending["duration_ms"] is None


def test_logs_filters_deletion_and_detail(qapp, monkeypatch, tmp_path):
    from videocaptioner.ui.view import llm_logs_interface as ui
    log = tmp_path / "requests.jsonl"
    logs = [{"time": "2026-12-15T10:00:00", "stage": "translate", "file_name": "课程.srt", "response": {"usage": {"total_tokens": 123}}, "status": 200},
            {"time": "2026-12-15T10:01:00", "stage": "optimize", "file_name": "其他.srt", "status": 500}]
    log.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in logs) + "\n{incomplete", encoding="utf-8")
    monkeypatch.setattr(ui, "LLM_LOG_FILE", log)
    monkeypatch.setattr(ui, "LOG_PATH", tmp_path)
    page = ui.LLMLogsInterface()
    assert page.table.rowCount() == 2
    page.search_edit.setText("课程")
    assert page.table.rowCount() == 1 and page.table.item(0, 8).text() == "123"
    page.search_edit.clear()
    page.status_combo.setCurrentIndex(2)
    assert page.table.rowCount() == 1 and page.table.item(0, 4).text() == "失败"
    detail = ui.LogDetailDialog(logs[1], page)
    detail.detail_mode.setCurrentIndex(2)
    assert '500' in detail.content_edit.toPlainText()
    detail.deleteLater()
    log.unlink()
    page._load_logs()
    assert page.table.rowCount() == 0 and not page.filtered_logs
    page.deleteLater()


def test_glass_checkbox_mouse_keyboard_and_disabled(qapp, monkeypatch):
    from qfluentwidgets import qconfig

    from videocaptioner.ui.common.config import cfg
    from videocaptioner.ui.components.option_controls import ConfigCheckBox
    monkeypatch.setattr(cfg, "save", lambda: None)
    monkeypatch.setattr(qconfig, "save", lambda: None)
    old = cfg.need_optimize.value
    check = ConfigCheckBox("字幕校正", cfg.need_optimize)
    check.resize(check.sizeHint())
    check.show()
    check.setFocus()
    QTest.keyClick(check, Qt.Key_Space)
    assert check.isChecked() != old and cfg.need_optimize.value == check.isChecked()
    QTest.mouseClick(check, Qt.LeftButton, pos=check.rect().topRight() + __import__("PyQt5.QtCore", fromlist=["QPoint"]).QPoint(-5, 15))
    assert check.isChecked() == old
    check.setEnabled(False)
    QTest.keyClick(check, Qt.Key_Space)
    assert check.isChecked() == old
    check.close()


def test_operation_totals_survive_request_rotation(records, monkeypatch):
    monkeypatch.setattr(logger, "MAX_LOG_SIZE", 1)
    with logger.measure_operation("translate"):
        with logger.LoggingHTTPClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}))) as client:
            for _ in range(3):
                client.post("https://example.test/chat/completions", json={"model": "test"})
    logs = records()
    assert len(logs) == 1 and logs[0]["kind"] == "operation"
    row = function_records(logs)[0]
    assert row["request_count"] == 3 and token_text(row, "total") == "45"


def test_actual_openai_sdk_retries_and_parses_response(records):
    from openai import OpenAI
    attempts = []
    def respond(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"retry-after-ms": "1"}, json={"error": {"message": "retry", "type": "rate_limit"}})
        return httpx.Response(200, json={"id": "test-response", "object": "chat.completion", "created": 1, "model": "test", "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "translated"}}], "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6}})
    with logger.measure_operation("translate"):
        with OpenAI(api_key="test", base_url="https://example.test/v1", max_retries=1, http_client=logger.LoggingHTTPClient(transport=httpx.MockTransport(respond))) as client:
            response = client.chat.completions.create(model="test", messages=[{"role": "user", "content": "test"}])
    assert response.choices[0].message.content == "translated"
    rows = function_records(records())
    assert len(rows) == 1 and rows[0]["request_count"] == 2 and rows[0]["failed_requests"] == 1
    assert token_text(rows[0], "total") == "6+"
    children = rows[0]["children"]
    assert [item["retry_index"] for item in children] == ["0", "1"]


def test_deleted_history_disconnects_pending_file_notifications(qapp, tmp_path, monkeypatch):
    from PyQt5 import sip
    from PyQt5.QtCore import QCoreApplication, QEvent
    from PyQt5.QtTest import QTest

    import videocaptioner.ui.view.llm_logs_interface as ui

    log = tmp_path / "requests.jsonl"
    log.write_text("", encoding="utf-8")
    monkeypatch.setattr(ui, "LLM_LOG_FILE", log)
    monkeypatch.setattr(ui, "LOG_PATH", tmp_path)
    page = ui.LLMLogsInterface()
    page._schedule_reload(str(log))
    page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert sip.isdeleted(page)
    log.write_text("{}\n", encoding="utf-8")
    QTest.qWait(220)

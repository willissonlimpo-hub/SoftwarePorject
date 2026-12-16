# ruff: noqa: E402  # Qt must be imported after selecting the isolated environment.
"""Run in a fresh process: python scripts/smoke_accounts.py (requires GUI dependencies)."""

import faulthandler
import json
import os
import sys
import tempfile
import traceback

faulthandler.enable()


def failhook(kind, value, tb):
    traceback.print_exception(kind, value, tb)
    sys.stderr.flush()
    os._exit(2)


sys.excepthook = failhook
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo))
os.chdir(repo)
data = Path(tempfile.mkdtemp(prefix="zhimu-user-ui-"))
os.environ["VIDEOCAPTIONER_DATA_HOME"] = str(data)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from scripts.account_test_service import start_service

http, store, api = start_service(
    Path(tempfile.mkdtemp(prefix="zhimu-service-")) / "accounts.sqlite3"
)
os.environ["ZHIMU_SERVER"] = api.url
os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(
    Path(sys.prefix) / "Lib/site-packages/PyQt5/Qt5/plugins"
)
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
from videocaptioner.ui.common.studio_theme import initialize_fonts

initialize_fonts()
from videocaptioner.ui.view.account_interface import LoginDialog

login = LoginDialog(api)
login.show()
QTest.qWait(300)
assert login.windowFlags() & Qt.FramelessWindowHint
QTest.keyClick(login.username, Qt.Key_Return)
assert login.error.isVisible() and login.worker is None
login.switch_button.click()
assert login.confirmation.isVisible() and not login.error.isVisible()
login.username.setText("界面测试")
login.password.setText("Test-password-2026")
login.confirmation.setText("Test-password-2026")
login.submit()
for _ in range(100):
    QTest.qWait(100)
    if login.user and not login.worker.isRunning():
        break
assert login.user, login.error.text()
assert not login.worker.isRunning()
code = login.receipt.text()
assert code
login.submit()
login.user.logout()
reset = LoginDialog(api)
reset.show()
reset.forgot_button.click()
reset.username.setText("界面测试")
reset.code.setText(code)
reset.password.setText("Test-reset-password")
reset.confirmation.setText("Test-reset-password")
reset.submit_button.click()
for _ in range(100):
    QTest.qWait(100)
    if reset.receipt.isVisible():
        break
assert reset.receipt.text() and reset.receipt.text() != code, reset.error.text()
reset.submit_button.click()
reset.user.logout()
login = LoginDialog(api)
login.show()
login.username.setText("界面测试")
login.password.setText("Test-reset-password")
QTest.keyClick(login.password, Qt.Key_Return)
for _ in range(100):
    QTest.qWait(100)
    if login.user and not login.worker.isRunning():
        break
assert login.user and not login.user.recovery_code
print("RECOVERY_LOGIN_OK", flush=True)
print("LOGIN_REGISTER_OK", flush=True)
from videocaptioner.core.data.session import activate

activate(login.user)
from videocaptioner.ui.view.main_window import MainWindow

window = MainWindow()
window.show()
QTest.qWait(1000)
assert window.isVisible()
assert window.stackedWidget.count() == 1
assert not window.has_active_tasks()
assert window.stackedWidget.count() == 1
assert not {"openai", "yt_dlp", "modelscope"}.intersection(sys.modules)
print("MAIN_WINDOW_OK", flush=True)
from videocaptioner.config import SETTINGS_PATH
from videocaptioner.ui.common.config import cfg

cfg.set(cfg.openai_api_key, "test-secret-do-not-store-in-plaintext")
raw = SETTINGS_PATH.read_text(encoding="utf-8")
assert "test-secret-do-not-store-in-plaintext" not in raw
assert "dpapi:v1:" in raw
assert cfg.openai_api_key.value == "test-secret-do-not-store-in-plaintext"
from videocaptioner.ui.common.credentials import CredentialSerializer

serialized = json.loads(raw)["LLM"]["OpenAI_API_Key"]
assert CredentialSerializer().deserialize(serialized) == "test-secret-do-not-store-in-plaintext"
print("ENCRYPTED_SETTINGS_OK", flush=True)
source = data / "原始字幕.srt"
source.write_text("1\n00:00:00,000 --> 00:00:01,000\n原始字幕\n\n", encoding="utf-8")
video_source = data / "示例视频.mp4"
video_source.write_bytes(b"smoke-test-video-placeholder")
editor = window.homeInterface.subtitle_optimization_interface
project_id = login.user.create_project(str(video_source))["id"]
editor.load_project(login.user.project(project_id), [], [str(source)])
editor.model._data["1"]["original_subtitle"] = "编辑并自动保存"
editor.model.layoutChanged.emit()
QTest.qWait(900)
assert (
    json.loads(login.user.versions(project_id)[0]["data"])["1"]["original_subtitle"]
    == "编辑并自动保存"
)
window.switchTo(window.projectsInterface)
QTest.qWait(400)
assert window.projectsInterface.table.rowCount() == 1
window.open_project(project_id)
QTest.qWait(300)
assert editor.model._data["1"]["original_subtitle"] == "编辑并自动保存"
print("PROJECT_DRAFT_REOPEN_OK", flush=True)
# Recover a database draft even after its original file has moved.
source.unlink()
window.open_project(project_id)
QTest.qWait(300)
assert Path(editor.subtitle_path).is_file()
print("MISSING_FILE_DRAFT_RECOVERY_OK", flush=True)
# Run the real subtitle worker with local-only options and verify database/log integration.
from videocaptioner.core.entities import SubtitleConfig, SubtitleTask
from videocaptioner.ui.thread.subtitle_thread import SubtitleThread

output_subtitle = data / "处理结果.srt"
worker_task = SubtitleTask(
    subtitle_path=editor.subtitle_path,
    output_path=str(output_subtitle),
    need_next_task=False,
    subtitle_config=SubtitleConfig(need_split=False, need_translate=False, need_optimize=False),
)
worker = SubtitleThread(worker_task)
worker.run()
assert output_subtitle.is_file()
assert any(
    e.get("stage") == "subtitle" and e.get("outcome") == "success" for e in login.user.events()
)
assert any(t["status"] == "success" for t in login.user.project(project_id)["tasks"])
window.llmLogsInterface._load_logs()
assert window.llmLogsInterface.all_logs
print("REAL_SUBTITLE_WORKER_DATABASE_OK", flush=True)
# Restore the same backup twice: merge must not duplicate versions or events.
backup = data / "个人备份.json"
login.user.backup(backup)
before = (len(login.user.versions(project_id)), len(login.user.events()))
login.user.restore(backup)
once = (len(login.user.versions(project_id)), len(login.user.events()))
login.user.restore(backup)
assert (len(login.user.versions(project_id)), len(login.user.events())) == once
print("RESTORE_IDEMPOTENT_OK", flush=True)

# Each navigation action must open the right page and reuse it on return.
for name, button, _, title in window.nav_items:
    button.click()
    QTest.qWait(100)
    assert window.stackedWidget.currentWidget() is getattr(window, name), title
    assert button.isChecked(), title
    assert window.page_title.text() == ("工作台" if name == "homeInterface" else title)
window.show_import()
assert window.stackedWidget.count() == len(window.nav_items)
print("ALL_NAVIGATION_OK", flush=True)
window.flush_user_data()
assert not list(data.rglob("*.sqlite3"))
assert not list(data.rglob("llm_requests.jsonl"))
assert login.user._token not in SETTINGS_PATH.read_text(encoding="utf-8")
assert "test-secret-do-not-store-in-plaintext" not in json.dumps(login.user.preferences())
window.close()
QTest.qWait(100)
print("ALL_USER_UI_CHECKS_PASSED", data, flush=True)

http.shutdown()
http.server_close()

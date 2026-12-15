# ruff: noqa: E402  # Qt must be imported after selecting the isolated environment.
"""Exercise the production entry point and logout relaunch without starting an orphan GUI."""

import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo))
os.chdir(repo)
data = Path(tempfile.mkdtemp(prefix="zhimu-account-entry-"))
os.environ["VIDEOCAPTIONER_DATA_HOME"] = str(data)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import atexit
import socket
import subprocess

from server.store import Database

service_dir = Path(tempfile.mkdtemp(prefix="zhimu-service-"))
store = Database(service_dir / "accounts.sqlite3")
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
os.environ["ZHIMU_SERVER"] = f"http://127.0.0.1:{port}"
service = subprocess.Popen(
    [sys.executable, "-m", "server"],
    env=dict(
        os.environ, ZHIMU_DATABASE=str(store.path), ZHIMU_HOST="127.0.0.1", ZHIMU_PORT=str(port)
    ),
)


def end_service():
    if service.poll() is None:
        service.terminate()
    service.wait(timeout=5)


atexit.register(end_service)
for _ in range(100):
    try:
        with socket.create_connection(("127.0.0.1", port), 0.1):
            break
    except OSError:
        time.sleep(0.05)
else:
    raise RuntimeError("服务启动超时")
from PyQt5 import QtWidgets
from PyQt5.QtCore import QLockFile, QTimer

OriginalApplication = QtWidgets.QApplication
state = {"submitted": False, "logged_out": False, "commands": [], "error": None}
started = time.monotonic()


def drive():
    try:
        if time.monotonic() - started > 35:
            raise AssertionError("Entry point smoke test timed out")
        for widget in OriginalApplication.topLevelWidgets():
            if (
                widget.__class__.__name__ == "LoginDialog"
                and widget.isVisible()
                and not state["submitted"]
            ):
                state["submitted"] = True
                widget.toggle_mode()
                widget.username.setText("启动流程测试")
                widget.password.setText("entry-password")
                widget.confirmation.setText("entry-password")
                widget.submit()
            if widget.__class__.__name__ == "LoginDialog" and widget.receipt.isVisible():
                widget.submit()
            if (
                widget.__class__.__name__ == "MainWindow"
                and widget.isVisible()
                and not state["logged_out"]
            ):
                from videocaptioner.core.data.session import current_user

                state["uid"] = current_user().user_id
                state["logged_out"] = True
                assert not widget.has_active_tasks()
                # Apply the mock only after real startup dependency probes have completed.
                state["patch"] = patch(
                    "subprocess.Popen",
                    side_effect=lambda command, **kwargs: state["commands"].append(command),
                )
                state["patch"].start()
                widget.logout()
    except BaseException as error:
        state["error"] = error
        OriginalApplication.instance().exit(2)


class DrivenApplication(OriginalApplication):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.driver = QTimer(self)
        self.driver.timeout.connect(drive)
        self.driver.start(100)


QtWidgets.QApplication = DrivenApplication
from videocaptioner.ui.main import main

try:
    main()
except SystemExit as error:
    assert error.code == 0, error.code
finally:
    if "patch" in state:
        state["patch"].stop()
if state["error"]:
    raise state["error"]
assert state["submitted"] and state["logged_out"]
assert state["commands"] == [[sys.executable, "-m", "videocaptioner.ui.main"]], state
from videocaptioner.core.data.session import current_user

assert current_user() is None
lock = QLockFile(str(data / "users" / state["uid"] / "session.lock"))
assert lock.tryLock(0), "Account lock was not released before relaunch"
lock.unlock()
with store.connect() as db:
    assert db.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0
assert not list(data.rglob("*.sqlite3"))
assert not list(data.rglob("settings.json"))
print("REAL_ENTRY_LOGIN_LOGOUT_RELAUNCH_OK", flush=True)

end_service()

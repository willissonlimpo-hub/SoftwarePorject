"""Exercise the production entry point and logout relaunch without starting an orphan GUI."""

import os
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch


def run():
    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo))
    os.chdir(repo)
    data = Path(tempfile.mkdtemp(prefix="zhimu-account-entry-"))
    os.environ["VIDEOCAPTIONER_DATA_HOME"] = str(data)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    service_dir = Path(tempfile.mkdtemp(prefix="zhimu-service-"))
    service_db = service_dir / "accounts.sqlite3"
    os.environ.pop("ZHIMU_SERVER", None)
    os.environ["ZHIMU_DATABASE"] = str(service_db)

    from PyQt5 import QtWidgets
    from PyQt5.QtCore import QLockFile, QTimer

    OriginalApplication = QtWidgets.QApplication
    state = {"submitted": False, "logged_out": False, "commands": [], "error": None}
    started = time.monotonic()

    def drive():
        try:
            modal = QtWidgets.QApplication.activeModalWidget()
            if isinstance(modal, QtWidgets.QMessageBox):
                raise AssertionError(modal.text())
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
    assert service_db.is_file()
    with closing(sqlite3.connect(service_db)) as db:
        assert db.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0
    assert not list(data.rglob("*.sqlite3"))
    assert not list(data.rglob("settings.json"))
    print("REAL_ENTRY_LOGIN_LOGOUT_RELAUNCH_OK", flush=True)


if __name__ == "__main__":
    run()

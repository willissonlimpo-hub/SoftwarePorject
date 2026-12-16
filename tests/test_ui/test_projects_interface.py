import os
import shutil
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from scripts.account_test_service import start_service
from videocaptioner import config
from videocaptioner.ui.view import account_interface


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    yield app


def make_video(path: Path, color: str):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg is required for project cover integration test")
    subprocess.run(
        [
            ffmpeg,
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=160x90:d=1",
            "-pix_fmt",
            "yuv420p",
            "-y",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def projects_context(tmp_path, qapp, monkeypatch):
    http, _store, api = start_service(tmp_path / "service" / "accounts.sqlite3")
    user = api.register("项目测试", "password-1", "password-1")
    monkeypatch.setattr(config, "GLOBAL_APPDATA_PATH", tmp_path / "data")
    monkeypatch.setattr(account_interface, "current_user", lambda: user)
    try:
        yield user, tmp_path
    finally:
        user.logout()
        http.shutdown()
        http.server_close()


def test_project_interface_shows_cover_and_separates_video_files(
    projects_context, monkeypatch
):
    user, tmp_path = projects_context
    source = tmp_path / "原视频.mp4"
    processed = tmp_path / "原视频_完成.mp4"
    make_video(source, "blue")
    shutil.copyfile(source, processed)
    project = user.create_project(str(source))
    user.add_output_video(project["id"], processed)
    opened = []

    class Desktop:
        @staticmethod
        def openUrl(url):
            opened.append(url.toLocalFile())
            return True

    monkeypatch.setattr(account_interface, "QDesktopServices", Desktop)
    interface = account_interface.ProjectsInterface()
    interface.show()
    interface.refresh()
    QTest.qWait(100)
    for _ in range(80):
        if not interface._cover_workers:
            break
        QTest.qWait(100)

    assert interface.table.columnCount() == 6
    assert interface.table.rowCount() == 1
    assert interface.table.horizontalHeaderItem(0).text() == "封面"
    assert interface.table.horizontalHeaderItem(2).text() == "原视频"
    assert interface.table.horizontalHeaderItem(3).text() == "完成视频"
    assert not interface.table.item(0, 0).icon().isNull()
    assert interface.table.item(0, 1).text() == "原视频"
    assert interface.table.item(0, 2).text() == "原视频.mp4"
    assert interface.table.item(0, 3).text() == "1 个"
    assert interface.source_file.text() == str(source)
    assert interface.outputs.count() == 1
    assert interface.outputs.currentData() == str(processed)

    requests = []
    interface.openRequested.connect(requests.append)
    interface.table.doubleClicked.emit(interface.table.model().index(0, 0))
    QTest.qWait(50)
    assert [Path(path) for path in opened] == [tmp_path]
    assert requests == []
    interface.open_project()
    assert requests == [project["id"]]

    interface._stop_cover_workers()
    interface.close()


def test_new_project_rejects_non_video_invalid_video_and_duplicates(
    projects_context, monkeypatch
):
    user, tmp_path = projects_context
    first_video = tmp_path / "first.mp4"
    second_video = tmp_path / "second.mp4"
    make_video(first_video, "red")
    make_video(second_video, "green")
    user.create_project(str(first_video))
    warnings = []
    monkeypatch.setattr(
        account_interface,
        "warn",
        lambda parent, title, text: warnings.append((title, text)),
    )
    interface = account_interface.ProjectsInterface()
    interface.show()
    interface.refresh()
    QTest.qWait(100)
    assert interface.table.rowCount() == 1

    subtitle = tmp_path / "subtitle.srt"
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nsubtitle\n", encoding="utf-8")
    monkeypatch.setattr(
        account_interface.QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(subtitle), ""),
    )
    interface.create_project()
    assert interface.table.rowCount() == 1
    assert "只能导入视频文件" in warnings[-1][1]

    fake_video = tmp_path / "fake.mp4"
    fake_video.write_bytes(b"not a video")
    monkeypatch.setattr(
        account_interface.QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(fake_video), ""),
    )
    interface.create_project()
    assert interface.table.rowCount() == 1
    assert "有效的视频" in warnings[-1][1]

    monkeypatch.setattr(
        account_interface.QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(second_video), ""),
    )
    interface.create_project()
    assert interface.table.rowCount() == 2

    monkeypatch.setattr(
        account_interface.QFileDialog,
        "getOpenFileName",
        lambda *args, **kwargs: (str(second_video), ""),
    )
    interface.create_project()
    assert interface.table.rowCount() == 2
    assert warnings[-1][0] == "项目已存在"

    interface._stop_cover_workers()
    interface.close()

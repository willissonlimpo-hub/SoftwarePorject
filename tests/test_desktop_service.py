"""Exercise real desktop service processes with isolated databases."""

import multiprocessing
import socket
from urllib.parse import urlsplit

import pytest

from videocaptioner.core.data.common import DataError
from videocaptioner.core.data.desktop import desktop_account_service


@pytest.fixture(autouse=True)
def local_db(tmp_path, monkeypatch):
    path = tmp_path / "智幕账户" / "accounts.sqlite3"
    monkeypatch.delenv("ZHIMU_SERVER", raising=False)
    monkeypatch.setenv("ZHIMU_DATABASE", str(path))
    return path


def test_desktop_first_run_restart_and_cleanup(local_db, monkeypatch):
    # Standalone deployment settings must not expose or obstruct a desktop service.
    monkeypatch.setenv("ZHIMU_HOST", "0.0.0.0")
    monkeypatch.setenv("ZHIMU_PORT", "invalid")
    with desktop_account_service() as api:
        assert urlsplit(api.url).hostname == "127.0.0.1"
        assert local_db.exists()
        first = api.register("同学甲", "test-password", "test-password")
        uid = first.user_id
        first.save_preferences({"Theme": {"Mode": "Dark"}})
        first.logout()
    assert not any(p.name == "ZhimuAccounts" for p in multiprocessing.active_children())
    with desktop_account_service() as restarted:
        user = restarted.authenticate("同学甲", "test-password")
        assert user.user_id == uid
        assert user.preferences()["Theme"]["Mode"] == "Dark"
        user.logout()


def test_closing_another_window_does_not_interrupt_login():
    with desktop_account_service() as first:
        with desktop_account_service() as second:
            assert second.url != first.url
            other = second.register("同学乙", "test-password", "test-password")
            other.logout()
        user = first.authenticate("同学乙", "test-password")
        assert user.profile()["username"] == "同学乙"
        user.logout()


def test_configured_service_is_reused_and_not_stopped(monkeypatch):
    with desktop_account_service() as running:
        monkeypatch.setenv("ZHIMU_SERVER", running.url)
        with desktop_account_service() as configured:
            assert configured.url == running.url
            user = configured.register("同学丁", "test-password", "test-password")
        assert user.profile()["username"] == "同学丁"
        user.logout()


def test_explicit_service_never_falls_back_to_local(local_db, monkeypatch):
    monkeypatch.setenv("ZHIMU_SERVER", "https://accounts.example.org")
    with desktop_account_service() as api:
        assert api.url == "https://accounts.example.org"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        monkeypatch.setenv("ZHIMU_SERVER", f"http://127.0.0.1:{sock.getsockname()[1]}")
        with desktop_account_service() as api, pytest.raises(DataError, match="无法连接"):
            api.authenticate("同学丙", "test-password")
    assert not local_db.exists()


def test_startup_error_does_not_open_a_different_database(local_db):
    local_db.parent.write_text("not a directory")
    with pytest.raises(DataError, match="无法启动本机账户服务"), desktop_account_service():
        pytest.fail("A failed service must not open the login window")
    assert not any(p.name == "ZhimuAccounts" for p in multiprocessing.active_children())

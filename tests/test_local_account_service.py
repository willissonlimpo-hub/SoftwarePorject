import socket

import pytest

from videocaptioner.core.data.client import AccountAPI
from videocaptioner.core.data.common import DataError
from videocaptioner.core.data.local_service import start_local_account_service


def register_and_login(service):
    api = AccountAPI(service.url)
    created = api.register("本地用户", "password-1", "password-1")
    created.logout()
    return api.authenticate("本地用户", "password-1")


def test_local_service_registers_and_authenticates_without_remote_config(tmp_path, monkeypatch):
    monkeypatch.delenv("ZHIMU_SERVER", raising=False)
    service = start_local_account_service(tmp_path / "accounts.sqlite3", port=0)
    try:
        user = register_and_login(service)
        assert user.profile()["username"] == "本地用户"
        user.logout()
    finally:
        service.stop()


def test_local_service_persists_accounts_across_restarts(tmp_path, monkeypatch):
    monkeypatch.delenv("ZHIMU_SERVER", raising=False)
    database = tmp_path / "accounts.sqlite3"
    first = start_local_account_service(database, port=0)
    try:
        user = register_and_login(first)
        user.logout()
    finally:
        first.stop()

    second = start_local_account_service(database, port=0)
    try:
        user = AccountAPI(second.url).authenticate("本地用户", "password-1")
        assert user.profile()["username"] == "本地用户"
        user.logout()
    finally:
        second.stop()


def test_local_service_prefers_configured_remote_server(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIMU_SERVER", "https://accounts.example.org")
    assert start_local_account_service(tmp_path / "accounts.sqlite3") is None


def test_local_service_uses_another_port_when_default_is_occupied(tmp_path, monkeypatch):
    monkeypatch.delenv("ZHIMU_SERVER", raising=False)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        port = occupied.getsockname()[1]
        service = start_local_account_service(
            tmp_path / "accounts.sqlite3", port=port
        )
        try:
            assert service.url != f"http://127.0.0.1:{port}"
            user = register_and_login(service)
            user.logout()
        finally:
            service.stop()


def test_stopped_local_service_is_unreachable(tmp_path, monkeypatch):
    monkeypatch.delenv("ZHIMU_SERVER", raising=False)
    service = start_local_account_service(tmp_path / "accounts.sqlite3", port=0)
    api = AccountAPI(service.url)
    service.stop()
    with pytest.raises(DataError, match="无法连接"):
        api.register("本地用户", "password-1", "password-1")

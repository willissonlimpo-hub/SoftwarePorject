"""Desktop adapter. No database driver, local identity store or offline authentication."""

import hashlib
import json
import os
import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import requests

from .common import DataError, SessionExpired, clean_settings


class AccountAPI:
    def __init__(self, url=None):
        self.url = (url or os.getenv("ZHIMU_SERVER", "http://127.0.0.1:8765")).rstrip("/")
        parts = urlsplit(self.url)
        local = parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost", "::1"}
        if (
            not (local or parts.scheme == "https")
            or not parts.hostname
            or parts.username
            or parts.query
            or parts.fragment
            or "\\" in self.url
        ):
            raise DataError("请配置 HTTPS 服务地址，仅本机调试支持 HTTP。")

    def request(self, action, args, token=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            with requests.Session() as http:
                http.trust_env = False
                response = http.post(
                    f"{self.url}/api/v1/{action}",
                    json=args,
                    headers=headers,
                    allow_redirects=False,
                    timeout=(3, 30 if action in {"backup", "restore"} else 8),
                )
            if response.is_redirect or response.status_code >= 500:
                raise DataError("账户服务不可用，请稍后重试。")
            if response.status_code == 401:
                raise SessionExpired("登录已失效，请重新登录。")
            payload = response.json()
            if response.status_code != 200:
                raise DataError(payload.get("error", "请求失败。"))
            return payload["result"]
        except DataError:
            raise
        except requests.RequestException as error:
            raise DataError("无法连接账户服务，请检查网络和服务地址。") from error
        except (TypeError, KeyError, ValueError, AttributeError) as error:
            raise DataError("账户服务返回的数据格式错误。") from error

    def register(self, username, password, confirmation):
        return Account(self, self.request("register", [username, password, confirmation]))

    def authenticate(self, username, password):
        return Account(self, self.request("login", [username, password]))

    def reset_password(self, username, code, password, confirmation):
        return Account(
            self, self.request("reset_password", [username, code, password, confirmation])
        )


class Account:
    def __init__(self, api, credentials):
        self.api = api
        self.user_id = credentials["user_id"]
        if not re.fullmatch("[0-9a-f]{32}", self.user_id):
            raise DataError("服务端返回的账户标识无效。")
        self._token = credentials["token"]
        self.recovery_code = credentials.get("recovery_code")
        self.expired = False

    def _call(self, action, *args):
        token = self._token
        if not token:
            raise SessionExpired("请重新登录。")
        try:
            return self.api.request(action, args, token)
        except SessionExpired:
            if self._token == token:
                self.expired = True
                self._token = None
            raise

    def logout(self):
        try:
            if self._token:
                self._call("logout")
        except SessionExpired:
            pass
        finally:
            self._token = None
            self.recovery_code = None

    def change_password(self, old, new, confirmation):
        self._token = self._call("change_password", old, new, confirmation)["token"]
        self.expired = False

    def profile(self):
        return self._call("profile")

    def update_profile(self, name):
        self._call("update_profile", name)

    def preferences(self):
        return self._call("preferences")

    def save_preferences(self, data):
        self._call("save_preferences", clean_settings(data))

    def patch_preferences(self, changes):
        self._call("patch_preferences", clean_settings(changes))

    def projects(self, search=""):
        return self._call("projects", search)

    def create_project(self, source, name=None):
        return self._call("create_project", str(Path(source).expanduser().resolve()), name)

    def project(self, project_id):
        return self._call("project", project_id)

    def ensure_project(self, source, name=None):
        return self._call("ensure_project", str(Path(source).expanduser().resolve()), name)

    def resolve_project(self, source):
        return self._call("resolve_project", str(Path(source).resolve()))

    def rename_project(self, project_id, name):
        self._call("rename_project", project_id, name)

    def delete_project(self, project_id):
        self._call("delete_project", project_id)

    def add_file(self, project_id, path, kind):
        if project_id and path:
            self._call("add_file", project_id, str(Path(path).resolve()), kind)

    def add_output_video(self, project_id, path):
        return self._call(
            "add_output_video", project_id, str(Path(path).expanduser().resolve())
        )

    def register_task(self, task_key, stage, source, parameters=None, project_id=None):
        return self._call(
            "register_task",
            task_key,
            stage,
            str(Path(source).resolve()),
            clean_settings(parameters),
            project_id,
        )

    def operation_started(self, task_key, stage):
        self._call("operation_started", task_key, stage)

    def record_event(self, entry):
        paths = entry.get("output_paths") or [entry.get("output_path")]
        outputs = [str(Path(p).resolve()) for p in paths if p and Path(p).is_file()]
        self._call("record_event", clean_settings(entry), outputs)

    def events(self):
        return self._call("events")

    def clear_events(self):
        self._call("clear_events")

    def versions(self, project_id):
        return self._call("versions", project_id)

    def save_draft(self, project_id, data):
        self._call("save_draft", project_id, data)

    def backup(self, path):
        payload = self._call("backup")
        # Atomic replacement avoids leaving a truncated backup on failure.
        destination = Path(path)
        temporary = destination.with_name(destination.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)

    def restore(self, path):
        if Path(path).stat().st_size > 100 * 1024 * 1024:
            raise DataError("备份文件超过 100 MB。")
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except ValueError as error:
            raise DataError("备份文件格式错误。") from error
        return self._call("restore", payload)

    def import_logs(self, path):
        count = 0
        with Path(path).open(encoding="utf-8") as file:
            for line in file:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict):
                    if not (entry.get("request_id") or entry.get("operation_id")):
                        entry["request_id"] = hashlib.sha256(line.encode()).hexdigest()
                    self._call("record_event", clean_settings(entry), [])
                    count += 1
        return count

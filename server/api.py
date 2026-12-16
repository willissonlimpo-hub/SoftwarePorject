"""JSON API. Only public account actions are reachable without a service session."""

import json
import logging
import sqlite3
from http import HTTPStatus

from videocaptioner.core.data.common import DataError, SessionExpired

from .store import UserData

MAX_BODY = 100 * 1024 * 1024
PUBLIC = {"register", "login", "reset_password"}
# Use positional arguments only. No client-provided owner or internal kwargs.
ACTIONS = {
    "profile": UserData.profile,
    "update_profile": UserData.update_profile,
    "change_password": UserData.change_password,
    "preferences": UserData.preferences,
    "patch_preferences": UserData.patch_preferences,
    "save_preferences": UserData.save_preferences,
    "projects": UserData.projects,
    "create_project": UserData.create_project,
    "project": UserData.project,
    "ensure_project": UserData.ensure_project,
    "resolve_project": UserData.resolve_project,
    "rename_project": UserData.rename_project,
    "delete_project": UserData.delete_project,
    "add_file": UserData.add_file,
    "add_output_video": UserData.add_output_video,
    "register_task": UserData.register_task,
    "operation_started": UserData.operation_started,
    "record_event": UserData.record_event,
    "events": UserData.events,
    "clear_events": UserData.clear_events,
    "versions": UserData.versions,
    "save_draft": UserData.save_draft,
    "backup": UserData.backup,
    "restore": UserData.restore,
}


def dispatch(db, env):
    path = env["PATH_INFO"]
    if env["REQUEST_METHOD"] != "POST" or not path.startswith("/api/v1/"):
        return 404, {"error": "接口不存在。"}
    action = path.removeprefix("/api/v1/")
    if action not in PUBLIC:
        header = env.get("HTTP_AUTHORIZATION", "")
        if not header.startswith("Bearer ") or len(header) > 256:
            raise SessionExpired("请先登录。")
        token = header[7:]
        user = db.identify(token)
    size = int(env.get("CONTENT_LENGTH") or 0)
    if not 0 < size <= (MAX_BODY if action in {"restore", "save_draft"} else 1024 * 1024):
        return 413, {"error": "请求大小超出限制。"}
    if env.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
        return 415, {"error": "需要 JSON 请求。"}
    args = json.loads(env["wsgi.input"].read(size), parse_constant=reject_constant)
    if not isinstance(args, list):
        raise DataError("请求格式错误。")
    if action in PUBLIC:
        if not all(isinstance(v, str) and len(v) <= 128 for v in args):
            raise DataError("账户参数格式错误。")
        method = {
            "login": db.authenticate,
            "register": db.register,
            "reset_password": db.reset_password,
        }[action]
        result = method(*args)
    elif action == "logout":
        result = db.logout(token)
    elif action in ACTIONS:
        result = ACTIONS[action](user, *args)
    else:
        return 404, {"error": "接口不存在。"}
    return 200, {"result": result}


def reject_constant(value):
    raise ValueError("Invalid JSON number")


def application(db):
    def api(env, start_response):
        try:
            status, data = dispatch(db, env)
        except SessionExpired as error:
            status, data = 401, {"error": str(error)}
        except DataError as error:
            status, data = 400, {"error": str(error)}
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OverflowError,
            RecursionError,
            sqlite3.IntegrityError,
            sqlite3.ProgrammingError,
        ):
            status, data = 400, {"error": "请求参数错误。"}
        except Exception:
            logging.exception("Account service failure")
            status, data = 500, {"error": "服务器内部错误，请稍后重试。"}
        body = json.dumps(data, ensure_ascii=False).encode()
        start_response(
            f"{status} {HTTPStatus(status).phrase}",
            [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Cache-Control", "no-store"),
                ("Content-Length", str(len(body))),
            ],
        )
        return [body]

    return api

"""SQLite persistence. Every business query is scoped to an authenticated user."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import ntpath
import secrets
import sqlite3
import time
import unicodedata
import uuid
from contextlib import contextmanager
from pathlib import Path

from videocaptioner.core.data.common import DataError, SessionExpired, clean_settings
from videocaptioner.core.utils.video_files import is_video_file_path


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def source_key(path):
    return ntpath.normcase(path) if ntpath.splitdrive(path)[0] else path


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _password_hash(password, salt):
    # OWASP scrypt profile: N=2^15, r=8, p=3 (32 MiB memory).
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=32768, r=8, p=3, maxmem=64 * 1024 * 1024
    ).hex()


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 3:
                raise DataError("数据由更新版本的软件创建，请升级软件后重试。")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, username TEXT NOT NULL,
                    username_key TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL, salt TEXT NOT NULL,
                    created_at TEXT NOT NULL, last_login TEXT,
                    failed_attempts INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_owner ON sessions(user_id);
                CREATE TABLE IF NOT EXISTS recovery_codes (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    digest TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS preferences (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL, source_path TEXT NOT NULL, source_key TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    UNIQUE(user_id, source_key)
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    task_key TEXT NOT NULL, stage TEXT NOT NULL, status TEXT NOT NULL,
                    parameters TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    UNIQUE(user_id, task_key, stage)
                );
                CREATE TABLE IF NOT EXISTS files (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    path TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(user_id, project_id, path, kind)
                );
                CREATE TABLE IF NOT EXISTS subtitle_versions (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    data TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL, task_key TEXT NOT NULL, occurred_at TEXT NOT NULL,
                    data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS project_output_videos (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    path TEXT NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(user_id, project_id, path)
                );
                CREATE INDEX IF NOT EXISTS events_user_time ON events(user_id, occurred_at);
                CREATE INDEX IF NOT EXISTS projects_user_time ON projects(user_id, updated_at);
                CREATE INDEX IF NOT EXISTS versions_project ON subtitle_versions(user_id, project_id);
                CREATE INDEX IF NOT EXISTS output_videos_project ON project_output_videos(user_id, project_id);
            """)
            if version < 3:
                rows = db.execute(
                    """SELECT f.user_id,f.project_id,f.path,f.created_at,p.source_path
                    FROM files f JOIN projects p ON p.id=f.project_id AND p.user_id=f.user_id
                    WHERE f.kind IN ('synthesis','processed','processed_video')"""
                ).fetchall()
                for row in rows:
                    if source_key(row["path"]) == source_key(row["source_path"]):
                        continue
                    if not is_video_file_path(row["path"]):
                        continue
                    db.execute(
                        "INSERT OR IGNORE INTO project_output_videos VALUES(?,?,?,?,?)",
                        (
                            uuid.uuid4().hex,
                            row["user_id"],
                            row["project_id"],
                            row["path"],
                            row["created_at"],
                        ),
                    )
            db.execute("PRAGMA user_version=3")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def issue(db, uid, rotate_code=False):
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM sessions WHERE expires_at<=?", (time.time(),))
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?)", (digest(token), uid, int(time.time()) + 12 * 3600)
        )
        result = {"token": token, "user_id": uid}
        if rotate_code:
            code = secrets.token_urlsafe(24)
            db.execute("INSERT OR REPLACE INTO recovery_codes VALUES(?,?)", (uid, digest(code)))
            result["recovery_code"] = code
        return result

    def identify(self, token):
        with self.connect() as db:
            row = db.execute(
                "SELECT user_id FROM sessions WHERE digest=? AND expires_at>?",
                (digest(token), time.time()),
            ).fetchone()
        if not row:
            raise SessionExpired("登录已失效，请重新登录。")
        return UserData(self, row[0])

    def logout(self, token):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE digest=?", (digest(token),))

    def reset_password(self, username, code, password, confirmation):
        key = unicodedata.normalize("NFKC", username).strip().casefold()
        with self.connect() as db:
            row = db.execute(
                "SELECT u.id, r.digest FROM users u JOIN recovery_codes r ON u.id=r.user_id WHERE u.username_key=?",
                (key,),
            ).fetchone()
        if not row or not hmac.compare_digest(row["digest"], digest(code.strip())):
            raise DataError("用户名或恢复码无效。")
        return self.replace_password(row["id"], password, confirmation, code_digest=row["digest"])

    def replace_password(self, uid, password, confirmation, *, code_digest=None, previous=None):
        if password != confirmation or not 8 <= len(password) <= 128:
            raise DataError("密码需为 8–128 位，且两次输入一致。")
        salt = secrets.token_bytes(16)
        hashed = _password_hash(password, salt)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if code_digest:
                if not db.execute(
                    "DELETE FROM recovery_codes WHERE user_id=? AND digest=?", (uid, code_digest)
                ).rowcount:
                    raise DataError("用户名或恢复码无效。")
            elif not db.execute(
                "SELECT 1 FROM users WHERE id=? AND password_hash=?", (uid, previous)
            ).fetchone():
                raise SessionExpired("请重新登录。")
            db.execute(
                "UPDATE users SET password_hash=?,salt=?,failed_attempts=0,locked_until=0 WHERE id=?",
                (hashed, salt.hex(), uid),
            )
            db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            return self.issue(db, uid, rotate_code=bool(code_digest))

    def register(self, username, password, confirmation):
        username = unicodedata.normalize("NFKC", username).strip()
        if not 2 <= len(username) <= 32 or any(not (c.isalnum() or c in "_-.") for c in username):
            raise DataError("用户名需为 2–32 位中文、字母、数字或 _ - .")
        if password != confirmation:
            raise DataError("两次输入的密码不一致。")
        if not 8 <= len(password) <= 128:
            raise DataError("密码长度需为 8–128 位。")
        salt = secrets.token_bytes(16)
        uid = uuid.uuid4().hex
        hashed = _password_hash(password, salt)
        try:
            with self.connect() as db:
                db.execute(
                    "INSERT INTO users(id,username,username_key,display_name,password_hash,salt,created_at) VALUES(?,?,?,?,?,?,?)",
                    (uid, username, username.casefold(), username, hashed, salt.hex(), now()),
                )
                db.execute("UPDATE users SET last_login=? WHERE id=?", (now(), uid))
                return self.issue(db, uid, rotate_code=True)
        except sqlite3.IntegrityError:
            raise DataError("该用户名已被使用，请更换用户名。") from None

    def authenticate(self, username, password, *, verify_only=False):
        key = unicodedata.normalize("NFKC", username).strip().casefold()
        if len(password) > 128:
            raise DataError("用户名或密码错误。")
        with self.connect() as db:
            row = db.execute("SELECT * FROM users WHERE username_key=?", (key,)).fetchone()
        if row and row["locked_until"] > time.time():
            raise DataError("登录失败次数过多，请一分钟后再试。")
        salt = bytes.fromhex(row["salt"]) if row else b"\0" * 16
        valid = hmac.compare_digest(
            _password_hash(password, salt), row["password_hash"] if row else "0" * 128
        )
        with self.connect() as db:
            if not row or not valid:
                if row:
                    db.execute(
                        """UPDATE users SET failed_attempts=failed_attempts+1,
                            locked_until=CASE WHEN failed_attempts>=4 THEN ? ELSE 0 END
                            WHERE id=? AND password_hash=?""",
                        (time.time() + 60, row["id"], row["password_hash"]),
                    )
            else:
                updated = db.execute(
                    "UPDATE users SET failed_attempts=0,locked_until=0,last_login=? WHERE id=? AND password_hash=? AND locked_until<=?",
                    (now(), row["id"], row["password_hash"], time.time()),
                )
                if updated.rowcount:
                    return row["password_hash"] if verify_only else self.issue(db, row["id"])
        raise DataError("用户名或密码错误。")


class UserData:
    def __init__(self, database, user_id):
        self.database = database
        self.user_id = user_id

    def profile(self):
        with self.database.connect() as db:
            row = db.execute(
                "SELECT id,username,display_name,created_at,last_login FROM users WHERE id=?",
                (self.user_id,),
            ).fetchone()
        if row is None:
            raise DataError("账户不存在，请重新登录。")
        return dict(row)

    def update_profile(self, name):
        name = name.strip()
        if not 1 <= len(name) <= 32:
            raise DataError("显示名称需为 1–32 个字符。")
        with self.database.connect() as db:
            db.execute("UPDATE users SET display_name=? WHERE id=?", (name, self.user_id))

    def change_password(self, old, new, confirmation):
        previous = self.database.authenticate(self.profile()["username"], old, verify_only=True)
        return self.database.replace_password(self.user_id, new, confirmation, previous=previous)

    def save_preferences(self, data):
        if not isinstance(data, dict):
            raise DataError("偏好设置格式不正确。")
        with self.database.connect() as db:
            db.execute(
                "INSERT INTO preferences VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET data=excluded.data",
                (self.user_id, json.dumps(clean_settings(data), ensure_ascii=False)),
            )

    def patch_preferences(self, changes):
        # Merge only changed controls so a second device cannot undo unrelated edits.
        if not isinstance(changes, dict):
            raise DataError("偏好设置格式不正确。")
        with self.database.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT data FROM preferences WHERE user_id=?", (self.user_id,)
            ).fetchone()
            values = json.loads(row[0]) if row else {}
            for section, delta in clean_settings(changes).items():
                if isinstance(delta, dict) and isinstance(values.get(section), dict):
                    values[section].update(delta)
                else:
                    values[section] = delta
            db.execute(
                "INSERT INTO preferences VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET data=excluded.data",
                (self.user_id, json.dumps(values, ensure_ascii=False)),
            )

    def preferences(self):
        with self.database.connect() as db:
            row = db.execute(
                "SELECT data FROM preferences WHERE user_id=?", (self.user_id,)
            ).fetchone()
        return json.loads(row[0]) if row else {}

    def _owned(self, db, project_id):
        row = db.execute(
            "SELECT * FROM projects WHERE id=? AND user_id=?", (project_id, self.user_id)
        ).fetchone()
        if row is None:
            raise DataError("项目不存在或不属于当前用户。")
        return row

    def create_project(self, source, name=None):
        if (
            not isinstance(source, str)
            or not source
            or (name is not None and not isinstance(name, str))
        ):
            raise DataError("项目路径或名称无效。")
        if not is_video_file_path(source):
            raise DataError("项目只能导入视频文件。")
        key = source_key(source)
        with self.database.connect() as db:
            # Serialize duplicate checks so simultaneous tasks for the same
            # video all resolve to one project instead of racing on INSERT.
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT id FROM projects WHERE user_id=? AND source_key=?", (self.user_id, key)
            ).fetchone()
            if row:
                return {"id": row[0], "created": False}
            project_id = uuid.uuid4().hex
            project_name = (name or "").strip() or ntpath.splitext(ntpath.basename(source))[0]
            db.execute(
                "INSERT INTO projects VALUES(?,?,?,?,?,?,?)",
                (
                    project_id,
                    self.user_id,
                    project_name,
                    source,
                    key,
                    now(),
                    now(),
                ),
            )
            return {"id": project_id, "created": True}

    def ensure_project(self, source, name=None):
        return self.create_project(source, name)["id"]

    def project(self, project_id):
        with self.database.connect() as db:
            result = dict(self._owned(db, project_id))
            for table in ("files", "tasks", "project_output_videos"):
                result[table] = [
                    dict(r)
                    for r in db.execute(
                        f"SELECT * FROM {table} WHERE user_id=? AND project_id=? ORDER BY rowid DESC",
                        (self.user_id, project_id),
                    )
                ]
            result["output_videos"] = result.pop("project_output_videos")
            return result

    def projects(self, search=""):
        with self.database.connect() as db:
            rows = db.execute(
                """SELECT p.*,
                (SELECT status FROM tasks t WHERE t.project_id=p.id AND t.user_id=p.user_id ORDER BY updated_at DESC,rowid DESC LIMIT 1) AS status,
                (SELECT COUNT(*) FROM project_output_videos o WHERE o.project_id=p.id AND o.user_id=p.user_id) AS processed_count,
                (SELECT COUNT(*) FROM subtitle_versions v WHERE v.project_id=p.id AND v.user_id=p.user_id) AS version_count
                FROM projects p WHERE p.user_id=? AND (instr(lower(p.name),lower(?))>0 OR instr(lower(p.source_path),lower(?))>0)
                ORDER BY p.updated_at DESC,p.rowid DESC""",
                (self.user_id, search, search),
            )
            return [dict(r) for r in rows if is_video_file_path(r["source_path"])]

    def rename_project(self, project_id, name):
        if not 1 <= len(name.strip()) <= 100:
            raise DataError("项目名称需为 1–100 个字符。")
        with self.database.connect() as db:
            self._owned(db, project_id)
            db.execute(
                "UPDATE projects SET name=?,updated_at=? WHERE id=? AND user_id=?",
                (name.strip(), now(), project_id, self.user_id),
            )

    def delete_project(self, project_id):
        with self.database.connect() as db:
            self._owned(db, project_id)
            db.execute("DELETE FROM projects WHERE id=? AND user_id=?", (project_id, self.user_id))

    def add_file(self, project_id, path, kind):
        if not path:
            return
        with self.database.connect() as db:
            self._owned(db, project_id)
            db.execute(
                "INSERT OR IGNORE INTO files VALUES(?,?,?,?,?,?)",
                (uuid.uuid4().hex, self.user_id, project_id, str(path), kind, now()),
            )
            db.execute(
                "UPDATE projects SET updated_at=? WHERE id=? AND user_id=?",
                (now(), project_id, self.user_id),
            )

    def add_output_video(self, project_id, path):
        if not isinstance(path, str) or not path or not is_video_file_path(path):
            raise DataError("完成记录只能保存视频文件。")
        with self.database.connect() as db:
            project = self._owned(db, project_id)
            if source_key(path) == source_key(project["source_path"]):
                return False
            db.execute(
                """INSERT INTO project_output_videos VALUES(?,?,?,?,?)
                ON CONFLICT(user_id,project_id,path) DO UPDATE SET created_at=excluded.created_at""",
                (uuid.uuid4().hex, self.user_id, project_id, str(path), now()),
            )
            db.execute(
                "UPDATE projects SET updated_at=? WHERE id=? AND user_id=?",
                (now(), project_id, self.user_id),
            )
        return True

    def resolve_project(self, source, task_key=None):
        with self.database.connect() as db:
            if task_key:
                task = db.execute(
                    "SELECT project_id FROM tasks WHERE user_id=? AND task_key=? LIMIT 1",
                    (self.user_id, task_key),
                ).fetchone()
                if task:
                    return task[0]
            source = str(source)
            project = db.execute(
                "SELECT id FROM projects WHERE user_id=? AND source_key=?",
                (self.user_id, source_key(source)),
            ).fetchone()
            if project:
                return project[0]
            known = db.execute(
                """SELECT p.id
                FROM files f JOIN projects p ON p.id=f.project_id AND p.user_id=f.user_id
                WHERE f.user_id=? AND f.path=? ORDER BY f.rowid DESC LIMIT 1""",
                (self.user_id, source),
            ).fetchone()
        return known[0] if known else None

    def register_task(self, task_key, stage, source, parameters=None, project_id=None):
        project_id = project_id or self.resolve_project(source, task_key)
        source = str(source)
        # The subtitle workbench uses real media workers for transcription,
        # editing and export. A video task is therefore also the point at
        # which its project becomes active. Later stages reuse this project
        # through task_key/source_key, and successful output paths are added
        # by record_event below.
        if not project_id and is_video_file_path(source):
            project_id = self.ensure_project(source)
        if not project_id:
            return None
        with self.database.connect() as db:
            self._owned(db, project_id)
            db.execute(
                """INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(user_id,task_key,stage) DO NOTHING""",
                (
                    uuid.uuid4().hex,
                    self.user_id,
                    project_id,
                    task_key,
                    stage,
                    "pending",
                    json.dumps(clean_settings(parameters or {}), ensure_ascii=False),
                    "",
                    now(),
                    now(),
                ),
            )
        self.add_file(project_id, source, "input")
        return project_id

    def operation_started(self, task_key, stage):
        with self.database.connect() as db:
            db.execute(
                "UPDATE tasks SET status='running',updated_at=? WHERE user_id=? AND task_key=? AND stage=?",
                (now(), self.user_id, task_key, stage),
            )

    def record_event(self, entry, outputs=None):
        if not isinstance(entry, dict) or any(
            not isinstance(entry.get(k, ""), str) for k in ("task_id", "kind", "time", "stage")
        ):
            raise DataError("运行记录格式错误。")
        if outputs is not None and (
            not isinstance(outputs, list) or not all(isinstance(p, str) for p in outputs)
        ):
            raise DataError("输出路径无效。")
        entry = clean_settings(entry)
        task_key, stage = entry.get("task_id", ""), entry.get("stage", "")
        event_id = entry.get("request_id") or entry.get("operation_id") or uuid.uuid4().hex
        with self.database.connect() as db:
            row = db.execute(
                "SELECT project_id FROM tasks WHERE user_id=? AND task_key=? ORDER BY (stage=?) DESC LIMIT 1",
                (self.user_id, task_key, stage),
            ).fetchone()
            project_id = row[0] if row else None
            db.execute(
                "INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?)",
                (
                    f"{self.user_id}:{entry.get('kind', 'request')}:{event_id}",
                    self.user_id,
                    project_id,
                    entry.get("kind", "request"),
                    task_key,
                    entry.get("time", now()),
                    json.dumps(entry, ensure_ascii=False),
                ),
            )
            if entry.get("kind") == "operation":
                db.execute(
                    "UPDATE tasks SET status=?,error=?,updated_at=? WHERE user_id=? AND task_key=? AND stage=?",
                    (
                        entry.get("outcome", "success"),
                        entry.get("error", ""),
                        now(),
                        self.user_id,
                        task_key,
                        stage,
                    ),
                )
        if project_id and entry.get("kind") == "operation":
            for path in outputs or []:
                if entry.get("outcome") == "success" and stage == "synthesis":
                    if is_video_file_path(path):
                        self.add_output_video(project_id, path)
                else:
                    self.add_file(project_id, path, stage)

    def events(self):
        with self.database.connect() as db:
            return [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT data FROM events WHERE user_id=? ORDER BY occurred_at,rowid",
                    (self.user_id,),
                )
            ]

    def clear_events(self):
        with self.database.connect() as db:
            db.execute("DELETE FROM events WHERE user_id=?", (self.user_id,))

    def save_draft(self, project_id, data):
        data = self.validate_subtitles(data)
        encoded = json.dumps(data, ensure_ascii=False)
        with self.database.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._owned(db, project_id)
            previous = db.execute(
                "SELECT data FROM subtitle_versions WHERE user_id=? AND project_id=? ORDER BY rowid DESC LIMIT 1",
                (self.user_id, project_id),
            ).fetchone()
            if previous and previous[0] == encoded:
                return
            db.execute(
                "INSERT INTO subtitle_versions VALUES(?,?,?,?,?)",
                (uuid.uuid4().hex, self.user_id, project_id, encoded, now()),
            )
            db.execute(
                "DELETE FROM subtitle_versions WHERE user_id=? AND project_id=? AND id NOT IN (SELECT id FROM subtitle_versions WHERE user_id=? AND project_id=? ORDER BY rowid DESC LIMIT 20)",
                (self.user_id, project_id, self.user_id, project_id),
            )
            db.execute(
                "UPDATE projects SET updated_at=? WHERE id=? AND user_id=?",
                (now(), project_id, self.user_id),
            )

    @staticmethod
    def validate_subtitles(data):
        if not isinstance(data, dict) or len(data) > 200000:
            raise DataError("字幕数据格式不正确。")
        for key, value in data.items():
            if not str(key).isdigit() or not isinstance(value, dict):
                raise DataError("字幕数据格式不正确。")
            for field in ("start_time", "end_time"):
                if (
                    type(value.get(field)) not in (int, float)
                    or not math.isfinite(value[field])
                    or value[field] < 0
                ):
                    raise DataError("字幕时间格式不正确。")
            if value["end_time"] < value["start_time"]:
                raise DataError("字幕结束时间不能早于开始时间。")
            if any(
                not isinstance(value.get(f, ""), str)
                for f in ("original_subtitle", "translated_subtitle")
            ):
                raise DataError("字幕文本格式不正确。")
        return data

    def versions(self, project_id):
        with self.database.connect() as db:
            self._owned(db, project_id)
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM subtitle_versions WHERE user_id=? AND project_id=? ORDER BY rowid DESC",
                    (self.user_id, project_id),
                )
            ]

    def backup(self):
        with self.database.connect() as db:
            db.execute("BEGIN")
            row = db.execute(
                "SELECT data FROM preferences WHERE user_id=?", (self.user_id,)
            ).fetchone()
            payload = {
                "format": "zhimu-user-data",
                "version": 2,
                "exported_at": now(),
                "preferences": json.loads(row[0]) if row else {},
            }
            for table in (
                "projects",
                "tasks",
                "files",
                "subtitle_versions",
                "events",
                "project_output_videos",
            ):
                payload[table] = [
                    dict(r)
                    for r in db.execute(
                        f"SELECT * FROM {table} WHERE user_id=? ORDER BY rowid", (self.user_id,)
                    )
                ]
        return clean_settings(payload)

    def restore(self, payload):
        try:
            if (
                not isinstance(payload, dict)
                or payload.get("format") != "zhimu-user-data"
                or payload.get("version") not in (1, 2)
            ):
                raise DataError("请选择智幕导出的用户数据备份。")
            tables = ("projects", "tasks", "files", "subtitle_versions", "events")
            if any(not isinstance(payload.get(t), list) for t in tables):
                raise DataError("备份内容不完整。")
            output_videos = payload.get("project_output_videos", [])
            if not isinstance(output_videos, list):
                raise DataError("备份内容不完整。")
            if not isinstance(payload.get("preferences", {}), dict):
                raise DataError("偏好设置格式不正确。")
            with self.database.connect() as db:
                mapping = {}
                for p in payload["projects"]:
                    old = db.execute(
                        "SELECT id FROM projects WHERE user_id=? AND source_key=?",
                        (self.user_id, source_key(p["source_path"])),
                    ).fetchone()
                    new_id = old[0] if old else uuid.uuid4().hex
                    if p["id"] in mapping:
                        raise DataError("备份包含重复项目。")
                    mapping[p["id"]] = new_id
                    if not old:
                        db.execute(
                            "INSERT INTO projects VALUES(?,?,?,?,?,?,?)",
                            (
                                new_id,
                                self.user_id,
                                str(p["name"])[:100],
                                p["source_path"],
                                source_key(p["source_path"]),
                                p["created_at"],
                                now(),
                            ),
                        )
                for table in (*tables[1:], "project_output_videos"):
                    columns = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
                    records = output_videos if table == "project_output_videos" else payload[table]
                    for record in records:
                        record = dict(record)
                        record["id"] = (
                            record["id"]
                            if record.get("user_id") == self.user_id
                            else uuid.uuid5(
                                uuid.NAMESPACE_URL, f"zhimu:{self.user_id}:{table}:{record['id']}"
                            ).hex
                        )
                        record["user_id"] = self.user_id
                        if record.get("project_id") is not None:
                            record["project_id"] = mapping[record["project_id"]]
                        if table == "tasks":
                            record["parameters"] = json.dumps(
                                clean_settings(json.loads(record["parameters"])), ensure_ascii=False
                            )
                            if record["status"] == "running":
                                record["status"] = "interrupted"
                        if table == "subtitle_versions":
                            self.validate_subtitles(json.loads(record["data"]))
                        if table == "project_output_videos":
                            if not is_video_file_path(record["path"]):
                                raise DataError("备份中的完成视频格式不正确。")
                        if table == "events":
                            data = json.loads(record["data"])
                            if not isinstance(data, dict):
                                raise DataError("运行记录格式不正确。")
                            record["data"] = json.dumps(clean_settings(data), ensure_ascii=False)
                        # Unknown keys are rejected; incoming SQL identifiers are never interpolated.
                        if set(record) != set(columns):
                            raise DataError("备份数据结构与当前版本不匹配。")
                        db.execute(
                            f"INSERT INTO {table} ({','.join(columns)}) VALUES({','.join('?' for _ in columns)}) ON CONFLICT DO NOTHING",
                            [record[c] for c in columns],
                        )
                db.execute(
                    "INSERT INTO preferences VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET data=excluded.data",
                    (
                        self.user_id,
                        json.dumps(
                            clean_settings(payload.get("preferences", {})), ensure_ascii=False
                        ),
                    ),
                )
            return len(mapping)
        except (KeyError, TypeError, ValueError, sqlite3.Error) as error:
            if isinstance(error, DataError):
                raise
            raise DataError("备份文件损坏或格式不正确，未导入任何数据。") from error

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from scripts.account_test_service import start_service
from server.store import Database
from videocaptioner.core.data.client import AccountAPI
from videocaptioner.core.data.common import DataError, SessionExpired


@pytest.fixture
def service(tmp_path):
    http, db, api = start_service(tmp_path / "service" / "accounts.sqlite3")
    try:
        yield db, api
    finally:
        http.shutdown()
        http.server_close()


@pytest.fixture
def accounts(service):
    _, db = service
    a = db.register("用户甲", "password-a", "password-a")
    b = db.register("用户乙", "password-b", "password-b")
    return db, a, b


def segment(text="字幕"):
    return {
        "1": {
            "start_time": 0,
            "end_time": 1000,
            "original_subtitle": text,
            "translated_subtitle": "subtitle",
        }
    }


def test_passwords_and_normalized_unique_names(service):
    store, db = service
    user = db.register("Ａlice", "12345678", "12345678")
    assert db.authenticate("alice", "12345678").user_id == user.user_id
    with pytest.raises(DataError):
        db.register("ALICE", "12345678", "12345678")
    with pytest.raises(DataError):
        db.authenticate("alice", "bad-password")
    with store.connect() as conn:
        row = conn.execute("SELECT * FROM users").fetchone()
        assert row["password_hash"] != "12345678"
        assert len(row["salt"]) == 32
    user.change_password("12345678", "new-password", "new-password")
    with pytest.raises(DataError):
        db.authenticate("Alice", "12345678")
    assert db.authenticate("Alice", "new-password").user_id == user.user_id


@pytest.mark.parametrize(
    "name,password,confirmation",
    [
        ("a", "12345678", "12345678"),
        ("bad/name", "12345678", "12345678"),
        ("alice", "short", "short"),
        ("alice", "12345678", "87654321"),
    ],
)
def test_registration_validation(tmp_path, name, password, confirmation):
    with pytest.raises(DataError):
        Database(tmp_path / "db").register(name, password, confirmation)


def test_login_rate_limit(accounts):
    db, a, _ = accounts
    for _ in range(5):
        with pytest.raises(DataError):
            db.authenticate("用户甲", "incorrect")
    with pytest.raises(DataError, match="一分钟"):
        db.authenticate("用户甲", "password-a")


def test_all_business_data_is_user_scoped(accounts, tmp_path, service):
    _, a, b = accounts
    source = tmp_path / "输入.mp4"
    project = a.ensure_project(source)
    assert a.ensure_project(source) == project
    a.add_file(project, source, "input")
    a.register_task(
        "flow", "transcribe", source, {"api_key": "do-not-save", "language": "zh"}, project
    )
    a.save_draft(project, segment())
    a.record_event(
        {
            "kind": "operation",
            "operation_id": "op",
            "task_id": "flow",
            "stage": "transcribe",
            "outcome": "success",
        }
    )
    a.save_preferences({"OpenAI": {"ApiKey": "secret", "Model": "model"}})
    assert len(a.projects()) == len(a.events()) == 1
    assert b.projects() == b.events() == []
    assert b.preferences() == {}
    for action in [
        lambda: b.project(project),
        lambda: b.rename_project(project, "oops"),
        lambda: b.delete_project(project),
        lambda: b.add_file(project, source, "input"),
        lambda: b.save_draft(project, segment()),
        lambda: b.versions(project),
        lambda: b.register_task("flow", "transcribe", source, project_id=project),
    ]:
        with pytest.raises(DataError):
            action()
    own_project = b.ensure_project(source)
    assert own_project != project
    with service[0].connect() as conn:
        parameters = conn.execute(
            "SELECT parameters FROM tasks WHERE user_id=?", (a.user_id,)
        ).fetchone()[0]
        assert "do-not-save" not in parameters
    assert "secret" not in json.dumps(a.preferences())


def test_versions_keep_latest_twenty_and_skip_unchanged(accounts, tmp_path):
    _, a, _ = accounts
    p = a.ensure_project(tmp_path / "s.mp4")
    for n in range(25):
        a.save_draft(p, segment(str(n)))
    a.save_draft(p, segment("24"))
    versions = a.versions(p)
    assert len(versions) == 20
    assert json.loads(versions[0]["data"])["1"]["original_subtitle"] == "24"
    a.save_draft(p, json.loads(versions[-1]["data"]))
    assert json.loads(a.versions(p)[0]["data"])["1"]["original_subtitle"] == "5"


def test_operation_status_files_and_durable_events(accounts, tmp_path):
    db, a, _ = accounts
    source, output = tmp_path / "a.mp4", tmp_path / "a.srt"
    output.write_text("test")
    p = a.ensure_project(source)
    a.register_task("task", "transcribe", source, project_id=p)
    a.operation_started("task", "transcribe")
    assert a.project(p)["tasks"][0]["status"] == "running"
    entry = {
        "kind": "operation",
        "operation_id": "op",
        "task_id": "task",
        "stage": "transcribe",
        "outcome": "success",
        "duration_ms": 100,
        "output_path": str(output),
    }
    a.record_event(entry)
    a.record_event(entry)
    assert len(a.events()) == 1
    assert a.project(p)["tasks"][0]["status"] == "success"
    assert any(f["path"] == str(output) for f in a.project(p)["files"])
    a.operation_started("task", "transcribe")
    assert len(db.authenticate("用户甲", "password-a").events()) == 1


def test_backup_is_account_only_and_restore_remaps_ownership(accounts, tmp_path):
    _, a, b = accounts
    p = a.ensure_project(tmp_path / "video.mp4")
    processed = tmp_path / "video_完成.mp4"
    processed.write_bytes(b"processed")
    a.add_output_video(p, processed)
    a.register_task("t1", "subtitle", tmp_path / "video.mp4", {"api_key": "private"}, p)
    a.save_draft(p, segment())
    a.record_event(
        {
            "kind": "operation",
            "operation_id": "1",
            "task_id": "t1",
            "stage": "subtitle",
            "outcome": "success",
        }
    )
    a.save_preferences({"Theme": {"Mode": "Dark"}, "API": {"ApiKey": "private"}})
    backup = tmp_path / "备份.json"
    a.backup(backup)
    text = backup.read_text(encoding="utf-8")
    assert "private" not in text and "password_hash" not in text and "password-a" not in text
    assert b.restore(backup) == 1
    new_p = b.projects()[0]["id"]
    assert new_p != p
    assert b.versions(new_p)
    assert b.project(new_p)["output_videos"][0]["path"] == str(processed)
    assert len(b.events()) == 1
    assert b.preferences()["Theme"]["Mode"] == "Dark"
    assert a.project(p)["name"] == "video"


def test_corrupt_backup_rolls_back_all_changes(accounts, tmp_path):
    _, a, b = accounts
    p = a.ensure_project(tmp_path / "video.mp4")
    a.save_draft(p, segment())
    path = tmp_path / "backup.json"
    a.backup(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["subtitle_versions"][0]["data"] = "{invalid"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(DataError):
        b.restore(path)
    assert b.projects() == []
    assert b.preferences() == {}


def test_delete_cascades_owned_data_preserves_disk_and_other_users(accounts, tmp_path):
    _, a, b = accounts
    path = tmp_path / "keep.mp4"
    path.write_bytes(b"video")
    pa, pb = a.ensure_project(path), b.ensure_project(path)
    a.save_draft(pa, segment())
    a.add_output_video(pa, tmp_path / "keep_完成.mp4")
    a.register_task("t", "subtitle", path, project_id=pa)
    a.record_event(
        {
            "task_id": "t",
            "stage": "subtitle",
            "kind": "operation",
            "operation_id": "op",
            "outcome": "success",
        }
    )
    a.delete_project(pa)
    assert a.projects() == a.events() == []
    assert b.project(pb)
    assert path.exists()


def test_parallel_writes_and_idempotent_jsonl_import(accounts, tmp_path):
    _, a, _ = accounts
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(
            pool.map(
                lambda n: a.record_event(
                    {"kind": "request", "request_id": str(n), "stage": "translate"}
                ),
                range(30),
            )
        )
    assert len(a.events()) == 30
    log = tmp_path / "old.jsonl"
    log.write_text(
        "{bad\n"
        + json.dumps({"kind": "request", "time": "2026-12-16", "stage": "translate"})
        + "\n",
        encoding="utf-8",
    )
    a.import_logs(log)
    a.import_logs(log)
    assert len(a.events()) == 31
    a.clear_events()
    assert a.events() == []


def test_unknown_newer_schema_is_not_downgraded(tmp_path):
    import sqlite3

    path = tmp_path / "new.db"
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version=99")
    with pytest.raises(DataError, match="升级"):
        Database(path)


@pytest.mark.parametrize("foreign", [False, True])
def test_repeated_restore_does_not_duplicate_records(accounts, tmp_path, foreign):
    _, a, b = accounts
    project = a.ensure_project(tmp_path / "video.mp4")
    a.save_draft(project, segment())
    a.register_task("task", "subtitle", tmp_path / "video.mp4", project_id=project)
    a.record_event(
        {"kind": "operation", "operation_id": "restore-op", "task_id": "task", "stage": "subtitle"}
    )
    backup = tmp_path / "backup.json"
    a.backup(backup)
    target = b if foreign else a
    target.restore(backup)
    restored = target.projects()[0]["id"]
    before = (
        len(target.projects()),
        len(target.versions(restored)),
        len(target.events()),
        len(target.project(restored)["tasks"]),
    )
    target.restore(backup)
    assert (
        len(target.projects()),
        len(target.versions(restored)),
        len(target.events()),
        len(target.project(restored)["tasks"]),
    ) == before
    assert before == (1, 1, 1, 1)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1])
def test_invalid_subtitle_time_is_rejected(accounts, tmp_path, value):
    _, a, _ = accounts
    project = a.ensure_project(tmp_path / "sub.mp4")
    data = segment()
    data["1"]["start_time"] = value
    with pytest.raises(DataError):
        a.save_draft(project, data)
    assert a.versions(project) == []


def test_windows_credentials_are_encrypted_and_profile_scoped(tmp_path, monkeypatch):
    import os

    if os.name != "nt":
        pytest.skip("Windows DPAPI")
    from videocaptioner import config
    from videocaptioner.ui.common.credentials import CredentialSerializer

    monkeypatch.setattr(config, "APPDATA_PATH", tmp_path / "user-a")
    serializer = CredentialSerializer()
    encrypted = serializer.serialize("test-private-key")
    assert encrypted.startswith("dpapi:v1:")
    assert "test-private-key" not in encrypted
    assert serializer.deserialize(encrypted) == "test-private-key"
    monkeypatch.setattr(config, "APPDATA_PATH", tmp_path / "user-b")
    assert serializer.deserialize(encrypted) == ""


def test_processed_video_count_is_separate_from_subtitle_files(accounts, tmp_path):
    _, a, _ = accounts
    p = a.ensure_project(tmp_path / "source.mp4")
    a.add_file(p, tmp_path / "draft.srt", "draft")
    a.add_file(p, tmp_path / "result.srt", "subtitle")
    a.add_file(p, tmp_path / "result.srt", "export")
    rendered = tmp_path / "source_完成.mp4"
    assert a.add_output_video(p, rendered) is True
    assert a.add_output_video(p, rendered) is True
    project = a.projects()[0]
    assert project["processed_count"] == 1
    assert a.project(p)["output_videos"][0]["path"] == str(rendered)


def test_project_requires_video_and_reports_duplicate(accounts, tmp_path):
    _, a, _ = accounts
    with pytest.raises(DataError, match="视频"):
        a.create_project(tmp_path / "subtitle.srt")
    video = tmp_path / "original.mp4"
    first = a.create_project(video)
    second = a.create_project(video)
    assert first["created"] is True
    assert second == {"id": first["id"], "created": False}


def test_processed_videos_accept_only_video_and_never_replace_source(accounts, tmp_path):
    _, a, _ = accounts
    source = tmp_path / "source.mp4"
    p = a.ensure_project(source)
    with pytest.raises(DataError, match="视频"):
        a.add_output_video(p, tmp_path / "subtitle.ass")
    assert a.add_output_video(p, source) is False
    assert a.project(p)["output_videos"] == []


def test_video_tasks_auto_create_project_and_bind_generated_subtitles(accounts, tmp_path):
    _, a, _ = accounts
    video = tmp_path / "loose.mp4"
    transcript = tmp_path / "loose_转录原文.srt"
    processed = tmp_path / "loose_字幕.ass"
    transcript.write_text("transcript", encoding="utf-8")
    processed.write_text("processed", encoding="utf-8")

    project_id = a.register_task("loose-video", "transcribe", video)
    assert project_id
    # A later stage or another task for the same video joins this project.
    assert a.register_task("loose-video", "subtitle", video) == project_id
    assert a.register_task("second-flow", "transcribe", video) == project_id

    a.record_event(
        {
            "kind": "operation",
            "operation_id": "transcribe-output",
            "task_id": "loose-video",
            "stage": "transcribe",
            "outcome": "success",
            "output_path": str(transcript),
        }
    )
    a.record_event(
        {
            "kind": "operation",
            "operation_id": "subtitle-output",
            "task_id": "loose-video",
            "stage": "subtitle",
            "outcome": "success",
            "output_path": str(processed),
        }
    )

    projects = a.projects()
    assert len(projects) == 1
    project = a.project(project_id)
    assert project["source_path"] == str(video)
    files = {(item["path"], item["kind"]) for item in project["files"]}
    assert (str(video), "input") in files
    assert (str(transcript), "transcribe") in files
    assert (str(processed), "subtitle") in files

    # Standalone subtitle files cannot create video projects.
    assert a.register_task("loose-sub", "subtitle", tmp_path / "loose.srt") is None
    assert len(a.projects()) == 1

    # Concurrent work on different videos stays independent, while work on
    # the same video cannot race into duplicate projects.
    parallel_video = tmp_path / "parallel.mp4"
    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(
            pool.map(
                lambda index: a.register_task(f"parallel-{index}", "transcribe", parallel_video),
                range(6),
            )
        )
    assert len(set(ids)) == 1 and all(ids)
    assert len(a.projects()) == 2


def test_legacy_non_video_projects_are_hidden(accounts, tmp_path, service):
    _, a, _ = accounts
    with service[0].connect() as db:
        db.execute(
            "INSERT INTO projects VALUES(?,?,?,?,?,?,?)",
            (
                "legacy-project-0000000000000000",
                a.user_id,
                "旧字幕项目",
                str(tmp_path / "legacy.srt"),
                str(tmp_path / "legacy.srt"),
                "2026-01-01 00:00:00",
                "2026-01-01 00:00:00",
            ),
        )
    assert a.projects() == []


def test_schema_v3_backfills_existing_processed_videos(tmp_path):
    import sqlite3

    path = tmp_path / "upgrade.sqlite3"
    db = Database(path)
    uid = db.register("upgrade-user", "password-1", "password-1")["user_id"]
    project_id = "1" * 32
    source = str(tmp_path / "source.mp4")
    processed = str(tmp_path / "source_完成.mp4")
    with db.connect() as conn:
        conn.execute("DELETE FROM project_output_videos")
        conn.execute(
            "INSERT INTO projects VALUES(?,?,?,?,?,?,?)",
            (
                project_id,
                uid,
                "旧视频项目",
                source,
                source,
                "2026-01-01 00:00:00",
                "2026-01-01 00:00:00",
            ),
        )
        conn.execute(
            "INSERT INTO files VALUES(?,?,?,?,?,?)",
            (
                "2" * 32,
                uid,
                project_id,
                processed,
                "synthesis",
                "2026-01-02 00:00:00",
            ),
        )
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version=2")

    upgraded = Database(path)
    with upgraded.connect() as conn:
        rows = conn.execute("SELECT path FROM project_output_videos").fetchall()
    assert [row[0] for row in rows] == [processed]


def test_service_owns_credentials_and_revokes_sessions(service):
    store, api = service
    first = api.register("test-user", "password-1", "password-1")
    other = api.authenticate("test-user", "password-1")
    code = first.recovery_code
    with store.connect() as conn:
        assert conn.execute("select digest from recovery_codes").fetchone()[0] != code
        assert first._token not in [r[0] for r in conn.execute("select digest from sessions")]
    first.change_password("password-1", "password-2", "password-2")
    assert first.profile()["username"] == "test-user"
    with pytest.raises(SessionExpired):
        other.profile()
    recovered = api.reset_password("test-user", code, "password-3", "password-3")
    assert recovered.recovery_code and recovered.recovery_code != code
    with pytest.raises(SessionExpired):
        first.projects()
    with pytest.raises(DataError):
        api.reset_password("test-user", code, "password-4", "password-4")
    with pytest.raises(DataError):
        api.authenticate("test-user", "password-2")
    recovered.logout()
    assert recovered._token is None
    with store.connect() as conn:
        assert conn.execute("select count(*) from sessions").fetchone()[0] == 0
    new = api.authenticate("test-user", "password-3")
    with store.connect() as conn:
        conn.execute("update sessions set expires_at=0")
    with pytest.raises(SessionExpired):
        new.preferences()


def test_service_requires_identity_and_ignores_client_owner(accounts):
    api, a, b = accounts
    with pytest.raises(SessionExpired):
        api.request("projects", [])
    with pytest.raises(DataError):
        b._call("profile", a.user_id)
    b.user_id = a.user_id
    assert b.profile()["username"] == "用户乙"
    b.record_event({"total_tokens": 42, "token": "private", "api_key": "hidden"})
    assert b.events() == [{"total_tokens": 42}]
    assert a.events() == []


def test_no_offline_login_and_restart(tmp_path):
    path = tmp_path / "server" / "accounts.sqlite3"
    http, _, api = start_service(path)
    try:
        user = api.register("alice", "password-A", "password-A")
        project = user.ensure_project("a.mp4")
        user.save_draft(project, segment())
        user.save_preferences({"Theme": {"Mode": "Dark"}})
        user.logout()
    finally:
        http.shutdown()
        http.server_close()
    with pytest.raises(DataError, match="无法连接"):
        api.authenticate("alice", "password-A")
    http, _, api = start_service(path)
    try:
        fresh = api.authenticate("alice", "password-A")
        assert fresh.preferences()["Theme"]["Mode"] == "Dark"
        assert json.loads(fresh.versions(project)[0]["data"]) == segment()
    finally:
        http.shutdown()
        http.server_close()


def test_remote_requires_tls():
    with pytest.raises(DataError):
        AccountAPI("http://example.com")


def test_preference_patch_keeps_other_device_changes(accounts):
    api, one, _ = accounts
    two = api.authenticate("用户甲", "password-a")
    one.patch_preferences({"Display": {"mode": "light", "language": "zh"}})
    two.patch_preferences({"Display": {"mode": "dark"}})
    one.patch_preferences({"Display": {"language": "en", "ApiKey": "excluded"}})
    assert two.preferences() == {"Display": {"mode": "dark", "language": "en"}}

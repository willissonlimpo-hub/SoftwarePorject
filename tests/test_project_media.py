from pathlib import Path
from types import SimpleNamespace

from videocaptioner.core.utils.video_files import (
    is_video_file_path,
    validate_video_file,
    video_file_dialog_filter,
)


def test_video_file_filter_only_lists_video_formats():
    value = video_file_dialog_filter()
    assert "*.mp4" in value
    assert "*.mkv" in value
    assert "*.srt" not in value
    assert "*.mp3" not in value
    assert "所有文件" not in value


def test_video_extension_check_is_case_insensitive():
    assert is_video_file_path("example.MP4")
    assert is_video_file_path("example.mov")
    assert not is_video_file_path("example.srt")
    assert not is_video_file_path("example.mp3")
    assert not is_video_file_path("")


def test_validate_video_file_rejects_missing_and_non_video(tmp_path):
    assert "不存在" in validate_video_file(tmp_path / "missing.mp4")
    subtitle = tmp_path / "subtitle.srt"
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nsubtitle\n", encoding="utf-8")
    assert "只能导入视频文件" in validate_video_file(subtitle)


def test_validate_video_file_rejects_file_without_video_stream(tmp_path, monkeypatch):
    fake = tmp_path / "fake.mp4"
    fake.write_bytes(b"not a video")
    monkeypatch.setattr(
        "videocaptioner.core.utils.video_utils.get_video_info",
        lambda path: None,
    )
    assert "有效的视频" in validate_video_file(fake)


def test_validate_video_file_accepts_readable_video(tmp_path, monkeypatch):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")

    class Info:
        video_codec = "h264"
        width = 1920
        height = 1080

    monkeypatch.setattr(
        "videocaptioner.core.utils.video_utils.get_video_info",
        lambda path: Info(),
    )
    assert validate_video_file(video) is None
    assert Path(video).is_file()


def test_project_cover_is_cached_under_user_profile(tmp_path, monkeypatch):
    from videocaptioner import config
    from videocaptioner.ui.common import project_covers

    monkeypatch.setattr(config, "GLOBAL_APPDATA_PATH", tmp_path / "data")
    source = tmp_path / "video.mp4"
    source.write_bytes(b"video")
    calls = []

    def fake_get_video_info(path, thumbnail_path=None):
        calls.append((path, thumbnail_path))
        Path(thumbnail_path).write_bytes(b"jpeg")
        return SimpleNamespace(thumbnail_path=thumbnail_path)

    monkeypatch.setattr(project_covers, "get_video_info", fake_get_video_info)
    user_id = "a" * 32
    project_id = "b" * 32
    cover = project_covers.ensure_project_cover(source, user_id, project_id)

    assert cover == project_covers.project_cover_path(user_id, project_id)
    assert cover == tmp_path / "data" / "users" / user_id / "project_covers" / f"{project_id}.jpg"
    assert cover.is_file()
    assert project_covers.ensure_project_cover(source, user_id, project_id) == cover
    assert len(calls) == 1

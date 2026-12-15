"""Packaged application data directory fallback tests."""

from videocaptioner.config import _first_writable_directory


def test_writable_directory_falls_back_when_preferred_path_is_blocked(tmp_path):
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    fallback = tmp_path / "portable" / "AppData"

    selected = _first_writable_directory((blocked, fallback))

    assert selected == fallback
    assert selected.is_dir()
    assert not (selected / ".write-test").exists()

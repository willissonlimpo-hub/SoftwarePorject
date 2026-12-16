"""Persistent local cache for project video cover thumbnails."""

from pathlib import Path

from videocaptioner import config
from videocaptioner.core.utils.video_utils import get_video_info


def project_cover_path(user_id: str, project_id: str) -> Path:
    directory = config.GLOBAL_APPDATA_PATH / "users" / user_id / "project_covers"
    return directory / f"{project_id}.jpg"


def cached_project_cover(user_id: str, project_id: str, source_path=None) -> Path | None:
    cover = project_cover_path(user_id, project_id)
    if not cover.is_file():
        return None
    try:
        if cover.stat().st_size <= 0:
            return None
    except OSError:
        return None
    if source_path:
        try:
            source = Path(source_path)
            if source.is_file() and cover.stat().st_mtime + 1 < source.stat().st_mtime:
                return None
        except OSError:
            return None
    return cover


def ensure_project_cover(source_path, user_id: str, project_id: str) -> Path | None:
    cover = cached_project_cover(user_id, project_id, source_path)
    if cover is not None:
        return cover
    source = Path(source_path)
    if not source.is_file():
        return None
    cover = project_cover_path(user_id, project_id)
    cover.parent.mkdir(parents=True, exist_ok=True)
    info = get_video_info(str(source), thumbnail_path=str(cover))
    if info and info.thumbnail_path and Path(info.thumbnail_path).is_file():
        return Path(info.thumbnail_path)
    return cover if cover.is_file() else None

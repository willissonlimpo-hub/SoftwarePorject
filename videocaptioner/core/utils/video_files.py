"""Video-only validation helpers shared by project storage and the desktop UI."""

from pathlib import Path

from videocaptioner.core.entities import SupportedVideoFormats

VIDEO_FILE_EXTENSIONS = tuple(f".{item.value}" for item in SupportedVideoFormats)
SUPPORTED_VIDEO_DESCRIPTION = "、".join(
    extension.lstrip(".").upper() for extension in VIDEO_FILE_EXTENSIONS
)


def is_video_file_path(path) -> bool:
    try:
        return Path(str(path)).suffix.lower() in VIDEO_FILE_EXTENSIONS
    except (TypeError, ValueError):
        return False


def video_file_dialog_filter() -> str:
    patterns = " ".join(f"*{extension}" for extension in VIDEO_FILE_EXTENSIONS)
    return f"视频文件 ({patterns})"


def validate_video_file(path) -> str | None:
    """Return a user-facing error, or None when the file is a readable video."""
    candidate = Path(str(path))
    if not candidate.is_file():
        return "所选文件不存在或无法访问。"
    if not is_video_file_path(candidate):
        suffix = candidate.suffix or "无扩展名"
        return f"项目只能导入视频文件，当前文件格式为 {suffix}。"

    from .video_utils import get_video_info

    info = get_video_info(str(candidate))
    if not info or not info.video_codec or info.width <= 0 or info.height <= 0:
        return "无法识别有效的视频画面，请确认文件没有损坏后重试。"
    return None

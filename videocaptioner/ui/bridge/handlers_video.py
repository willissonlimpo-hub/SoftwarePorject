import sys
import traceback
from pathlib import Path

from PyQt5.QtCore import QUrl

from videocaptioner.ui.common.file_paths import absolute_path

from .handlers_common import (
    build_temp_subtitle,
    find_aux_window,
    optional_bool,
    optional_int,
    optional_str,
    register_aux_window,
    require_str,
)
from .protocol import BridgeError


def _window(service, window_id):
    found = find_aux_window(service, "video", window_id)
    if found is None:
        raise BridgeError("NOT_FOUND", "视频窗口未打开")
    return found


def handle_video_open(service, params):
    video_param = optional_str(params, "video_path")
    subtitle_param = optional_str(params, "subtitle_path")
    autoplay = optional_bool(params, "autoplay", True)

    video_path = None
    if video_param is not None:
        if not video_param.strip():
            raise BridgeError("INVALID_PARAMS", "video_path 不能为空")
        video_path = absolute_path(video_param.strip().strip('"'))
        if not Path(video_path).is_file():
            raise BridgeError("FILE_NOT_FOUND", f"视频文件不存在: {video_path}")
    else:
        state_video = service.state.get("video_path")
        if state_video and Path(state_video).is_file():
            video_path = absolute_path(state_video)

    subtitle_path = None
    if subtitle_param is not None:
        if not subtitle_param.strip():
            raise BridgeError("INVALID_PARAMS", "subtitle_path 不能为空")
        subtitle_path = absolute_path(subtitle_param.strip().strip('"'))
        if not Path(subtitle_path).is_file():
            raise BridgeError("FILE_NOT_FOUND", f"字幕文件不存在: {subtitle_path}")
    else:
        subtitle_path = build_temp_subtitle(service)

    found = find_aux_window(service, "video")
    if found is not None:
        window_id, entry = found
        widget = entry.get("widget")
    else:
        try:
            from videocaptioner.ui.components.MyVideoWidget import MyVideoWidget
            widget = MyVideoWidget()
        except Exception as exc:
            raise BridgeError(
                "INTERNAL",
                "无法打开视频窗口，请确认已安装 VLC",
                {"error": str(exc)},
            ) from exc
        name = Path(video_path).name if video_path else ""
        window_id = register_aux_window(service, "video", widget, name)

    try:
        if video_path:
            widget.setVideo(QUrl.fromLocalFile(video_path))
            service.update_state(video_path=video_path)
        if subtitle_path:
            widget.addSubtitle(subtitle_path)
        widget.show()
        widget.raise_()
        widget.activateWindow()
        if autoplay:
            has_media = False
            player = getattr(widget, "vlc_player", None)
            if player is not None and hasattr(player, "hasMedia"):
                has_media = bool(player.hasMedia())
            if video_path or has_media:
                widget.play()
    except BridgeError:
        raise
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        raise BridgeError("INTERNAL", f"打开视频窗口失败: {exc}") from exc
    return {"window_id": window_id}


def handle_video_play_segment(service, params):
    start_ms = optional_int(params, "start_ms", None, minimum=0)
    end_ms = optional_int(params, "end_ms", None, minimum=0)
    if start_ms is None or end_ms is None:
        raise BridgeError("INVALID_PARAMS", "start_ms 和 end_ms 必须是整数")
    if end_ms <= start_ms:
        raise BridgeError("INVALID_PARAMS", "end_ms 必须大于 start_ms")
    window_id = optional_str(params, "window_id")
    _, entry = _window(service, window_id)
    widget = entry.get("widget")
    if widget is None:
        raise BridgeError("NOT_FOUND", "视频窗口未打开")
    try:
        widget.playSegment(start_ms, end_ms)
    except Exception as exc:
        raise BridgeError("INTERNAL", f"播放片段失败: {exc}") from exc
    return {"ok": True}


def handle_video_control(service, params):
    action = require_str(params, "action")
    if action not in ("play", "pause", "stop", "seek"):
        raise BridgeError("INVALID_PARAMS", f"不支持的操作: {action}")
    position_ms = optional_int(params, "position_ms", None, minimum=0)
    if action == "seek" and position_ms is None:
        raise BridgeError("INVALID_PARAMS", "seek 需要 position_ms")
    window_id = optional_str(params, "window_id")
    _, entry = _window(service, window_id)
    widget = entry.get("widget")
    if widget is None:
        raise BridgeError("NOT_FOUND", "视频窗口未打开")
    try:
        if action == "play":
            widget.play()
        elif action == "pause":
            widget.pause()
        elif action == "stop":
            widget.stop()
        else:
            player = getattr(widget, "vlc_player", None)
            if player is None or not hasattr(player, "setPosition"):
                raise BridgeError("INTERNAL", "播放器不可用")
            player.setPosition(position_ms)
    except BridgeError:
        raise
    except Exception as exc:
        raise BridgeError("INTERNAL", f"视频控制失败: {exc}") from exc
    return {"ok": True}


def handle_video_close(service, params):
    window_id = optional_str(params, "window_id")
    if window_id is not None:
        found = find_aux_window(service, "video", window_id)
        if found is None:
            raise BridgeError("NOT_FOUND", "视频窗口未打开")
    else:
        found = find_aux_window(service, "video")
        if found is None:
            return {"closed": False}
    _, entry = found
    widget = entry.get("widget")
    if widget is None:
        return {"closed": False}
    try:
        widget.close()
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return {"closed": False}
    return {"closed": True}


HANDLERS = {
    "video.open": handle_video_open,
    "video.play_segment": handle_video_play_segment,
    "video.control": handle_video_control,
    "video.close": handle_video_close,
}

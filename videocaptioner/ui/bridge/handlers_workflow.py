import traceback
from pathlib import Path

from videocaptioner.core.llm.context import generate_task_id
from videocaptioner.core.utils.video_utils import get_video_info
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import (
    absolute_path,
    subtitle_outputs,
    transcription_outputs,
)
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.subtitle_thread import SubtitleThread
from videocaptioner.ui.thread.transcript_thread import TranscriptThread
from videocaptioner.ui.thread.video_download_thread import VideoDownloadThread
from videocaptioner.ui.thread.video_synthesis_thread import VideoSynthesisThread

from .handlers_common import (
    connect_to_main,
    is_audio_path,
    is_url,
    is_video_path,
    optional_int,
    optional_str,
    require_str,
    segments_from_data,
    subtitle_interface,
)
from .protocol import BridgeError


def _current_mode(service):
    mode = service.state_snapshot().get("workflow_mode", "review")
    return mode if mode in ("review", "auto") else "review"


def _disable_need_video_for_audio(service):
    if not cfg.need_video.value:
        return
    previous_revision = service.config_revision
    cfg.set(cfg.need_video, False)
    if service.config_revision == previous_revision:
        service.record_config_change(["need_video"], {"need_video": False}, "qt")


def _planned_outputs(source):
    trans = TaskFactory.create_transcribe_task(source, need_next_task=True)
    sub = TaskFactory.create_subtitle_task(trans.output_path, source, need_next_task=True)
    outputs = []
    if cfg.need_video.value:
        synthesis = TaskFactory.create_synthesis_task(source, sub.output_path)
        outputs.append({"kind": "video", "path": synthesis.output_path})
    for path in subtitle_outputs(sub):
        outputs.append({"kind": "subtitle", "path": path})
    for path in transcription_outputs(trans):
        outputs.append({"kind": "transcript", "path": path})
    return outputs


def _media_payload(info):
    if info is None:
        return None
    tracks = []
    for index, stream in enumerate(info.audio_streams or []):
        item = {"index": index}
        for key in ("title", "language"):
            value = getattr(stream, key, "")
            if value:
                item[key] = value
        tracks.append(item)
    data = {
        "duration_ms": int(round(info.duration_seconds * 1000)),
        "width": int(info.width),
        "height": int(info.height),
        "audio_tracks": tracks,
    }
    if getattr(info, "thumbnail_path", ""):
        data["thumbnail_path"] = info.thumbnail_path
    return data


def handle_prepare(service, params):
    source = require_str(params, "source").strip().strip('"')
    if not source:
        raise BridgeError("INVALID_PARAMS", "source 不能为空")
    if is_url(source):
        service.workflow["prepared_source"] = source
        return {
            "source": source,
            "kind": "url",
            "exists": False,
            "outputs": [],
            "ready": True,
        }
    abs_source = absolute_path(source)
    if not Path(abs_source).is_file():
        raise BridgeError(
            "FILE_NOT_FOUND", f"文件不存在: {abs_source}", {"path": abs_source}
        )
    is_audio = is_audio_path(abs_source)
    info = None
    try:
        info = get_video_info(abs_source)
    except Exception:
        traceback.print_exc()
    if info is not None:
        is_audio = is_audio or (info.width == 0 and info.height == 0)
    if is_audio:
        _disable_need_video_for_audio(service)
    result = {
        "source": abs_source,
        "kind": "file",
        "exists": True,
        "is_audio": bool(is_audio),
        "outputs": _planned_outputs(abs_source),
        "ready": True,
    }
    media = _media_payload(info)
    if media is not None:
        result["media"] = media
    service.workflow["prepared_source"] = abs_source
    return result


def _release_job(service, job):
    job["active"] = False
    if service.workflow.get("job") is job:
        service.workflow["job"] = None
    if getattr(service, "subtitle_job", None) is job:
        service.subtitle_job = {}


def _emit_error(service, job, stage, file_path, message, title):
    job["cancelled"] = True
    message = str(message or "处理失败")
    service.emit_event(
        "task.error",
        {
            "task_id": job.get("task_id"),
            "stage": stage,
            "file_path": file_path,
            "message": message,
        },
    )
    service.update_state(busy=False, stage="error", subtitle_processing=False)
    service.toast("error", title, message)
    _release_job(service, job)


def _percent(value):
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return 0


def _start_download(service, job):
    job["stage"] = "download"
    job["video_path"] = None
    thread = VideoDownloadThread(job["source"], str(cfg.work_dir.value))
    job["thread"] = thread
    service.workflow["thread"] = thread
    connect_to_main(
        service,
        thread.progress,
        lambda value, message: _on_download_progress(service, job, value, message),
    )
    connect_to_main(
        service, thread.error, lambda message: _on_download_error(service, job, message)
    )
    connect_to_main(
        service, thread.finished, lambda path: _on_download_finished(service, job, path)
    )
    thread.start()


def _on_download_progress(service, job, value, message):
    if job.get("cancelled"):
        return
    service.emit_event(
        "task.progress",
        {
            "task_id": job.get("task_id"),
            "stage": "download",
            "file_path": job.get("source"),
            "percent": _percent(value),
            "message": str(message or ""),
        },
    )


def _on_download_error(service, job, message):
    if job.get("cancelled"):
        return
    _emit_error(service, job, "download", job.get("source"), message, "下载失败")


def _on_download_finished(service, job, video_path):
    if job.get("cancelled"):
        return
    if not isinstance(video_path, str) or not video_path:
        _on_download_error(service, job, "视频下载失败")
        return
    local_path = absolute_path(video_path)
    if not Path(local_path).is_file():
        _on_download_error(service, job, f"下载的视频文件不存在: {local_path}")
        return
    job["video_path"] = local_path
    service.workflow["video_path"] = local_path
    service.emit_event(
        "task.finished",
        {
            "task_id": job.get("task_id"),
            "stage": "download",
            "file_path": local_path,
            "action": "download",
            "outputs": [
                {"kind": "video" if is_video_path(local_path) else "other", "path": local_path}
            ],
            "summary": "下载完成",
        },
    )
    service.update_state(
        video_path=local_path,
        stage="transcribing",
        busy=True,
        subtitle_path=None,
        subtitle_loaded=False,
        subtitle_processing=False,
        output_paths=[],
    )
    _start_transcribe(service, job, local_path)


def _start_transcribe(service, job, file_path):
    job["stage"] = "transcribe"
    job["video_path"] = file_path
    task = TaskFactory.create_transcribe_task(
        file_path,
        need_next_task=True,
        task_id=job["task_id"],
        output_dir=job.get("output_dir"),
    )
    task.selected_audio_track_index = job.get("audio_track_index", 0)
    job["task"] = task
    thread = TranscriptThread(task)
    job["thread"] = thread
    service.workflow["thread"] = thread
    connect_to_main(
        service,
        thread.progress,
        lambda value, message: _on_transcribe_progress(service, job, value, message),
    )
    connect_to_main(
        service, thread.error, lambda message: _on_transcribe_error(service, job, message)
    )
    connect_to_main(
        service,
        thread.finished,
        lambda finished: _on_transcribe_finished(service, job, finished),
    )
    thread.start()


def _on_transcribe_progress(service, job, value, message):
    if job.get("cancelled"):
        return
    service.emit_event(
        "task.progress",
        {
            "task_id": job.get("task_id"),
            "stage": "transcribe",
            "file_path": job.get("video_path") or job.get("source"),
            "percent": _percent(value),
            "message": str(message or ""),
        },
    )


def _on_transcribe_error(service, job, message):
    if job.get("cancelled"):
        return
    _emit_error(
        service,
        job,
        "transcribe",
        job.get("video_path") or job.get("source"),
        message,
        "转录失败",
    )


def _on_transcribe_finished(service, job, task):
    if job.get("cancelled"):
        return
    task = task or job.get("task")
    file_path = getattr(task, "file_path", None) or job.get("video_path") or job.get("source")
    output_path = getattr(task, "output_path", None)
    output_paths = transcription_outputs(task) if task is not None else []
    if output_path and output_path not in output_paths:
        output_paths = [output_path] + output_paths
    outputs = [{"kind": "transcript", "path": path} for path in output_paths if path]
    service.emit_event(
        "task.finished",
        {
            "task_id": job.get("task_id"),
            "stage": "transcribe",
            "file_path": file_path,
            "action": "transcribe",
            "outputs": outputs,
            "summary": "转录完成",
        },
    )
    subtitle_path = output_path or (output_paths[0] if output_paths else None)
    job["video_path"] = file_path
    service.workflow["video_path"] = file_path
    service.workflow["subtitle_path"] = subtitle_path
    if job.get("mode") == "auto":
        if not subtitle_path:
            _emit_error(service, job, "subtitle", file_path, "未生成转录字幕文件", "字幕处理失败")
            return
        job["auto_continue"] = True
        try:
            _begin_subtitle(service, job, subtitle_path, file_path)
        except BridgeError as exc:
            _emit_error(service, job, "subtitle", file_path, exc.message, "字幕处理失败")
        except Exception as exc:
            traceback.print_exc()
            _emit_error(service, job, "subtitle", file_path, str(exc), "字幕处理失败")
        return
    service.update_state(
        busy=False,
        stage="transcribed",
        video_path=file_path,
        subtitle_path=subtitle_path,
        subtitle_loaded=False,
        subtitle_processing=False,
        output_paths=[path for path in output_paths if path],
    )
    _release_job(service, job)


def _output_dir_for(service, video_path):
    stored = service.workflow.get("output_dir")
    if not stored:
        return None
    stored_video = service.workflow.get("video_path")
    if video_path and stored_video and Path(video_path) == Path(stored_video):
        return stored
    if not video_path and not stored_video:
        return stored
    return None


def _begin_subtitle(service, job, subtitle_path, video_path):
    abs_subtitle = absolute_path(subtitle_path)
    if not Path(abs_subtitle).is_file():
        raise BridgeError(
            "FILE_NOT_FOUND", f"字幕文件不存在: {abs_subtitle}", {"path": abs_subtitle}
        )
    abs_video = absolute_path(video_path) if video_path else None
    if abs_video and not Path(abs_video).is_file():
        raise BridgeError(
            "FILE_NOT_FOUND", f"视频文件不存在: {abs_video}", {"path": abs_video}
        )
    interface = subtitle_interface(service)
    try:
        interface.load_subtitle_file(abs_subtitle)
    except FileNotFoundError as exc:
        raise BridgeError(
            "FILE_NOT_FOUND", f"字幕文件不存在: {abs_subtitle}"
        ) from exc
    except Exception as exc:
        raise BridgeError("INVALID_PARAMS", f"无法加载字幕文件: {exc}") from exc
    task_id = job["task_id"]
    task = TaskFactory.create_subtitle_task(
        abs_subtitle,
        abs_video,
        need_next_task=True,
        task_id=task_id,
        output_dir=_output_dir_for(service, abs_video),
    )
    interface.task = task
    interface.subtitle_path = abs_subtitle
    thread = SubtitleThread(task)
    data = getattr(interface.model, "_data", None)
    thread.input_data = dict(data) if data else None
    thread.set_custom_prompt_text(str(cfg.custom_prompt_text.value or ""))
    job.update(
        {
            "stage": "subtitle",
            "thread": thread,
            "task": task,
            "video_path": abs_video,
            "subtitle_path": abs_subtitle,
            "cancelled": False,
        }
    )
    connect_to_main(
        service,
        thread.progress,
        lambda value, message: _on_subtitle_progress(service, job, value, message),
    )
    connect_to_main(
        service,
        thread.finished,
        lambda video, output: _on_subtitle_finished(service, job, video, output),
    )
    connect_to_main(
        service, thread.error, lambda message: _on_subtitle_error(service, job, message)
    )
    connect_to_main(
        service, thread.update, lambda update: _on_subtitle_update(service, job, update)
    )
    connect_to_main(
        service,
        thread.update_all,
        lambda update: _on_subtitle_update_all(service, job, update),
    )
    service.workflow.update(
        {
            "task_id": task_id,
            "job": job,
            "thread": thread,
            "subtitle_path": abs_subtitle,
        }
    )
    if abs_video:
        service.workflow["video_path"] = abs_video
    service.subtitle_job = job
    changes = {
        "busy": True,
        "stage": "subtitle_processing",
        "task_id": task_id,
        "subtitle_path": abs_subtitle,
        "subtitle_loaded": True,
        "subtitle_processing": True,
        "output_paths": [],
    }
    if abs_video:
        changes["video_path"] = abs_video
    service.update_state(**changes)
    try:
        thread.start()
    except Exception as exc:
        traceback.print_exc()
        job["cancelled"] = True
        _release_job(service, job)
        service.workflow["thread"] = None
        service.update_state(busy=False, stage="error", subtitle_processing=False)
        raise BridgeError("INTERNAL", f"字幕任务启动失败: {exc}") from exc


def _on_subtitle_progress(service, job, value, message):
    if job.get("cancelled"):
        return
    service.emit_event(
        "task.progress",
        {
            "task_id": job.get("task_id"),
            "stage": "subtitle",
            "file_path": job.get("video_path") or job.get("subtitle_path"),
            "percent": _percent(value),
            "message": str(message or ""),
        },
    )


def _on_subtitle_update(service, job, data):
    if job.get("cancelled"):
        return
    try:
        subtitle_interface(service).update_data(data)
    except Exception:
        traceback.print_exc()
    updates = [
        {"id": str(key), "translated": str(value)}
        for key, value in (data or {}).items()
    ]
    if updates:
        service.emit_event(
            "subtitle.updated",
            {"task_id": job.get("task_id"), "mode": "patch", "updates": updates},
        )


def _on_subtitle_update_all(service, job, data):
    if job.get("cancelled"):
        return
    try:
        subtitle_interface(service).update_all(data)
    except Exception:
        traceback.print_exc()
    service.emit_event(
        "subtitle.updated",
        {
            "task_id": job.get("task_id"),
            "mode": "replace",
            "segments": segments_from_data(data),
        },
    )


def _on_subtitle_error(service, job, message):
    if job.get("cancelled"):
        return
    _emit_error(
        service,
        job,
        "subtitle",
        job.get("video_path") or job.get("subtitle_path"),
        message,
        "字幕处理失败",
    )


def _on_subtitle_finished(service, job, video_path, output_path):
    if job.get("cancelled"):
        return
    task = job.get("task")
    output_path = output_path or getattr(task, "output_path", None)
    video_path = video_path or job.get("video_path") or service.state.get("video_path")
    output_paths = subtitle_outputs(task) if task is not None else []
    if output_path and output_path not in output_paths:
        output_paths = [output_path] + output_paths
    outputs = [{"kind": "subtitle", "path": path} for path in output_paths if path]
    service.emit_event(
        "task.finished",
        {
            "task_id": job.get("task_id"),
            "stage": "subtitle",
            "file_path": video_path or output_path,
            "action": "subtitle",
            "outputs": outputs,
            "summary": "字幕处理完成",
        },
    )
    service.toast(
        "success",
        "字幕处理完成",
        f"字幕已保存至：{output_path}" if output_path else "字幕处理完成",
    )
    auto_continue = bool(job.get("auto_continue"))
    terminal_stage = "done" if auto_continue and not cfg.need_video.value else "subtitle_ready"
    service.update_state(
        busy=False,
        stage=terminal_stage,
        task_id=None if terminal_stage == "done" else job.get("task_id"),
        video_path=video_path,
        subtitle_path=output_path or job.get("subtitle_path"),
        subtitle_loaded=True,
        subtitle_processing=False,
        output_paths=[path for path in output_paths if path],
    )
    if terminal_stage == "done":
        service.workflow["task_id"] = None
        service.workflow["subtitle_path"] = output_path or job.get("subtitle_path")
        _release_job(service, job)
        return
    if auto_continue and cfg.need_video.value:
        _release_job(service, job)
        try:
            _begin_export(service, video_path, output_path, from_auto=True)
        except Exception as exc:
            traceback.print_exc()
            service.emit_event(
                "task.error",
                {
                    "task_id": job.get("task_id"),
                    "stage": "synthesis",
                    "file_path": video_path,
                    "message": str(exc),
                },
            )
            service.update_state(busy=False, stage="error", subtitle_processing=False)
            service.toast("error", "导出失败", str(exc))
        return
    _release_job(service, job)


def handle_start(service, params):
    source = optional_str(params, "source")
    if source is not None:
        source = source.strip().strip('"')
    if not source:
        source = service.workflow.get("prepared_source") or service.state.get("source")
    if not isinstance(source, str) or not source.strip():
        raise BridgeError("INVALID_PARAMS", "缺少 source 参数")
    source = source.strip().strip('"')
    audio_index = optional_int(params, "audio_track_index", default=0, minimum=0)
    if service.state.get("busy"):
        raise BridgeError("BUSY", "当前有活动任务")
    mode = _current_mode(service)
    if not is_url(source):
        source = absolute_path(source)
        if not Path(source).is_file():
            raise BridgeError(
                "FILE_NOT_FOUND", f"文件不存在: {source}", {"path": source}
            )
        if is_audio_path(source):
            _disable_need_video_for_audio(service)
    task_id = generate_task_id()
    output_dir = str(cfg.output_dir.value)
    job = {
        "task_id": task_id,
        "source": source,
        "stage": None,
        "thread": None,
        "cancelled": False,
        "mode": mode,
        "auto_continue": mode == "auto",
        "audio_track_index": audio_index,
        "output_dir": output_dir,
    }
    service.workflow.update(
        {
            "task_id": task_id,
            "source": source,
            "video_path": None if is_url(source) else source,
            "audio_track_index": audio_index,
            "output_dir": output_dir,
            "job": job,
        }
    )
    try:
        if is_url(source):
            service.update_state(
                busy=True,
                stage="downloading",
                task_id=task_id,
                source=source,
                video_path=None,
                subtitle_path=None,
                subtitle_loaded=False,
                subtitle_processing=False,
                output_paths=[],
            )
            _start_download(service, job)
            return {"task_id": task_id, "stage": "downloading", "mode": mode}
        service.update_state(
            busy=True,
            stage="transcribing",
            task_id=task_id,
            source=source,
            video_path=source,
            subtitle_path=None,
            subtitle_loaded=False,
            subtitle_processing=False,
            output_paths=[],
        )
        _start_transcribe(service, job, source)
        return {"task_id": task_id, "stage": "transcribing", "mode": mode}
    except Exception as exc:
        traceback.print_exc()
        job["cancelled"] = True
        _release_job(service, job)
        service.workflow["thread"] = None
        service.update_state(busy=False, stage="error", subtitle_processing=False)
        raise BridgeError("INTERNAL", f"任务启动失败: {exc}") from exc


def handle_start_subtitle(service, params):
    path = optional_str(params, "path")
    video = optional_str(params, "video_path")
    if path is not None:
        path = path.strip().strip('"')
        if not path:
            raise BridgeError("INVALID_PARAMS", "path 不能为空")
    if service.state.get("busy"):
        raise BridgeError("BUSY", "当前有活动任务")
    if path:
        abs_subtitle = absolute_path(path)
    else:
        current = service.state.get("subtitle_path") or getattr(
            subtitle_interface(service), "subtitle_path", None
        )
        if not current:
            raise BridgeError("INVALID_PARAMS", "请先加载字幕文件")
        abs_subtitle = absolute_path(current)
    if not Path(abs_subtitle).is_file():
        raise BridgeError(
            "FILE_NOT_FOUND", f"字幕文件不存在: {abs_subtitle}", {"path": abs_subtitle}
        )
    if video is not None:
        video = video.strip().strip('"')
        if not video:
            raise BridgeError("INVALID_PARAMS", "video_path 不能为空")
        abs_video = absolute_path(video)
        if not Path(abs_video).is_file():
            raise BridgeError(
                "FILE_NOT_FOUND", f"视频文件不存在: {abs_video}", {"path": abs_video}
            )
    else:
        current_video = service.state.get("video_path") or service.workflow.get("video_path")
        abs_video = current_video if current_video and Path(current_video).is_file() else None
    task_id = service.state.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        task_id = generate_task_id()
    mode = _current_mode(service)
    job = {
        "task_id": task_id,
        "source": service.state.get("source"),
        "mode": mode,
        "auto_continue": mode == "auto",
        "stage": "subtitle",
        "thread": None,
        "cancelled": False,
    }
    _begin_subtitle(service, job, abs_subtitle, abs_video)
    return {"task_id": task_id}


def _resolve_synthesis_paths(service, params):
    video_param = optional_str(params, "video_path")
    subtitle_param = optional_str(params, "subtitle_path")
    if subtitle_param is not None:
        subtitle_param = subtitle_param.strip().strip('"')
        if not subtitle_param:
            raise BridgeError("INVALID_PARAMS", "subtitle_path 不能为空")
        subtitle = absolute_path(subtitle_param)
    else:
        current = service.state.get("subtitle_path") or service.workflow.get("subtitle_path")
        if not current:
            raise BridgeError("INVALID_PARAMS", "缺少字幕文件")
        subtitle = absolute_path(current)
    if not Path(subtitle).is_file():
        raise BridgeError(
            "FILE_NOT_FOUND", f"字幕文件不存在: {subtitle}", {"path": subtitle}
        )
    if video_param is not None:
        video_param = video_param.strip().strip('"')
        if not video_param:
            raise BridgeError("INVALID_PARAMS", "video_path 不能为空")
        video = absolute_path(video_param)
        if not Path(video).is_file():
            raise BridgeError(
                "FILE_NOT_FOUND", f"视频文件不存在: {video}", {"path": video}
            )
    else:
        current = service.state.get("video_path") or service.workflow.get("video_path")
        video = absolute_path(current) if current and Path(current).is_file() else None
    if cfg.need_video.value and not video:
        raise BridgeError("INVALID_PARAMS", "缺少视频文件")
    return video, subtitle


def _begin_export(service, video_path, subtitle_path, from_auto=False):
    task_id = service.state.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        task_id = generate_task_id()
    if not cfg.need_video.value:
        service.update_state(
            busy=False,
            stage="done",
            task_id=None,
            video_path=video_path or service.state.get("video_path"),
            subtitle_path=subtitle_path,
            subtitle_processing=False,
            output_paths=[subtitle_path],
        )
        service.workflow["task_id"] = None
        service.workflow["subtitle_path"] = subtitle_path
        if from_auto:
            service.toast("info", "仅输出字幕", "当前配置不生成视频，已保留字幕文件。")
        return {"started": False, "skipped": True, "output_path": subtitle_path}
    interface = service.window.homeInterface.video_synthesis_interface
    task = TaskFactory.create_synthesis_task(
        video_path or "",
        subtitle_path,
        need_next_task=False,
        task_id=task_id,
        output_dir=_output_dir_for(service, video_path),
    )
    can_start, overwrite_existing = interface._confirm_overwrite(task)
    if not can_start:
        if from_auto:
            service.toast("warning", "已取消导出", "现有文件未修改")
        return {
            "started": False,
            "cancelled": True,
            "output_path": task.output_path,
        }
    job = {
        "task_id": task_id,
        "stage": "synthesis",
        "thread": None,
        "task": task,
        "cancelled": False,
        "source": service.state.get("source"),
    }
    thread = VideoSynthesisThread(task, overwrite_existing=overwrite_existing)
    job["thread"] = thread
    service.workflow.update(
        {
            "task_id": task_id,
            "job": job,
            "thread": thread,
            "video_path": video_path,
            "subtitle_path": subtitle_path,
        }
    )
    service.update_state(
        busy=True,
        stage="exporting",
        task_id=task_id,
        video_path=video_path,
        subtitle_path=subtitle_path,
        subtitle_processing=False,
        output_paths=[],
    )
    try:
        connect_to_main(
            service,
            thread.progress,
            lambda value, message: _on_synthesis_progress(service, job, value, message),
        )
        connect_to_main(
            service,
            thread.finished,
            lambda finished: _on_synthesis_finished(service, job, finished),
        )
        connect_to_main(
            service, thread.error, lambda message: _on_synthesis_error(service, job, message)
        )
        thread.start()
    except Exception as exc:
        traceback.print_exc()
        job["cancelled"] = True
        _release_job(service, job)
        service.workflow["thread"] = None
        service.update_state(busy=False, stage="error", subtitle_processing=False)
        raise BridgeError("INTERNAL", f"导出启动失败: {exc}") from exc
    return {"started": True, "task_id": task_id, "output_path": task.output_path}


def handle_start_synthesis(service, params):
    if service.state.get("busy"):
        raise BridgeError("BUSY", "当前有活动任务")
    video, subtitle = _resolve_synthesis_paths(service, params)
    return _begin_export(service, video, subtitle, from_auto=False)


def _on_synthesis_progress(service, job, value, message):
    if job.get("cancelled"):
        return
    task = job.get("task")
    service.emit_event(
        "task.progress",
        {
            "task_id": job.get("task_id"),
            "stage": "synthesis",
            "file_path": getattr(task, "video_path", None) or service.state.get("video_path"),
            "percent": _percent(value),
            "message": str(message or ""),
        },
    )


def _on_synthesis_finished(service, job, task):
    if job.get("cancelled"):
        return
    task = task or job.get("task")
    output_path = getattr(task, "output_path", None)
    video_path = getattr(task, "video_path", None) or job.get("video_path")
    subtitle_path = getattr(task, "subtitle_path", None) or job.get("subtitle_path")
    outputs = [{"kind": "video", "path": output_path}] if output_path else []
    service.emit_event(
        "task.finished",
        {
            "task_id": job.get("task_id"),
            "stage": "synthesis",
            "file_path": video_path,
            "action": "synthesis",
            "outputs": outputs,
            "summary": "导出完成",
        },
    )
    service.update_state(
        busy=False,
        stage="done",
        task_id=None,
        video_path=video_path,
        subtitle_path=subtitle_path,
        subtitle_processing=False,
        output_paths=[output_path] if output_path else [],
    )
    service.workflow["task_id"] = None
    service.workflow["video_path"] = video_path
    service.workflow["subtitle_path"] = subtitle_path
    _release_job(service, job)


def _on_synthesis_error(service, job, message):
    if job.get("cancelled"):
        return
    task = job.get("task")
    _emit_error(
        service,
        job,
        "synthesis",
        getattr(task, "video_path", None) or service.state.get("video_path"),
        message,
        "导出失败",
    )


def handle_cancel(service, params):
    task_id = optional_str(params, "task_id")
    if task_id is not None and not task_id.strip():
        raise BridgeError("INVALID_PARAMS", "task_id 不能为空")
    previous_stage = service.state.get("stage")
    job = service.workflow.get("job")
    if job is None:
        fallback = getattr(service, "subtitle_job", None)
        if isinstance(fallback, dict) and fallback.get("thread") is not None:
            job = fallback
    if job is None or job.get("thread") is None:
        return {
            "cancelled": False,
            "stage": previous_stage,
            "reason": "当前没有可取消的任务",
        }
    if task_id is not None and job.get("task_id") and task_id != job.get("task_id"):
        return {"cancelled": False, "stage": previous_stage, "reason": "当前任务不匹配"}
    thread = job.get("thread")
    if hasattr(thread, "isRunning") and not thread.isRunning():
        return {
            "cancelled": False,
            "stage": previous_stage,
            "reason": "当前没有可取消的任务",
        }
    stage = job.get("stage")
    if stage not in ("download", "transcribe", "subtitle", "synthesis"):
        state_stage = service.state.get("stage")
        stage = {
            "downloading": "download",
            "transcribing": "transcribe",
            "subtitle_processing": "subtitle",
            "exporting": "synthesis",
        }.get(state_stage, "transcribe")
    job["cancelled"] = True
    can_stop = hasattr(thread, "stop") and callable(thread.stop)
    if can_stop:
        try:
            if job.get("mode") == "process":
                interface = subtitle_interface(service)
                if (
                    getattr(interface, "subtitle_optimization_thread", None) is thread
                    and hasattr(interface, "cancel_optimization")
                ):
                    interface.cancel_optimization()
                else:
                    thread.stop()
            else:
                thread.stop()
        except Exception:
            traceback.print_exc()
            can_stop = False
    service.update_state(busy=False, stage="cancelled", subtitle_processing=False)
    service.emit_event(
        "task.cancelled",
        {"task_id": job.get("task_id"), "stage": stage},
    )
    _release_job(service, job)
    if can_stop:
        return {"cancelled": True, "stage": "cancelled"}
    return {
        "cancelled": False,
        "stage": "cancelled",
        "reason": "当前线程不支持立即停止，已忽略后续结果",
    }


HANDLERS = {
    "workflow.prepare": handle_prepare,
    "workflow.start": handle_start,
    "workflow.start_subtitle": handle_start_subtitle,
    "workflow.start_synthesis": handle_start_synthesis,
    "workflow.cancel": handle_cancel,
}

"""One authenticated desktop account per process, including worker threads."""

import dataclasses
import json
import logging

_current = None


def current_user():
    return _current


def activate(user):
    global _current
    from videocaptioner import config

    config.activate_profile(user.user_id)
    _current = user
    from .common import clean_settings

    values = clean_settings(user.preferences())
    config.SETTINGS_PATH.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")


def deactivate():
    global _current
    user, _current = _current, None
    if user:
        user.logout()


def register_task(task, stage):
    """Called when a real worker is created, never for output path previews."""
    if _current is None:
        return
    source = (
        getattr(task, "file_path", None)
        or getattr(task, "video_path", None)
        or getattr(task, "subtitle_path", None)
    )
    if not source:
        return
    try:
        parameters = dataclasses.asdict(task) if dataclasses.is_dataclass(task) else {}
        project_id = _current.register_task(task.task_id, stage, source, parameters)
        if project_id:
            subtitle = getattr(task, "subtitle_path", None)
            if subtitle:
                _current.add_file(project_id, subtitle, "input")
    except Exception:
        logging.getLogger(__name__).exception("任务信息写入数据库失败")


def record_event(entry):
    if _current is not None:
        try:
            _current.record_event(entry)
        except Exception:
            logging.getLogger(__name__).exception("运行记录写入数据库失败")

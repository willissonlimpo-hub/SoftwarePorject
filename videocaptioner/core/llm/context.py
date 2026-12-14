"""Isolated task context with explicit propagation to worker pools."""
import uuid
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, replace
from typing import Optional


@dataclass(frozen=True)
class TaskContext:
    task_id: str
    file_name: str
    stage: str
    operation_id: str = ""
    usage_tracker: object = None


_current_context: ContextVar[Optional[TaskContext]] = ContextVar("subtitle_task", default=None)


def generate_task_id() -> str:
    return uuid.uuid4().hex[:8]


def set_task_context(task_id: str, file_name: str, stage: str) -> None:
    _current_context.set(TaskContext(task_id, file_name, stage))


def get_task_context() -> Optional[TaskContext]:
    return _current_context.get()


def update_stage(stage: str) -> None:
    ctx = get_task_context()
    if ctx:
        _current_context.set(replace(ctx, stage=stage, operation_id="", usage_tracker=None))


def clear_task_context() -> None:
    _current_context.set(None)


def submit_with_context(executor, fn, *args, **kwargs):
    """A new copied context per submission, safe for parallel tasks."""
    return executor.submit(copy_context().run, fn, *args, **kwargs)

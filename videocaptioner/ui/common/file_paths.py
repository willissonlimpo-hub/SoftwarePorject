"""Paths shared by the task factory and file-location UI."""

from pathlib import Path

from videocaptioner.core.entities import TranscribeOutputFormatEnum
from videocaptioner.core.utils.output_names import source_name


def absolute_path(value):
    return str(Path(str(value)).expanduser().resolve())


def result_directory(source, output_dir=None):
    from videocaptioner.ui.common.config import cfg

    return Path(absolute_path(output_dir or cfg.output_dir.value)) / source_name(source)


def transcription_outputs(task):
    """Use the same ordered format list for the preview and the writer."""
    fmt = task.transcribe_config.output_format
    formats = (
        [
            item.value.lower()
            for item in TranscribeOutputFormatEnum
            if item != TranscribeOutputFormatEnum.ALL
        ]
        if fmt == TranscribeOutputFormatEnum.ALL
        else [fmt.value.lower()]
    )
    if task.need_next_task:
        formats.insert(0, "srt")
    return [str(Path(task.output_path).with_suffix("." + ext)) for ext in dict.fromkeys(formats)]


def subtitle_outputs(task):
    paths = [str(task.output_path)]
    if task.need_next_task and task.video_path:
        paths.extend(str(Path(task.output_path).with_suffix(ext)) for ext in (".srt", ".ass"))
    return list(dict.fromkeys(paths))

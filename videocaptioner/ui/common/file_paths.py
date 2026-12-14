"""Paths shared by the task factory and file-location UI."""

from pathlib import Path

from videocaptioner.core.entities import TranscribeOutputFormatEnum


def absolute_path(value):
    return str(Path(str(value)).expanduser().resolve())


def result_directory(source, output_dir=None):
    from videocaptioner.ui.common.config import cfg

    return Path(absolute_path(output_dir or cfg.output_dir.value)) / Path(source).stem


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
    from videocaptioner.core.entities import SubtitleLayoutEnum

    paths = [str(task.output_path)]
    if task.need_next_task and task.video_path:
        folder = Path(task.output_path).parent
        name = Path(task.video_path).stem
        paths.extend(str(folder / (name + ext)) for ext in (".srt", ".ass"))
        if task.subtitle_config.need_translate:
            paths.extend(
                str(folder / f"{name}-{layout.value}.srt") for layout in SubtitleLayoutEnum
            )
    return list(dict.fromkeys(paths))

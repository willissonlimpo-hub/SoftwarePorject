import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(
    Path(sys.prefix) / "Lib/site-packages/PyQt5/Qt5/plugins"
)

import pytest
from PyQt5.QtWidgets import QApplication

from videocaptioner.core.asr.asr_data import ASRData, ASRDataSeg
from videocaptioner.core.entities import BatchTaskType, TranscribeOutputFormatEnum
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import (
    absolute_path,
    subtitle_outputs,
    transcription_outputs,
)
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.batch_process_thread import BatchProcessThread, BatchTask
from videocaptioner.ui.thread.subtitle_thread import SubtitleThread
from videocaptioner.ui.thread.transcript_thread import TranscriptThread
from videocaptioner.ui.thread.video_synthesis_thread import VideoSynthesisThread


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    from qfluentwidgets import qconfig
    monkeypatch.setattr(qconfig, "save", lambda: None)
    values = {
        "output_dir": str(tmp_path / "结果 目录"),
        "need_split": False,
        "need_optimize": False,
        "need_translate": False,
        "need_video": True,
        "soft_subtitle": False,
        "transcribe_output_format": TranscribeOutputFormatEnum.SRT,
    }
    for name, value in values.items():
        monkeypatch.setattr(getattr(cfg, name), "value", value)
    monkeypatch.setattr(cfg, "save", lambda: None)


@pytest.fixture
def media(tmp_path):
    source = tmp_path / "原始文件" / "课程 01.mp4"
    source.parent.mkdir()
    source.touch()
    return source


@pytest.fixture
def captions():
    return ASRData([ASRDataSeg(text="Hello, world", start_time=0, end_time=1250)])


@pytest.mark.parametrize("fmt", list(TranscribeOutputFormatEnum))
@pytest.mark.parametrize("pipeline", [False, True])
def test_transcription_preview_matches_written_files(media, captions, fmt, pipeline, monkeypatch):
    import videocaptioner.ui.thread.transcript_thread as module

    cfg.transcribe_output_format.value = fmt
    task = TaskFactory.create_transcribe_task(str(media), need_next_task=pipeline)
    expected = transcription_outputs(task)
    errors = []
    worker = TranscriptThread(task)
    worker.error.connect(errors.append)
    monkeypatch.setattr(module, "video2audio", lambda *a, **k: True)
    monkeypatch.setattr(module, "transcribe", lambda *a, **k: captions)
    worker.run()
    assert not errors
    assert all(Path(path).is_file() for path in expected)
    assert task.output_path == expected[0]
    assert Path(task.output_path).parent == Path(cfg.output_dir.value) / media.stem
    assert list(media.parent.iterdir()) == [media]
    if fmt in (TranscribeOutputFormatEnum.VTT, TranscribeOutputFormatEnum.ALL):
        vtt = Path(expected[0]).with_suffix(".vtt").read_text(encoding="utf-8")
        assert vtt.startswith("WEBVTT\n\n")
        assert "00:00:00.000 --> 00:00:01.250" in vtt
        assert "Hello, world" in vtt


def test_downloaded_subtitles_export_to_selected_root(media, captions):
    folder = media.parent / "subtitle"
    folder.mkdir()
    source = folder / "【下载字幕】课程.srt"
    captions.save(str(source))
    original = source.read_bytes()
    task = TaskFactory.create_transcribe_task(str(media), need_next_task=True)
    expected = transcription_outputs(task)
    assert TranscriptThread(task)._check_downloaded_subtitle()
    assert task.output_path == expected[0]
    assert all(Path(p).exists() for p in expected)
    assert source.read_bytes() == original


@pytest.mark.parametrize("pipeline", [False, True])
def test_subtitle_outputs_preserve_input(media, captions, pipeline):
    source = media.with_suffix(".srt")
    captions.save(str(source))
    original = source.read_bytes()
    task = TaskFactory.create_subtitle_task(
        str(source), str(media) if pipeline else None, need_next_task=pipeline
    )
    worker = SubtitleThread(task)
    worker.input_data = ASRData(
        [ASRDataSeg(text="Edited text", start_time=0, end_time=2000)]
    ).to_json()
    errors = []
    worker.error.connect(errors.append)
    worker.run()
    assert not errors
    assert all(Path(p).is_file() for p in subtitle_outputs(task))
    assert source.read_bytes() == original
    assert "Edited text" in Path(task.output_path).read_text(encoding="utf-8")
    assert not media.with_suffix(".ass").exists()


def test_batch_root_frozen_and_results_use_actual_paths(media, captions):
    batch = BatchTask(str(media), BatchTaskType.FULL_PROCESS)
    root = batch.output_dir
    cfg.output_dir.value += "-changed"
    trans = TaskFactory.create_transcribe_task(str(media), need_next_task=True, output_dir=root)
    TranscriptThread(trans)._save_outputs(captions)
    sub = TaskFactory.create_subtitle_task(
        trans.output_path, str(media), need_next_task=True, output_dir=root
    )
    video = TaskFactory.create_synthesis_task(str(media), sub.output_path, output_dir=root)
    assert (
        Path(trans.output_path).parent
        == Path(sub.output_path).parent
        == Path(video.output_path).parent
    )
    assert Path(video.output_path).is_relative_to(root)
    manager = BatchProcessThread()
    received = []
    manager.task_results.connect(lambda source, paths: received.extend(paths))
    manager._record_outputs(batch, trans)
    assert received == transcription_outputs(trans)
    assert all(Path(p).is_file() for p in received)


@pytest.mark.parametrize("need_video", [False, True])
def test_synthesis_output_and_skip(media, captions, need_video, monkeypatch):
    import videocaptioner.ui.thread.video_synthesis_thread as module

    source = media.with_suffix(".srt")
    captions.save(str(source))
    cfg.need_video.value = need_video
    task = TaskFactory.create_synthesis_task(str(media), str(source))
    called = []

    def render(**kwargs):
        called.append(kwargs["output_path"])
        Path(kwargs["output_path"]).write_bytes(b"test-video")

    monkeypatch.setattr(module, "add_subtitles_with_style", render)
    worker = VideoSynthesisThread(task)
    errors = []
    worker.error.connect(errors.append)
    worker.run()
    assert not errors
    assert Path(task.output_path).is_file() == need_video
    assert bool(called) == need_video
    assert source.is_file()


def test_panel_lists_all_outputs(qapp, tmp_path, monkeypatch):
    import videocaptioner.ui.components.file_location_panel as module
    from videocaptioner.ui.components.file_location_panel import FileLocationPanel

    panel = FileLocationPanel()
    paths = [str(tmp_path / "输出" / "a.srt"), str(tmp_path / "输出" / "a.ass")]
    panel.set_outputs(paths)
    assert panel.result_selector.count() == 2
    panel.result_selector.setCurrentIndex(1)
    assert panel.output_edit.text() == absolute_path(paths[1])
    opened = []
    monkeypatch.setattr(module, "open_folder", opened.append)
    panel.open_output()
    assert opened == [str(Path(paths[1]).parent)]
    assert Path(opened[0]).is_dir()
    panel.deleteLater()


def test_standalone_subtitle_location(qapp, media, captions):
    from videocaptioner.ui.view.subtitle_interface import SubtitleInterface

    source = media.with_suffix(".srt")
    captions.save(str(source))
    page = SubtitleInterface()
    page.load_subtitle_file(str(source))
    assert page.locations.inputs == [str(source)]
    assert page.locations.outputs[0] == absolute_path(
        TaskFactory.create_subtitle_task(str(source)).output_path
    )
    page.deleteLater()


def test_batch_page_displays_paths(qapp, media):
    from videocaptioner.ui.view.batch_process_interface import BatchProcessInterface

    page = BatchProcessInterface()
    page.add_task_to_table(str(media))
    assert page.task_table.item(0, 3).text() == str(media)
    expected = absolute_path(page.preview_outputs(str(media))[0])
    assert page.task_table.item(0, 4).text() == expected
    assert page.locations.outputs[0] == expected
    page.deleteLater()


def test_synthesis_page_reports_subtitle_when_skipped(qapp, media, captions):
    from videocaptioner.ui.view.video_synthesis_interface import VideoSynthesisInterface

    source = media.with_suffix(".srt")
    captions.save(str(source))
    cfg.need_video.value = False
    task = TaskFactory.create_synthesis_task(str(media), str(source))
    page = VideoSynthesisInterface()
    page.set_task(task)
    assert page.locations.outputs == [str(source)]
    page.on_video_synthesis_finished(task)
    assert page.locations.outputs == [str(source)]
    assert "未生成视频" in page.locations.hint.text()
    page.deleteLater()


def test_single_output_filename_remains_visible(qapp, tmp_path):
    from videocaptioner.ui.components.file_location_panel import FileLocationPanel

    panel = FileLocationPanel()
    result = tmp_path / "很长的结果目录" / "课程字幕.srt"
    panel.set_outputs([str(result)], note="自定义说明")
    assert result.name in panel.hint.text()
    assert panel.output_edit.cursorPosition() == len(panel.output_edit.text())
    panel.deleteLater()


def test_synthesis_completed_location_survives_settings_change(qapp, media, captions):
    from videocaptioner.ui.view.video_synthesis_interface import VideoSynthesisInterface

    source = media.with_suffix(".srt")
    captions.save(str(source))
    task = TaskFactory.create_synthesis_task(str(media), str(source))
    page = VideoSynthesisInterface()
    page.set_task(task)
    page.on_video_synthesis_finished(task)
    original = page.locations.outputs[:]
    cfg.output_dir.value += "-new"
    page._settings_changed()
    assert page.locations.outputs == original
    assert page._locations_complete
    page.deleteLater()

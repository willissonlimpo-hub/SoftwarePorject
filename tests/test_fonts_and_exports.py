"""Regression tests for imported fonts, readable output names and subtitle tracks."""
import os
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(Path(sys.prefix) / "Lib/site-packages/PyQt5/Qt5/plugins")

from PyQt5.QtCore import QUrl
from PyQt5.QtWidgets import QApplication

from videocaptioner.core.entities import SubtitleLayoutEnum, SubtitleRenderModeEnum
from videocaptioner.core.subtitle import font_utils
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.task_factory import TaskFactory


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    from qfluentwidgets import qconfig
    monkeypatch.setattr(cfg, "save", lambda: None)
    monkeypatch.setattr(qconfig, "save", lambda: None)
    for key, value in {"output_dir": str(tmp_path / "results"), "need_video": True,
                       "need_translate": False, "soft_subtitle": False,
                       "subtitle_render_mode": SubtitleRenderModeEnum.ASS_STYLE}.items():
        monkeypatch.setattr(getattr(cfg, key), "value", value)
    monkeypatch.setattr(font_utils, "FONTS_PATH", tmp_path / "fonts")
    font_utils.clear_font_cache()
    yield
    font_utils.clear_font_cache()


def test_font_import_is_persistent_deduplicated_and_loadable(tmp_path):
    import shutil
    source = tmp_path / "a.TTF"
    shutil.copyfile(Path(os.environ["WINDIR"]) / "Fonts/arial.ttf", source)
    first = font_utils.import_font_file(source)
    second = font_utils.import_font_file(source)
    assert first == second
    source.unlink()
    assert len(list(font_utils.FONTS_PATH.iterdir())) == 1
    assert first[0]["name"] in [f["name"] for f in font_utils.get_builtin_fonts()]
    font = font_utils.get_font(24, first[0]["name"])
    assert font.getname()[0] == first[0]["name"]
    assert font_utils.get_ass_to_pil_ratio(first[0]["name"]) > 0


def test_invalid_font_does_not_pollute_library(tmp_path):
    source = tmp_path / "broken.ttf"
    source.write_bytes(b"not a font")
    with pytest.raises(ValueError):
        font_utils.import_font_file(source)
    assert not font_utils.FONTS_PATH.exists()


def test_collection_discovers_each_face():
    source = Path(os.environ["WINDIR"]) / "Fonts/msyh.ttc"
    faces = font_utils.import_font_file(source)
    assert len(faces) >= 1
    assert len({f["index"] for f in faces}) == len(faces)
    for face in faces:
        assert font_utils.get_font(16, face["name"]).getbbox("字幕")


@pytest.mark.parametrize("translated,layout,expected", [
    (False, SubtitleLayoutEnum.ONLY_TRANSLATE, "课程_字幕_原文.srt"),
    (True, SubtitleLayoutEnum.ORIGINAL_ON_TOP, "课程_字幕_双语-原文在上-简体中文.srt"),
    (True, SubtitleLayoutEnum.ONLY_TRANSLATE, "课程_字幕_译文-简体中文.srt"),
])
def test_subtitle_name_describes_actual_content(tmp_path, translated, layout, expected, monkeypatch):
    from videocaptioner.core.translate.types import TargetLanguage
    monkeypatch.setattr(cfg.need_translate, "value", translated)
    monkeypatch.setattr(cfg.subtitle_layout, "value", layout)
    monkeypatch.setattr(cfg.target_language, "value", TargetLanguage.SIMPLIFIED_CHINESE)
    trans = TaskFactory.create_transcribe_task(str(tmp_path / "课程.mp4"), need_next_task=True)
    assert Path(trans.output_path).name == "课程_转录原文.srt"
    task = TaskFactory.create_subtitle_task(trans.output_path)
    assert Path(task.output_path).name == expected
    assert Path(task.output_path).parent.name == "课程"


@pytest.mark.parametrize("soft,mode,suffix", [
    (True, SubtitleRenderModeEnum.ASS_STYLE, "软字幕"),
    (False, SubtitleRenderModeEnum.ASS_STYLE, "压制字幕-ASS"),
    (False, SubtitleRenderModeEnum.ROUNDED_BG, "压制字幕-圆角背景"),
])
def test_video_names_distinguish_export_modes(tmp_path, monkeypatch, soft, mode, suffix):
    monkeypatch.setattr(cfg.soft_subtitle, "value", soft)
    monkeypatch.setattr(cfg.subtitle_render_mode, "value", mode)
    task = TaskFactory.create_synthesis_task(str(tmp_path / "课程.mp4"), str(tmp_path / "课程.srt"))
    assert Path(task.output_path).name == "课程_视频_" + suffix + ".mp4"


def test_soft_export_explicitly_maps_new_subtitle_and_all_audio(tmp_path, monkeypatch):
    from videocaptioner.core.utils import video_utils
    video = tmp_path / "source.mp4"
    video.touch()
    subtitle = tmp_path / "caption.srt"
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\nNew subtitle\n", encoding="utf-8")
    run = Mock()
    monkeypatch.setattr(video_utils.subprocess, "run", run)
    video_utils.add_subtitles(str(video), str(subtitle), str(tmp_path / "out.mp4"), soft_subtitle=True)
    command = run.call_args.args[0]
    maps = [command[i+1] for i, arg in enumerate(command) if arg == "-map"]
    assert maps == ["0:v:0", "0:a?", "1:s:0"]
    assert command[command.index("-c:s")+1] == "mov_text"
    assert command[command.index("-disposition:s:0")+1] == "default"


def test_export_preview_changes_with_mode_and_keeps_pipeline_directory(qapp, tmp_path):
    from videocaptioner.ui.view.video_synthesis_interface import VideoSynthesisInterface
    page = VideoSynthesisInterface()
    task = TaskFactory.create_synthesis_task(str(tmp_path / "课程.mp4"), str(tmp_path / "课程.srt"), need_next_task=True)
    page.set_task(task)
    page.subtitle_mode.setCurrentIndex(0)
    assert "_视频_软字幕.mp4" in page.locations.output_edit.text()
    page.close()


def test_play_result_opens_exported_video(qapp, tmp_path, monkeypatch):
    import types

    from videocaptioner.ui.view.video_synthesis_interface import VideoSynthesisInterface
    player = Mock()
    module = types.ModuleType("videocaptioner.ui.components.MyVideoWidget")
    module.MyVideoWidget = Mock(return_value=player)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    page = VideoSynthesisInterface()
    video = tmp_path / "课程_视频_软字幕.mp4"
    video.touch()
    page._result_path = str(video)
    page.play_result()
    player.setVideo.assert_called_once_with(QUrl.fromLocalFile(str(video)))
    player.play.assert_called_once()
    page.close()


def test_imported_family_appears_in_all_font_controls(qapp, tmp_path, monkeypatch):
    from videocaptioner.ui.view import subtitle_style_interface as module
    monkeypatch.setattr(module.SubtitleStyleInterface, "updatePreview", lambda self: None)
    page = module.SubtitleStyleInterface()
    family = page.import_fonts([str(Path(os.environ["WINDIR"]) / "Fonts/arial.ttf")])[0]
    for card in (page.assPrimaryFontCard, page.assSecondaryFontCard, page.roundedFontCard):
        assert card.comboBox.findText(family) >= 0
    page.close()

"""Output previews and overwrite checks must use the writer's path rules."""
from pathlib import Path

from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import subtitle_outputs
from videocaptioner.ui.task_factory import TaskFactory


class TestCreateSubtitleTask:
    def test_always_outputs_single_ass_regardless_of_next_task(self, tmp_path, monkeypatch):
        monkeypatch.setattr(cfg.output_dir, "value", str(tmp_path / "results"))
        source = tmp_path / "sample_转录原文.srt"
        video = tmp_path / "sample.mp4"
        manual = TaskFactory.create_subtitle_task(str(source), need_next_task=False)
        flow = TaskFactory.create_subtitle_task(str(source), video_path=str(video), need_next_task=True)
        assert manual.output_path == flow.output_path
        assert Path(manual.output_path).parent == tmp_path / "results" / "sample"
        assert Path(manual.output_path).suffix == ".ass"
        assert "_字幕_" in Path(manual.output_path).name
        assert subtitle_outputs(manual) == subtitle_outputs(flow) == [manual.output_path]
        assert Path(manual.output_path) != source


class TestSynthesisOutputPath:
    def test_create_synthesis_task_uses_shared_output_path(self, tmp_path, monkeypatch):
        monkeypatch.setattr(cfg.output_dir, "value", str(tmp_path / "results"))
        monkeypatch.setattr(cfg.soft_subtitle, "value", True)
        video, subtitle = tmp_path / "sample.mp4", tmp_path / "sample.ass"
        task = TaskFactory.create_synthesis_task(str(video), str(subtitle))
        expected = str(tmp_path / "results" / "sample" / "sample_视频_软字幕.mp4")
        assert TaskFactory.get_synthesis_output_path(str(video)) == expected
        assert task.output_path == expected

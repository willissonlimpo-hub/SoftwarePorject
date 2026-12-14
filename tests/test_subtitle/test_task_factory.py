"""Tests for TaskFactory task output paths."""

from pathlib import Path

from videocaptioner.config import APP_DISPLAY_NAME
from videocaptioner.ui.task_factory import TaskFactory


class TestCreateSubtitleTask:
    """Test subtitle task creation behavior."""

    def test_always_outputs_single_ass_regardless_of_next_task(self, tmp_path):
        source_path = tmp_path / "【原始字幕】sample-model-en.srt"
        video_path = tmp_path / "sample.mp4"

        manual_task = TaskFactory.create_subtitle_task(
            str(source_path), need_next_task=False
        )
        flow_task = TaskFactory.create_subtitle_task(
            str(source_path),
            video_path=str(video_path),
            need_next_task=True,
        )

        assert manual_task.output_path == flow_task.output_path
        assert Path(manual_task.output_path).parent == tmp_path
        assert Path(manual_task.output_path).suffix == ".ass"
        assert Path(manual_task.output_path).name.startswith("【样式字幕】")


class TestSynthesisOutputPath:
    """Test video synthesis output path generation."""

    def test_create_synthesis_task_uses_shared_output_path(self, tmp_path):
        video_path = tmp_path / "sample.mp4"
        subtitle_path = tmp_path / "sample.ass"

        task = TaskFactory.create_synthesis_task(
            str(video_path), str(subtitle_path)
        )

        expected_path = str(tmp_path / f"【{APP_DISPLAY_NAME}】sample.mp4")
        assert TaskFactory.get_synthesis_output_path(str(video_path)) == expected_path
        assert task.output_path == expected_path

"""Tests for VideoSynthesisThread."""

import os
from pathlib import Path

import pytest

import videocaptioner.ui.thread.video_synthesis_thread as video_synthesis_module
from tests.test_thread.conftest import run_thread_with_timeout
from videocaptioner.core.entities import SynthesisConfig, SynthesisTask
from videocaptioner.ui.thread.video_synthesis_thread import VideoSynthesisThread


@pytest.mark.integration
class TestVideoSynthesisThread:
    """Test suite for VideoSynthesisThread."""

    @pytest.fixture
    def base_config(self) -> SynthesisConfig:
        """Create base synthesis configuration."""
        return SynthesisConfig(
            soft_subtitle=False,
            need_video=True,
        )

    def test_synthesize_skip_video(
        self,
        sample_video_path: str,
        sample_subtitle_path: str,
        output_dir: str,
        base_config: SynthesisConfig,
        qapp,
    ):
        """Test synthesis with need_video=False."""
        base_config.need_video = False
        output_path = os.path.join(output_dir, "output_skip.mp4")
        task = SynthesisTask(
            video_path=sample_video_path,
            subtitle_path=sample_subtitle_path,
            synthesis_config=base_config,
            output_path=output_path,
        )

        thread = VideoSynthesisThread(task)
        results = run_thread_with_timeout(thread, timeout_ms=5000)

        assert results["error"] is None, "Thread should not error when skipping video"
        assert results["finished"], "Thread should finish successfully"
        assert not Path(output_path).exists(), "Output file should not be created"

    def test_synthesize_missing_video(
        self,
        sample_subtitle_path: str,
        output_dir: str,
        base_config: SynthesisConfig,
        qapp,
    ):
        """Test synthesis with missing video file."""
        output_path = os.path.join(output_dir, "output.mp4")
        task = SynthesisTask(
            video_path="/nonexistent/video.mp4",
            subtitle_path=sample_subtitle_path,
            synthesis_config=base_config,
            output_path=output_path,
        )

        thread = VideoSynthesisThread(task)
        results = run_thread_with_timeout(thread, timeout_ms=5000)

        assert results["error"] is not None, "Expected error for missing video"

    def test_synthesize_empty_paths(
        self, output_dir: str, base_config: SynthesisConfig, qapp
    ):
        """Test synthesis with empty paths."""
        output_path = os.path.join(output_dir, "output.mp4")
        task = SynthesisTask(
            video_path="",
            subtitle_path="",
            synthesis_config=base_config,
            output_path=output_path,
        )

        thread = VideoSynthesisThread(task)
        results = run_thread_with_timeout(thread, timeout_ms=5000)

        assert results["error"] is not None, "Expected error for empty paths"


class TestVideoSynthesisOverwriteGuard:
    """Test overwrite protection in VideoSynthesisThread."""

    @staticmethod
    def _task(
        tmp_path: Path,
        *,
        need_video: bool = True,
    ) -> tuple[SynthesisTask, Path]:
        output_path = tmp_path / "output.mp4"
        output_path.write_bytes(b"existing-video")
        config = SynthesisConfig(
            need_video=need_video,
            soft_subtitle=False,
        )
        task = SynthesisTask(
            video_path=str(tmp_path / "input.mp4"),
            subtitle_path=str(tmp_path / "input.srt"),
            output_path=str(output_path),
            synthesis_config=config,
        )
        return task, output_path

    def test_rejects_existing_output_by_default(self, tmp_path, qapp, monkeypatch):
        task, output_path = self._task(tmp_path)
        render_called = False

        def fake_render(*args, **kwargs):
            nonlocal render_called
            render_called = True

        monkeypatch.setattr(
            video_synthesis_module,
            "add_subtitles_with_style",
            fake_render,
        )
        results = run_thread_with_timeout(
            VideoSynthesisThread(task),
            timeout_ms=5000,
        )

        assert results["error"] is not None
        assert "输出文件已存在" in results["error"]
        assert not results["finished"]
        assert not render_called
        assert output_path.read_bytes() == b"existing-video"

    def test_allows_existing_output_when_authorized(
        self, tmp_path, qapp, monkeypatch
    ):
        task, _ = self._task(tmp_path)
        render_calls = []

        monkeypatch.setattr(
            video_synthesis_module.ASRData,
            "from_subtitle_file",
            staticmethod(lambda path: object()),
        )

        def fake_render(*args, **kwargs):
            render_calls.append(kwargs)

        monkeypatch.setattr(
            video_synthesis_module,
            "add_subtitles_with_style",
            fake_render,
        )
        results = run_thread_with_timeout(
            VideoSynthesisThread(task, overwrite_existing=True),
            timeout_ms=5000,
        )

        assert results["error"] is None
        assert results["finished"]
        assert len(render_calls) == 1

    def test_skips_overwrite_check_when_video_disabled(
        self, tmp_path, qapp, monkeypatch
    ):
        task, output_path = self._task(tmp_path, need_video=False)
        render_called = False

        def fake_render(*args, **kwargs):
            nonlocal render_called
            render_called = True

        monkeypatch.setattr(
            video_synthesis_module,
            "add_subtitles_with_style",
            fake_render,
        )
        results = run_thread_with_timeout(
            VideoSynthesisThread(task),
            timeout_ms=5000,
        )

        assert results["error"] is None
        assert results["finished"]
        assert not render_called
        assert output_path.read_bytes() == b"existing-video"

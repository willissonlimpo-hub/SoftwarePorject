"""Tests for SubtitleThread.

This module tests the subtitle processing thread which handles:
- Subtitle splitting (semantic and sentence-based)
- Subtitle optimization (via LLM)
- Subtitle translation (Google, LLM)
"""

import os
import tempfile
from pathlib import Path

import pytest
from PyQt5.QtCore import QEventLoop, QTimer

import videocaptioner.ui.thread.subtitle_thread as subtitle_thread_module
from videocaptioner.core.entities import (
    SubtitleConfig,
    SubtitleLayoutEnum,
    SubtitleTask,
    TranslatorServiceEnum,
)
from videocaptioner.core.llm.check_llm import get_available_models
from videocaptioner.core.translate.types import TargetLanguage
from videocaptioner.ui.thread.subtitle_thread import SubtitleThread

# Load environment variables


def get_test_model():
    """Get appropriate model for testing.

    Returns model from OPENAI_MODEL env var, or auto-detects from API.
    """
    # Check if model specified in environment
    env_model = os.getenv("OPENAI_MODEL")
    if env_model:
        return env_model

    # Auto-detect from API
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    api_key = os.getenv("OPENAI_API_KEY")

    if not api_key:
        return "gpt-4o-mini"  # Default fallback

    try:
        models = get_available_models(base_url, api_key)
        if models:
            return models[0]  # Return first available model
    except Exception:
        pass

    return "gpt-4o-mini"  # Default fallback


def run_thread_with_timeout(thread, timeout_ms=60000):
    """Run thread with timeout to prevent hanging tests.

    Args:
        thread: QThread to run
        timeout_ms: Timeout in milliseconds (default 60s)

    Returns:
        dict: Results from signal handlers
    """
    results = {}

    def on_finished(output_path, _):
        results["output"] = output_path

    def on_error(error_msg):
        results["error"] = error_msg

    def on_progress(percent, message):
        results["progress"] = (percent, message)

    def on_update(data):
        results["updates"] = results.get("updates", [])
        results["updates"].append(data)

    thread.finished.connect(on_finished)
    thread.error.connect(on_error)
    thread.progress.connect(on_progress)
    thread.update.connect(on_update)

    loop = QEventLoop()
    thread.finished.connect(loop.quit)
    thread.error.connect(loop.quit)

    # Timeout safety
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(timeout_ms)

    thread.start()
    loop.exec_()

    return results


@pytest.fixture
def subtitle_file():
    """Load test subtitle file from fixtures."""
    fixture_path = (
        Path(__file__).parent.parent / "fixtures" / "subtitle" / "sample_en.srt"
    )
    assert fixture_path.exists(), f"Fixture not found: {fixture_path}"
    return str(fixture_path)


@pytest.fixture
def output_dir():
    """Create temporary output directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield tmpdir


@pytest.fixture
def base_config():
    """Create base subtitle configuration."""
    return SubtitleConfig(
        need_split=False,
        need_optimize=False,
        need_translate=False,
        thread_num=2,
        batch_size=5,
    )


class TestSubtitleThreadSplit:
    """Test subtitle splitting functionality."""

    def test_split_sentence(
        self, subtitle_file, output_dir, base_config, mock_llm_client
    ):
        """Test sentence-based splitting (using mock LLM)."""
        config = base_config
        config.need_split = True
        config.max_word_count_cjk = 15
        config.max_word_count_english = 20
        config.llm_model = get_test_model()
        config.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        config.api_key = os.getenv("OPENAI_API_KEY")

        output_path = os.path.join(output_dir, "split_sentence.srt")
        task = SubtitleTask(
            subtitle_path=subtitle_file,
            subtitle_config=config,
            output_path=output_path,
        )
        thread = SubtitleThread(task)
        results = run_thread_with_timeout(thread)

        # Assertions
        assert "error" not in results, f"Thread failed: {results.get('error')}"
        assert "output" in results
        assert Path(results["output"]).exists()

    def test_split_semantic(
        self, subtitle_file, output_dir, base_config, mock_llm_client
    ):
        """Test semantic-based splitting (using mock LLM)."""
        config = base_config
        config.need_split = True
        config.llm_model = get_test_model()
        config.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        config.api_key = os.getenv("OPENAI_API_KEY")

        output_path = os.path.join(output_dir, "split_semantic.srt")
        task = SubtitleTask(
            subtitle_path=subtitle_file,
            subtitle_config=config,
            output_path=output_path,
        )
        thread = SubtitleThread(task)
        results = run_thread_with_timeout(thread)

        assert "error" not in results, f"Failed: {results.get('error')}"
        assert "output" in results


class TestSubtitleThreadOptimize:
    """Test subtitle optimization functionality."""

    def test_optimize_with_llm(
        self, subtitle_file, output_dir, base_config, mock_llm_client
    ):
        """Test LLM-based subtitle optimization (using mock LLM)."""
        config = base_config
        config.need_optimize = True
        config.llm_model = get_test_model()
        config.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        config.api_key = os.getenv("OPENAI_API_KEY")

        output_path = os.path.join(output_dir, "optimize.srt")
        task = SubtitleTask(
            subtitle_path=subtitle_file,
            subtitle_config=config,
            output_path=output_path,
        )
        thread = SubtitleThread(task)
        results = run_thread_with_timeout(thread)

        assert "error" not in results, f"Failed: {results.get('error')}"
        assert "output" in results
        assert "progress" in results


class TestSubtitleThreadTranslate:
    """Test subtitle translation functionality."""

    @pytest.mark.integration
    def test_translate_google(self, subtitle_file, output_dir, base_config):
        """Test Google Translate (free API)."""
        config = base_config
        config.need_translate = True
        config.translator_service = TranslatorServiceEnum.GOOGLE
        config.target_language = TargetLanguage.SIMPLIFIED_CHINESE

        output_path = os.path.join(output_dir, "translate_google.srt")
        task = SubtitleTask(
            subtitle_path=subtitle_file,
            subtitle_config=config,
            output_path=output_path,
        )
        thread = SubtitleThread(task)
        results = run_thread_with_timeout(thread)

        assert "error" not in results, f"Failed: {results.get('error')}"
        assert "output" in results
        # Note: updates may not be captured depending on timing
        if "updates" in results:
            assert len(results["updates"]) > 0

    @pytest.mark.integration
    def test_translate_llm(
        self, subtitle_file, output_dir, base_config, mock_llm_client
    ):
        """Test LLM translation (using mock LLM)."""
        config = base_config
        config.need_translate = True
        config.translator_service = TranslatorServiceEnum.OPENAI
        config.target_language = TargetLanguage.SIMPLIFIED_CHINESE
        config.llm_model = get_test_model()
        config.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        config.api_key = os.getenv("OPENAI_API_KEY")

        output_path = os.path.join(output_dir, "translate_llm.srt")
        task = SubtitleTask(
            subtitle_path=subtitle_file,
            subtitle_config=config,
            output_path=output_path,
        )
        thread = SubtitleThread(task)
        results = run_thread_with_timeout(thread)

        assert "error" not in results, f"Failed: {results.get('error')}"
        assert "output" in results


class TestSubtitleThreadFullPipeline:
    """Test complete subtitle processing pipeline."""

    def test_split_and_translate(
        self, subtitle_file, output_dir, base_config, mock_llm_client
    ):
        """Test split + translate pipeline (using mock LLM)."""
        config = base_config
        config.need_split = True
        config.need_translate = True
        config.translator_service = TranslatorServiceEnum.GOOGLE
        config.target_language = TargetLanguage.SIMPLIFIED_CHINESE
        config.llm_model = get_test_model()
        config.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        config.api_key = os.getenv("OPENAI_API_KEY")

        output_path = os.path.join(output_dir, "split_translate.srt")
        task = SubtitleTask(
            subtitle_path=subtitle_file,
            subtitle_config=config,
            output_path=output_path,
        )
        thread = SubtitleThread(task)
        results = run_thread_with_timeout(thread)

        assert "error" not in results, f"Failed: {results.get('error')}"
        assert "output" in results

    def test_optimize_and_translate(
        self, subtitle_file, output_dir, base_config, mock_llm_client
    ):
        """Test optimize + translate pipeline (using mock LLM)."""
        config = base_config
        config.need_optimize = True
        config.need_translate = True
        config.translator_service = TranslatorServiceEnum.OPENAI
        config.target_language = TargetLanguage.JAPANESE
        config.llm_model = get_test_model()
        config.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        config.api_key = os.getenv("OPENAI_API_KEY")

        output_path = os.path.join(output_dir, "optimize_translate.srt")
        task = SubtitleTask(
            subtitle_path=subtitle_file,
            subtitle_config=config,
            output_path=output_path,
        )
        thread = SubtitleThread(task)
        results = run_thread_with_timeout(thread)

        assert "error" not in results, f"Failed: {results.get('error')}"
        assert "output" in results


class TestSubtitleThreadOutput:
    """Test unified output behavior."""

    @pytest.fixture
    def fake_translator(self, monkeypatch):
        class FakeTranslator:
            def translate_subtitle(self, asr_data):
                for seg in asr_data.segments:
                    seg.translated_text = f"中文译文:{seg.text}"
                return asr_data

        monkeypatch.setattr(
            subtitle_thread_module,
            "create_translator_from_config",
            lambda *args, **kwargs: FakeTranslator(),
        )

    @staticmethod
    def _translation_config() -> SubtitleConfig:
        return SubtitleConfig(
            need_split=False,
            need_optimize=False,
            need_translate=True,
            translator_service=TranslatorServiceEnum.GOOGLE,
            target_language=TargetLanguage.SIMPLIFIED_CHINESE,
            subtitle_layout=SubtitleLayoutEnum.TRANSLATE_ON_TOP,
            thread_num=1,
            batch_size=1,
        )

    def test_full_flow_only_outputs_one_ass_and_keeps_raw_srt(
        self, tmp_path, fake_translator
    ):
        subtitle_dir = tmp_path / "subtitle"
        subtitle_dir.mkdir()
        raw_path = subtitle_dir / "【原始字幕】video-model-en.srt"
        output_path = subtitle_dir / "【样式字幕】video-model-en-google.ass"
        raw_content = (
            "1\n"
            "00:00:00,000 --> 00:00:01,000\n"
            "Hello world\n"
        )
        raw_path.write_text(raw_content, encoding="utf-8")

        task = SubtitleTask(
            subtitle_path=str(raw_path),
            video_path=str(tmp_path / "video.mp4"),
            output_path=str(output_path),
            subtitle_config=self._translation_config(),
            need_next_task=True,
        )
        results = run_thread_with_timeout(SubtitleThread(task))

        assert "error" not in results, f"Failed: {results.get('error')}"
        assert output_path.exists()
        assert raw_path.read_text(encoding="utf-8") == raw_content
        files = {path for path in tmp_path.rglob("*") if path.is_file()}
        assert files == {raw_path, output_path}
        ass_content = output_path.read_text(encoding="utf-8")
        assert "VideoCaptionerLayout: TRANSLATE_ON_TOP" in ass_content
        assert "中文译文:Hello world" in ass_content

    def test_initial_data_is_used_without_overwriting_source(
        self, tmp_path, fake_translator
    ):
        source_path = tmp_path / "external.srt"
        output_path = tmp_path / "【样式字幕】external-google.ass"
        source_content = (
            "1\n"
            "00:00:00,000 --> 00:00:01,000\n"
            "Original source\n"
        )
        source_path.write_text(source_content, encoding="utf-8")
        initial_data = {
            "1": {
                "start_time": 0,
                "end_time": 1000,
                "original_subtitle": "Edited text",
                "translated_subtitle": "",
            }
        }
        task = SubtitleTask(
            subtitle_path=str(source_path),
            output_path=str(output_path),
            subtitle_config=self._translation_config(),
        )
        results = run_thread_with_timeout(
            SubtitleThread(task, initial_data=initial_data)
        )

        assert "error" not in results, f"Failed: {results.get('error')}"
        assert output_path.exists()
        assert source_path.read_text(encoding="utf-8") == source_content
        files = {path for path in tmp_path.rglob("*") if path.is_file()}
        assert files == {source_path, output_path}
        ass_content = output_path.read_text(encoding="utf-8")
        assert "Edited text" in ass_content
        assert "中文译文:Edited text" in ass_content
        assert "Original source" not in ass_content


class TestSubtitleThreadError:
    """Test error handling."""

    def test_missing_file(self, output_dir, base_config):
        """Test handling of missing subtitle file."""
        task = SubtitleTask(
            subtitle_path="/nonexistent/file.srt", subtitle_config=base_config
        )
        thread = SubtitleThread(task)
        results = run_thread_with_timeout(thread, timeout_ms=5000)

        assert "error" in results
        assert "not" in results["error"].lower()

    def test_no_translator_service(self, subtitle_file, output_dir, base_config):
        """Test error when translation enabled but no service configured."""
        config = base_config
        config.need_translate = True
        config.translator_service = None

        task = SubtitleTask(subtitle_path=subtitle_file, subtitle_config=config)
        thread = SubtitleThread(task)
        results = run_thread_with_timeout(thread, timeout_ms=5000)

        assert "error" in results

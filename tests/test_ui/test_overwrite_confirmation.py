"""Tests for overwrite confirmation flows."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt5.QtWidgets import QApplication, QWidget

import videocaptioner.ui.view.batch_process_interface as batch_view_module
import videocaptioner.ui.view.video_synthesis_interface as video_view_module
from videocaptioner.core.entities import (
    BatchTaskStatus,
    BatchTaskType,
    SynthesisConfig,
    SynthesisTask,
)
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.components.OverwriteConfirmDialog import (
    OverwriteConfirmDialog,
)
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.batch_process_thread import BatchTask
from videocaptioner.ui.view.batch_process_interface import BatchProcessInterface
from videocaptioner.ui.view.video_synthesis_interface import VideoSynthesisInterface


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    yield app


@pytest.fixture(autouse=True)
def isolated_output_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg.output_dir, "value", str(tmp_path / "results"))
    monkeypatch.setattr(cfg.need_video, "value", True)


class FakeButton:
    def __init__(self):
        self.enabled = True

    def setEnabled(self, enabled: bool):
        self.enabled = enabled


class FakeProgress:
    def __init__(self):
        self.show_count = 0
        self.resume_count = 0
        self.reset_count = 0

    def show(self):
        self.show_count += 1

    def resume(self):
        self.resume_count += 1

    def reset(self):
        self.reset_count += 1


class FakeLabel:
    def __init__(self):
        self.text = ""

    def setText(self, text: str):
        self.text = text


class FakeSignal:
    def connect(self, slot):
        pass


@pytest.fixture
def fake_thread_cls(monkeypatch):
    class FakeThread:
        instances = []

        def __init__(self, task, overwrite_existing=False):
            self.task = task
            self.overwrite_existing = overwrite_existing
            self.started = False
            self.finished = FakeSignal()
            self.progress = FakeSignal()
            self.error = FakeSignal()
            FakeThread.instances.append(self)

        def start(self):
            self.started = True

    monkeypatch.setattr(video_view_module, "VideoSynthesisThread", FakeThread)
    return FakeThread


def _make_task(tmp_path: Path, *, existing: bool = True, need_video: bool = True):
    output_path = tmp_path / "output.mp4"
    if existing:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"existing-video")
    task = SynthesisTask(
        video_path=str(tmp_path / "input.mp4"),
        subtitle_path=str(tmp_path / "input.ass"),
        output_path=str(output_path),
        synthesis_config=SynthesisConfig(
            need_video=need_video,
            soft_subtitle=False,
        ),
    )
    return task, output_path


def _make_video_interface(task: SynthesisTask):
    interface = SimpleNamespace(
        task=task,
        synthesize_button=FakeButton(),
        progress_bar=FakeProgress(),
        status_label=FakeLabel(),
        create_task=lambda: task,
        on_video_synthesis_finished=lambda *args: None,
        on_video_synthesis_progress=lambda *args: None,
        on_video_synthesis_error=lambda *args: None,
        tr=lambda text: text,
    )
    interface._running = False
    interface.locations = SimpleNamespace(set_inputs=lambda *args: None, set_outputs=lambda *args: None, open_output=lambda: None)
    interface._set_running = lambda running: interface.synthesize_button.setEnabled(not running)
    interface._confirm_overwrite = lambda current: VideoSynthesisInterface._confirm_overwrite(
        interface, current
    )
    return interface


class TestVideoSynthesisOverwriteFlow:
    def test_cancel_existing_output_does_not_start_thread(
        self, tmp_path, fake_thread_cls, monkeypatch
    ):
        task, output_path = _make_task(tmp_path)
        interface = _make_video_interface(task)
        prompts = []

        def fake_confirm(parent, paths):
            prompts.append(list(paths))
            return False

        monkeypatch.setattr(video_view_module, "confirm_overwrite", fake_confirm)

        VideoSynthesisInterface.start_video_synthesis(
            interface, need_create_task=False
        )

        assert prompts == [[str(output_path)]]
        assert fake_thread_cls.instances == []
        assert interface.synthesize_button.enabled
        assert interface.progress_bar.show_count == 0
        assert "取消导出" in interface.status_label.text
        assert output_path.read_bytes() == b"existing-video"

    def test_confirm_existing_output_passes_authorization(
        self, tmp_path, fake_thread_cls, monkeypatch
    ):
        task, output_path = _make_task(tmp_path)
        interface = _make_video_interface(task)
        prompts = []

        def fake_confirm(parent, paths):
            prompts.append(list(paths))
            return True

        monkeypatch.setattr(video_view_module, "confirm_overwrite", fake_confirm)

        VideoSynthesisInterface.start_video_synthesis(
            interface, need_create_task=False
        )

        assert prompts == [[str(output_path)]]
        assert len(fake_thread_cls.instances) == 1
        thread = fake_thread_cls.instances[0]
        assert thread.overwrite_existing is True
        assert thread.started is True
        assert not interface.synthesize_button.enabled
        assert interface.progress_bar.show_count == 1

    def test_no_conflict_starts_without_prompt(
        self, tmp_path, fake_thread_cls, monkeypatch
    ):
        task, _ = _make_task(tmp_path, existing=False)
        interface = _make_video_interface(task)

        def fail_confirm(parent, paths):
            raise AssertionError("Should not prompt when no output exists")

        monkeypatch.setattr(video_view_module, "confirm_overwrite", fail_confirm)

        VideoSynthesisInterface.start_video_synthesis(
            interface, need_create_task=False
        )

        assert len(fake_thread_cls.instances) == 1
        thread = fake_thread_cls.instances[0]
        assert thread.overwrite_existing is False
        assert thread.started is True

    def test_need_video_false_skips_prompt(
        self, tmp_path, fake_thread_cls, monkeypatch
    ):
        task, _ = _make_task(tmp_path, need_video=False)
        interface = _make_video_interface(task)

        def fail_confirm(parent, paths):
            raise AssertionError("Should not prompt when video output is disabled")

        monkeypatch.setattr(video_view_module, "confirm_overwrite", fail_confirm)

        VideoSynthesisInterface.start_video_synthesis(
            interface, need_create_task=False
        )

        assert fake_thread_cls.instances == []
        assert interface.synthesize_button.enabled

    def test_manual_creation_uses_same_confirmation(
        self, tmp_path, fake_thread_cls, monkeypatch
    ):
        task, _ = _make_task(tmp_path)
        interface = _make_video_interface(task)
        created = []
        interface.create_task = lambda: created.append(True) or task
        monkeypatch.setattr(
            video_view_module,
            "confirm_overwrite",
            lambda parent, paths: False,
        )

        VideoSynthesisInterface.start_video_synthesis(
            interface, need_create_task=True
        )

        assert created == [True]
        assert fake_thread_cls.instances == []
        assert interface.synthesize_button.enabled


class TestOverwriteConfirmDialog:
    def test_deduplicates_paths_and_uses_explicit_buttons(self, qapp, tmp_path):
        output_path = tmp_path / "output.mp4"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"existing-video")

        parent = QWidget()
        dialog = OverwriteConfirmDialog([str(output_path), output_path], parent)

        assert dialog.paths == [output_path]
        assert dialog.path_edit.toPlainText() == str(output_path)
        assert dialog.yesButton.text() == "覆盖"
        assert dialog.cancelButton.text() == "取消"


class FakeCombo:
    def __init__(self, text: str):
        self._text = text

    def currentText(self) -> str:
        return self._text


class FakeBatchThread:
    def __init__(self):
        self.tasks = []

    def add_task(self, task: BatchTask):
        self.tasks.append(task)


class FakeTableItem:
    def __init__(self, text: str = "", tooltip: str = ""):
        self._text = text
        self._tooltip = tooltip

    def text(self) -> str:
        return self._text

    def toolTip(self) -> str:
        return self._tooltip

    def setText(self, text):
        self._text = text


class FakeTable:
    def __init__(self, rows):
        self.rows = rows

    def rowCount(self) -> int:
        return len(self.rows)

    def item(self, row: int, column: int) -> FakeTableItem:
        return self.rows[row][column]


def _make_batch_interface(task_type: BatchTaskType, table=None):
    interface = SimpleNamespace(
        task_type_combo=FakeCombo(str(task_type)),
        batch_thread=FakeBatchThread(),
        task_table=table,
        tr=lambda text: text,
    )
    interface.update_controls = lambda: None
    interface._enqueue_task = lambda *args: BatchProcessInterface._enqueue_task(interface, *args)
    interface._collect_output_conflicts = (
        lambda paths, current_type: BatchProcessInterface._collect_output_conflicts(
            paths, current_type
        )
    )
    return interface


class TestBatchOverwriteFlow:
    def test_start_task_cancel_does_not_enqueue(self, tmp_path, monkeypatch):
        source_path = tmp_path / "source.mp4"
        output_path = Path(TaskFactory.get_synthesis_output_path(str(source_path)))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"existing-video")
        interface = _make_batch_interface(BatchTaskType.FULL_PROCESS)
        prompts = []

        def fake_confirm(parent, paths):
            prompts.append(list(paths))
            return False

        monkeypatch.setattr(batch_view_module, "confirm_overwrite", fake_confirm)

        BatchProcessInterface.start_task(interface, str(source_path))

        assert prompts == [[output_path]]
        assert interface.batch_thread.tasks == []
        assert output_path.read_bytes() == b"existing-video"

    def test_start_all_confirm_marks_overwrite(self, tmp_path, monkeypatch):
        source_path = tmp_path / "source.mp4"
        output_path = Path(TaskFactory.get_synthesis_output_path(str(source_path)))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"existing-video")
        table = FakeTable(
            [
                [
                    FakeTableItem(tooltip=str(source_path)),
                    FakeTableItem(),
                    FakeTableItem(text=str(BatchTaskStatus.WAITING)),
                ]
            ]
        )
        interface = _make_batch_interface(BatchTaskType.FULL_PROCESS, table)
        prompts = []

        monkeypatch.setattr(
            batch_view_module,
            "confirm_overwrite",
            lambda parent, paths: prompts.append(list(paths)) or True,
        )
        monkeypatch.setattr(batch_view_module.InfoBar, "success", lambda **kwargs: None)

        BatchProcessInterface.start_all_tasks(interface)

        assert prompts == [[output_path]]
        assert len(interface.batch_thread.tasks) == 1
        task = interface.batch_thread.tasks[0]
        assert task.file_path == str(source_path)
        assert task.task_type == BatchTaskType.FULL_PROCESS
        assert task.overwrite_existing is True

    def test_collect_output_conflicts_only_checks_full_process(self, tmp_path):
        source_path = tmp_path / "source.mp4"
        output_path = Path(TaskFactory.get_synthesis_output_path(str(source_path)))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"existing-video")

        assert BatchProcessInterface._collect_output_conflicts(
            [str(source_path), str(source_path)], BatchTaskType.FULL_PROCESS
        ) == [output_path]
        assert (
            BatchProcessInterface._collect_output_conflicts(
                [str(source_path)], BatchTaskType.TRANS_SUB
            )
            == []
        )

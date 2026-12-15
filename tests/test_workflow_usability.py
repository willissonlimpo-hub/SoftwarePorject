import os
import sys
from pathlib import Path
from unittest.mock import Mock

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['QT_QPA_PLATFORM_PLUGIN_PATH'] = str(Path(sys.prefix) / 'Lib/site-packages/PyQt5/Qt5/plugins')

import pytest
from PyQt5.QtWidgets import QApplication

from videocaptioner.core.asr.asr_data import ASRData, ASRDataSeg
from videocaptioner.core.entities import BatchTaskStatus, BatchTaskType, SubtitleRenderModeEnum
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.task_factory import TaskFactory


@pytest.fixture(scope='session')
def qapp():
    return QApplication.instance() or QApplication([])

@pytest.fixture(autouse=True)
def settings(monkeypatch, tmp_path):
    from qfluentwidgets import qconfig
    monkeypatch.setattr(qconfig, "save", lambda: None)
    for key, value in {'output_dir': str(tmp_path / 'results'), 'need_video': True, 'need_translate': False, 'need_optimize': False, 'need_split': False, 'soft_subtitle': False, 'use_subtitle_style': True, 'subtitle_render_mode': SubtitleRenderModeEnum.ASS_STYLE, 'workflow_mode': 'review'}.items():
        monkeypatch.setattr(getattr(cfg, key), 'value', value)
    monkeypatch.setattr(cfg, 'save', lambda: None)

@pytest.fixture
def sources(tmp_path):
    video = tmp_path / '课程.mp4'
    video.touch()
    subtitle = video.with_suffix('.srt')
    ASRData([ASRDataSeg(text='Original', start_time=0, end_time=1000)]).save(str(subtitle))
    return video, subtitle

def test_config_controls_sync_both_directions(qapp):
    from videocaptioner.ui.components.option_controls import ConfigCheckBox, ConfigCombo
    combo = ConfigCombo(cfg.need_video, [('Video', True), ('Captions', False)])
    check = ConfigCheckBox('Video', cfg.need_video)
    combo.setCurrentIndex(1)
    assert cfg.need_video.value is False and not check.isChecked()
    check.setChecked(True)
    assert cfg.need_video.value is True and combo.currentIndex() == 0
    cfg.set(cfg.need_video, False)
    assert combo.currentIndex() == 1 and not check.isChecked()

@pytest.mark.parametrize('mode', [0, 1, 2])
def test_export_modes_are_exclusive_and_disable_irrelevant_controls(qapp, mode):
    from videocaptioner.ui.view.video_synthesis_interface import VideoSynthesisInterface
    page = VideoSynthesisInterface()
    page.subtitle_mode.setCurrentIndex(mode)
    assert cfg.soft_subtitle.value == (mode == 0)
    if mode:
        assert cfg.use_subtitle_style.value
        assert cfg.subtitle_render_mode.value == (SubtitleRenderModeEnum.ROUNDED_BG if mode == 2 else SubtitleRenderModeEnum.ASS_STYLE)
    assert page.quality_combo.isEnabled() == (mode != 0)
    assert page.style_button.isEnabled() == (mode != 0)
    cfg.set(cfg.need_video, False)
    assert not page.video_input.isEnabled()
    assert not page.subtitle_mode.isEnabled()
    assert not page.quality_combo.isEnabled()

def test_primary_actions_require_valid_inputs(qapp, sources):
    from videocaptioner.ui.view.subtitle_interface import SubtitleInterface
    from videocaptioner.ui.view.task_creation_interface import TaskCreationInterface
    from videocaptioner.ui.view.video_synthesis_interface import VideoSynthesisInterface
    imports = TaskCreationInterface()
    export = VideoSynthesisInterface()
    editor = SubtitleInterface()
    assert not imports.start_button.isEnabled()
    assert not export.synthesize_button.isEnabled()
    assert not editor.start_button.isEnabled()
    imports.search_input.setText(str(sources[0]))
    assert imports.start_button.isEnabled()
    imports.set_busy(True)
    assert not imports.start_button.isEnabled()
    imports.set_busy(False)
    export.subtitle_input.setText(str(sources[1]))
    assert not export.synthesize_button.isEnabled()
    cfg.set(cfg.need_video, False)
    assert export.synthesize_button.isEnabled()
    editor.load_subtitle_file(str(sources[1]))
    assert editor.start_button.isEnabled()

@pytest.mark.parametrize('mode', ['review', 'auto'])
def test_workflow_stops_for_review_or_continues_automatically(qapp, sources, mode):
    from videocaptioner.ui.view.home_interface import HomeInterface
    home = HomeInterface()
    home._workflow_mode = mode
    home._current_task_id = 'flow-test'
    editor = home.subtitle_optimization_interface
    export = home.video_synthesis_interface
    editor.process = Mock()
    export.process = Mock()
    home.switch_to_subtitle_optimization(str(sources[1]), str(sources[0]))
    assert editor.process.call_count == (mode == 'auto')
    assert home.stackedWidget.currentWidget() is editor
    home.switch_to_video_synthesis(str(sources[0]), str(sources[1]))
    assert export.process.call_count == (mode == 'auto')
    assert home.stackedWidget.currentWidget() is export
    assert export.task.task_id == 'flow-test'

def test_subtitle_only_flow_ends_in_editor(qapp, sources):
    from videocaptioner.ui.view.home_interface import HomeInterface
    home = HomeInterface()
    home._current_task_id = 'test'
    editor = home.subtitle_optimization_interface
    home.stackedWidget.setCurrentWidget(editor)
    home.video_synthesis_interface.process = Mock()
    cfg.set(cfg.need_video, False)
    home.switch_to_video_synthesis(str(sources[0]), str(sources[1]))
    assert home.stackedWidget.currentWidget() is editor
    assert home._current_task_id is None
    home.video_synthesis_interface.process.assert_not_called()

def test_manual_export_preserves_pipeline_directory_and_id(qapp, sources):
    from videocaptioner.ui.view.video_synthesis_interface import VideoSynthesisInterface
    page = VideoSynthesisInterface()
    initial = TaskFactory.create_synthesis_task(str(sources[0]), str(sources[1]), need_next_task=True, task_id='keep-id')
    page.set_task(initial)
    cfg.set(cfg.output_dir, str(sources[0].parent / 'another-root'))
    cfg.set(cfg.soft_subtitle, True)
    actual = page.create_task()
    assert Path(actual.output_path).parent == Path(initial.output_path).parent
    assert "_视频_软字幕.mp4" in actual.output_path
    assert actual.task_id == 'keep-id'
    assert actual.synthesis_config.soft_subtitle

def test_manual_processing_keeps_edited_data_and_pipeline_context(qapp, sources, monkeypatch):
    import videocaptioner.ui.view.subtitle_interface as module
    page = module.SubtitleInterface()
    initial = TaskFactory.create_subtitle_task(str(sources[1]), str(sources[0]), need_next_task=True, task_id='keep-id')
    page.set_task(initial)
    key = next(iter(page.model._data))
    page.model._data[key]['original_subtitle'] = 'Edited in table'
    worker = Mock()
    monkeypatch.setattr(module, 'SubtitleThread', lambda task: worker)
    cfg.set(cfg.output_dir, str(sources[0].parent / 'changed'))
    page.start_subtitle_optimization()
    assert worker.input_data[key]['original_subtitle'] == 'Edited in table'
    assert page.task.task_id == initial.task_id
    assert Path(page.task.output_path).parent == Path(initial.output_path).parent
    assert not page.top_container.isEnabled()
    page.on_subtitle_optimization_error('test failure')
    assert page.top_container.isEnabled()

def test_batch_switch_preserves_compatible_queue_and_rejects_incompatible(qapp, sources, monkeypatch):
    from videocaptioner.ui.view.batch_process_interface import BatchProcessInterface
    page = BatchProcessInterface()
    stop = Mock()
    monkeypatch.setattr(page.batch_thread, 'stop_all', stop)
    page.add_task_to_table(str(sources[0]))
    page.task_type_combo.setCurrentText(str(BatchTaskType.TRANSCRIBE))
    assert page.task_table.rowCount() == 1
    page.task_type_combo.setCurrentText(str(BatchTaskType.SUBTITLE))
    assert page.task_type_combo.currentText() == str(BatchTaskType.TRANSCRIBE)
    assert page.task_table.rowCount() == 1
    stop.assert_not_called()

def test_batch_submission_cannot_be_duplicated_and_locks_mode(qapp, sources, monkeypatch):
    from videocaptioner.ui.view.batch_process_interface import BatchProcessInterface
    page = BatchProcessInterface()
    page.add_task_to_table(str(sources[0]))
    submit = Mock()
    monkeypatch.setattr(page.batch_thread, 'add_task', submit)
    page.start_all_tasks()
    page.start_all_tasks()
    assert submit.call_count == 1
    assert not page.task_type_combo.isEnabled()
    assert not page.clear_btn.isEnabled()
    page.clear_tasks()
    assert page.task_table.rowCount() == 1

def test_withdrawing_one_queued_task_preserves_other_tasks(sources):
    from videocaptioner.ui.thread.batch_process_thread import BatchProcessThread, BatchTask
    manager = BatchProcessThread()
    first = BatchTask(str(sources[0]), BatchTaskType.TRANSCRIBE)
    second = BatchTask('second.mp4', BatchTaskType.TRANSCRIBE)
    for task in (first, second):
        manager.task_queue.put(task)
        manager.current_tasks[task.file_path] = task
    assert manager.stop_task(first.file_path)
    assert list(manager.task_queue.queue) == [second]
    assert second.file_path in manager.current_tasks
    second.status = BatchTaskStatus.RUNNING
    assert not manager.stop_task(second.file_path)
    assert manager.task_queue.qsize() == 1

def test_merging_nonadjacent_rows_preserves_unselected_rows(qapp, sources):
    from videocaptioner.ui.view.subtitle_interface import SubtitleInterface
    page = SubtitleInterface()
    page.load_subtitle_file(str(sources[1]))
    page.model.update_all({str(i + 1): {'start_time': i * 1000, 'end_time': (i + 1) * 1000, 'original_subtitle': str(i), 'translated_subtitle': ''} for i in range(4)})
    page.merge_selected_rows([0, 2])
    rows = list(page.model._data.values())
    assert [row['original_subtitle'] for row in rows] == ['0 2', '1', '3']
    assert rows[0]['start_time'] == 0 and rows[0]['end_time'] == 3000

def test_preview_loads_the_associated_video(qapp, sources, monkeypatch):
    import types

    from videocaptioner.ui.view.subtitle_interface import SubtitleInterface
    fake = types.ModuleType('videocaptioner.ui.components.MyVideoWidget')
    player = Mock()
    fake.MyVideoWidget = Mock(return_value=player)
    monkeypatch.setitem(sys.modules, fake.__name__, fake)
    page = SubtitleInterface()
    page.set_task(TaskFactory.create_subtitle_task(str(sources[1]), str(sources[0]), need_next_task=True))
    page.show_video_player()
    assert Path(player.setVideo.call_args.args[0].toLocalFile()) == sources[0]
    player.play.assert_called_once()


def test_disposed_import_page_disconnects_config_callbacks(qapp):
    from PyQt5 import sip

    from videocaptioner.ui.view.task_creation_interface import TaskCreationInterface
    page = TaskCreationInterface()
    sip.delete(page)
    cfg.set(cfg.need_translate, True)
    cfg.set(cfg.need_translate, False)


def test_editor_save_restored_when_completion_arrives_before_thread_exits(qapp, sources):
    from videocaptioner.ui.view.subtitle_interface import SubtitleInterface
    editor = SubtitleInterface()
    editor.load_subtitle_file(str(sources[1]))
    editor._set_processing(True)
    editor.subtitle_optimization_thread = Mock()
    editor.subtitle_optimization_thread.isRunning.return_value = True
    editor.model.layoutChanged.emit()
    assert not editor.save_button.isEnabled()
    editor._set_processing(False)
    assert editor.save_button.isEnabled()


def test_font_fallback_uses_builtin_file_path(monkeypatch):
    from videocaptioner.core.subtitle import font_utils
    sentinel = object()
    loads = []
    def load(name, size):
        loads.append(name)
        if name == 'fonts/chinese.ttf':
            return sentinel
        raise OSError('missing font')
    font_utils.get_font.cache_clear()
    monkeypatch.setattr(font_utils, 'get_builtin_fonts', lambda: ({'name': 'Chinese', 'path': 'fonts/chinese.ttf'},))
    monkeypatch.setattr(font_utils.ImageFont, 'truetype', load)
    try:
        assert font_utils.get_font(30, 'Missing') is sentinel
        assert loads == ['Missing', 'fonts/chinese.ttf']
    finally:
        font_utils.get_font.cache_clear()


def test_workflow_selection_animates_mouse_but_keeps_keyboard_immediate(qapp):
    from PyQt5.QtCore import QAbstractAnimation, QRectF, Qt
    from PyQt5.QtTest import QSignalSpy, QTest

    from videocaptioner.ui.common.studio_theme import WorkflowTabs

    selected = []
    tabs = WorkflowTabs()
    for key in ('TaskCreationInterface', 'TranscriptionInterface', 'SubtitleInterface'):
        tabs.addItem(key, key, lambda checked=False, route=key: selected.append(route))
    tabs.resize(620, 54)
    tabs.setCurrentItem('TaskCreationInterface')
    tabs.show()
    qapp.processEvents()
    try:
        target = tabs.items['TranscriptionInterface']
        finished = QSignalSpy(tabs._indicator_animation.finished)
        QTest.mouseClick(target, Qt.LeftButton)
        assert selected == ['TranscriptionInterface']
        assert target.isChecked()
        assert tabs._indicator_animation.state() == QAbstractAnimation.Running
        assert finished.wait(1000)
        assert tabs._indicator_rect == QRectF(target.geometry())

        target = tabs.items['SubtitleInterface']
        target.setFocus()
        QTest.keyClick(target, Qt.Key_Space)
        assert selected[-1] == 'SubtitleInterface'
        assert target.isChecked()
        assert tabs._indicator_animation.state() == QAbstractAnimation.Stopped
        assert tabs._indicator_rect == QRectF(target.geometry())

        tabs.resize(720, 54)
        qapp.processEvents()
        assert tabs._indicator_rect == QRectF(target.geometry())
    finally:
        tabs.close()


@pytest.mark.parametrize('model_name', ['WHISPER_CPP', 'WHISPER_API', 'FASTER_WHISPER'])
def test_compact_transcription_keeps_actions_clear_of_engine_settings(qapp, monkeypatch, model_name):
    from videocaptioner.core.entities import TranscribeModelEnum
    from videocaptioner.ui.common.studio_theme import polish_controls
    from videocaptioner.ui.components.FasterWhisperSettingWidget import FasterWhisperSettingWidget
    from videocaptioner.ui.view.transcription_interface import TranscriptionInterface

    monkeypatch.setattr(FasterWhisperSettingWidget, '_show_model_manager', lambda self: None)
    monkeypatch.setattr(FasterWhisperSettingWidget, 'show_error_info', lambda self, message: None)
    page = TranscriptionInterface()
    page.resize(828, 538)
    polish_controls(page)
    page.transcription_setting_card.on_model_changed(TranscribeModelEnum[model_name])
    page.show()
    for _ in range(3):
        qapp.processEvents()
    try:
        assert page.locations.geometry().top() > page.video_info_card.geometry().bottom()
        assert page.transcription_setting_card.geometry().top() > page.locations.geometry().bottom()
        assert page.scroll_area.verticalScrollBar().maximum() > 0
        button = page.video_info_card.start_button
        assert button.isVisible()
        assert button.width() >= button.minimumSizeHint().width()
    finally:
        page.close()

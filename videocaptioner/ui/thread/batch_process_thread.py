import queue
import time
from functools import partial
from pathlib import Path
from typing import Dict, Optional

from PyQt5.QtCore import QThread, pyqtSignal

from videocaptioner.core.entities import (
    BatchTaskStatus,
    BatchTaskType,
    SubtitleTask,
    SynthesisTask,
    TranscribeTask,
)
from videocaptioner.core.utils.logger import setup_logger
from videocaptioner.ui.common.config import cfg
from videocaptioner.ui.common.file_paths import subtitle_outputs, transcription_outputs
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.subtitle_thread import SubtitleThread
from videocaptioner.ui.thread.transcript_thread import TranscriptThread
from videocaptioner.ui.thread.video_synthesis_thread import VideoSynthesisThread

logger = setup_logger("batch_process_thread")


class BatchTask:
    def __init__(
        self,
        file_path: str,
        task_type: BatchTaskType,
        overwrite_existing: bool = False,
    ):
        self.file_path = file_path
        self.output_dir = str(cfg.output_dir.value)
        self.output_paths = []
        self.task_type = task_type
        self.overwrite_existing = overwrite_existing
        self.status = BatchTaskStatus.WAITING
        self.progress = 0
        self.error_message = ""
        self.current_thread: Optional[QThread] = None


class BatchProcessThread(QThread):
    # 信号定义
    task_progress = pyqtSignal(str, int, str)  # file_path, progress, status
    task_error = pyqtSignal(str, str)  # file_path, error_message
    task_results = pyqtSignal(str, list)
    task_completed = pyqtSignal(str)  # file_path

    def __init__(self):
        super().__init__()
        self.task_queue = queue.Queue()
        self.current_tasks: Dict[str, BatchTask] = {}
        self.max_concurrent_tasks = 1
        self.is_running = False
        self.factory = TaskFactory()
        self.threads = []  # 保存所有创建的线程

    def add_task(self, task: BatchTask):
        self.task_queue.put(task)
        self.current_tasks[task.file_path] = task
        if not self.isRunning():
            self.is_running = True
            self.start()

    def run(self):
        while self.is_running:
            # 检查是否有正在运行的任务数量是否达到上限
            running_tasks = sum(
                1
                for task in self.current_tasks.values()
                if task.status == BatchTaskStatus.RUNNING
            )

            if running_tasks < self.max_concurrent_tasks:
                try:
                    # 非阻塞方式获取任务
                    task = self.task_queue.get_nowait()
                    self._process_task(task)
                except queue.Empty:
                    time.sleep(0.1)  # 避免CPU过度使用
            else:
                time.sleep(0.1)

    def _process_task(self, batch_task: BatchTask):
        try:
            batch_task.status = BatchTaskStatus.RUNNING
            self.task_progress.emit(
                batch_task.file_path, 0, str(BatchTaskStatus.RUNNING)
            )

            if batch_task.task_type == BatchTaskType.TRANSCRIBE:
                self._handle_transcribe_task(batch_task)
            elif batch_task.task_type == BatchTaskType.SUBTITLE:
                self._handle_subtitle_task(batch_task)
            elif batch_task.task_type == BatchTaskType.TRANS_SUB:
                self._handle_trans_sub_task(batch_task)
            elif batch_task.task_type == BatchTaskType.FULL_PROCESS:
                self._handle_full_process_task(batch_task)

        except Exception as e:
            logger.exception(f"处理任务失败: {str(e)}")
            batch_task.status = BatchTaskStatus.FAILED
            batch_task.error_message = str(e)
            self.task_error.emit(batch_task.file_path, str(e))

    def _on_progress_wrapper(self, batch_task: BatchTask, progress: int, message: str):
        """进度信号包装器"""
        self.task_progress.emit(batch_task.file_path, progress, message)

    def _on_error_wrapper(self, batch_task: BatchTask, error: str):
        """错误信号包装器"""
        batch_task.status = BatchTaskStatus.FAILED
        batch_task.error_message = error
        self.task_error.emit(batch_task.file_path, error)

    def _record_outputs(self, batch_task, task):
        if isinstance(task, TranscribeTask):
            paths = transcription_outputs(task)
        elif isinstance(task, SubtitleTask):
            paths = subtitle_outputs(task)
        elif isinstance(task, SynthesisTask):
            paths = [task.output_path if task.synthesis_config.need_video else task.subtitle_path]
        else:
            paths = []
        # Actual files take priority over estimates; keep results from every stage.
        paths = [str(p) for p in paths if p and Path(p).is_file()]
        batch_task.output_paths = list(dict.fromkeys(paths + batch_task.output_paths))
        self.task_results.emit(batch_task.file_path, batch_task.output_paths)

    def _on_finished_wrapper(self, batch_task: BatchTask, *args):
        """完成信号包装器"""
        self._record_outputs(batch_task, batch_task.current_thread.task)
        batch_task.status = BatchTaskStatus.COMPLETED
        batch_task.progress = 100
        self.task_completed.emit(batch_task.file_path)
        if batch_task.current_thread in self.threads:
            self.threads.remove(batch_task.current_thread)

    def _handle_transcribe_task(self, batch_task: BatchTask):
        # self.max_concurrent_tasks = 3
        task = self.factory.create_transcribe_task(batch_task.file_path, output_dir=batch_task.output_dir)
        thread = TranscriptThread(task)
        batch_task.current_thread = thread

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(  # type: ignore
            partial(self._on_progress_wrapper, batch_task)  # type: ignore
        )
        thread.error.connect(  # type: ignore
            partial(self._on_error_wrapper, batch_task)  # type: ignore
        )
        thread.finished.connect(  # type: ignore
            partial(self._on_finished_wrapper, batch_task)  # type: ignore
        )

        thread.start()

    def _handle_subtitle_task(self, batch_task: BatchTask):
        logger.info(f"开始处理字幕任务: {batch_task.file_path}")

        task = self.factory.create_subtitle_task(batch_task.file_path, output_dir=batch_task.output_dir)
        thread = SubtitleThread(task)
        batch_task.current_thread = thread

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(  # type: ignore
            partial(self._on_progress_wrapper, batch_task)  # type: ignore
        )
        thread.error.connect(  # type: ignore
            partial(self._on_error_wrapper, batch_task)  # type: ignore
        )
        thread.finished.connect(  # type: ignore
            partial(self._on_finished_wrapper, batch_task)  # type: ignore
        )

        thread.start()

    def _handle_trans_sub_task(self, batch_task: BatchTask):
        trans_task = self.factory.create_transcribe_task(
            batch_task.file_path, need_next_task=True, output_dir=batch_task.output_dir
        )
        thread = TranscriptThread(trans_task)
        batch_task.current_thread = thread
        self.current_tasks[batch_task.file_path] = batch_task

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(
            partial(self._on_trans_sub_progress_wrapper, batch_task)
        )
        thread.error.connect(partial(self._on_error_wrapper, batch_task))
        thread.finished.connect(
            partial(self._on_trans_sub_finished_wrapper, batch_task)
        )

        thread.start()

    def _on_trans_sub_progress_wrapper(
        self, batch_task: BatchTask, progress: int, message: str
    ):
        """转录+字幕任务进度包装器"""
        progress = progress // 2  # 转录占50%进度
        self.task_progress.emit(batch_task.file_path, progress, message)

    def _on_trans_sub_finished_wrapper(
        self, batch_task: BatchTask, task: TranscribeTask
    ):
        """转录+字幕任务转录完成包装器"""
        self._record_outputs(batch_task, batch_task.current_thread.task)
        if batch_task.current_thread in self.threads:
            self.threads.remove(batch_task.current_thread)

        # 创建字幕任务
        if not task.output_path:
            raise ValueError("Task output_path is None")
        subtitle_task = self.factory.create_subtitle_task(
            task.output_path, batch_task.file_path, need_next_task=True, output_dir=batch_task.output_dir
        )
        thread = SubtitleThread(subtitle_task)
        batch_task.current_thread = thread
        self.current_tasks[batch_task.file_path] = batch_task

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(
            partial(self._on_trans_sub_subtitle_progress_wrapper, batch_task)
        )
        thread.error.connect(partial(self._on_error_wrapper, batch_task))
        thread.finished.connect(partial(self._on_finished_wrapper, batch_task))

        thread.start()

    def _on_trans_sub_subtitle_progress_wrapper(
        self, batch_task: BatchTask, progress: int, message: str
    ):
        """转录+字幕任务字幕进度包装器"""
        progress = 50 + progress // 2  # 字幕处理占后50%进度
        self.task_progress.emit(batch_task.file_path, progress, message)

    def _handle_full_process_task(self, batch_task: BatchTask):
        # 首先创建转录任务
        trans_task = self.factory.create_transcribe_task(
            batch_task.file_path, need_next_task=True, output_dir=batch_task.output_dir
        )
        thread = TranscriptThread(trans_task)
        batch_task.current_thread = thread

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(partial(self.on_full_process_progress, batch_task))
        thread.error.connect(partial(self._on_error_wrapper, batch_task))
        thread.finished.connect(partial(self.on_full_process_finished, batch_task))

        thread.start()

    def on_full_process_progress(
        self, batch_task: BatchTask, progress: int, message: str
    ):
        """处理全流程任务的转录进度"""
        if batch_task.status == BatchTaskStatus.RUNNING:
            progress_value = progress // 3  # 转录占33%进度
            self.task_progress.emit(batch_task.file_path, progress_value, message)

    def on_full_process_finished(self, batch_task: BatchTask, task: TranscribeTask):
        """处理转录完成后开始字幕任务"""
        self._record_outputs(batch_task, batch_task.current_thread.task)
        if batch_task.current_thread in self.threads:
            self.threads.remove(batch_task.current_thread)

        # 转录完成后创建字幕任务
        if not task.output_path:
            raise ValueError("Task output_path is None")
        subtitle_task = self.factory.create_subtitle_task(
            task.output_path,
            batch_task.file_path,
            need_next_task=True,
            output_dir=batch_task.output_dir,
        )
        thread = SubtitleThread(subtitle_task)
        batch_task.current_thread = thread

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(
            partial(self.on_full_process_subtitle_progress, batch_task)
        )
        thread.error.connect(partial(self._on_error_wrapper, batch_task))
        thread.finished.connect(
            partial(self.on_full_process_subtitle_finished, batch_task)
        )

        thread.start()

    def on_full_process_subtitle_progress(
        self, batch_task: BatchTask, progress: int, message: str
    ):
        """处理全流程任务中字幕部分的进度"""
        if batch_task.status == BatchTaskStatus.RUNNING:
            progress_value = 33 + progress // 3  # 字幕处理占中间33%进度
            self.task_progress.emit(batch_task.file_path, progress_value, message)

    def on_full_process_subtitle_finished(
        self, batch_task: BatchTask, video_path: str, subtitle_path: str
    ):
        """处理字幕完成后开始视频合成任务"""
        self._record_outputs(batch_task, batch_task.current_thread.task)
        if batch_task.current_thread in self.threads:
            self.threads.remove(batch_task.current_thread)

        # 字幕完成后创建视频合成任务
        synthesis_task = self.factory.create_synthesis_task(video_path, subtitle_path, output_dir=batch_task.output_dir)
        thread = VideoSynthesisThread(synthesis_task, overwrite_existing=batch_task.overwrite_existing)
        batch_task.current_thread = thread

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(
            partial(self.on_full_process_synthesis_progress, batch_task)
        )
        thread.error.connect(partial(self._on_error_wrapper, batch_task))
        thread.finished.connect(partial(self._on_finished_wrapper, batch_task))

        thread.start()

    def on_full_process_synthesis_progress(
        self, batch_task: BatchTask, progress: int, message: str
    ):
        """处理全流程任务中视频合成部分的进度"""
        if batch_task.status == BatchTaskStatus.RUNNING:
            progress_value = 66 + progress // 3  # 视频合成占最后34%进度
            self.task_progress.emit(batch_task.file_path, progress_value, message)

    def stop_task(self, file_path: str):
        # Only queued work can be withdrawn; active engines have no common cancellation API.
        with self.task_queue.mutex:
            task = self.current_tasks.get(file_path)
            if task is None or task.status != BatchTaskStatus.WAITING:
                return False
            if task not in self.task_queue.queue:
                return False
            self.task_queue.queue.remove(task)
            self.task_queue.unfinished_tasks -= 1
            self.current_tasks.pop(file_path, None)
            return True

    def stop_all(self):
        self.is_running = False
        threads = list(self.threads)
        self.threads.clear()
        self.current_tasks.clear()
        with self.task_queue.mutex:
            self.task_queue.queue.clear()
        # Active engines have no common cancellation API; request stop when
        # available and never block the main thread waiting for them.
        for thread in threads:
            if not thread.isRunning():
                continue
            if hasattr(thread, "stop"):
                try:
                    thread.stop()  # type: ignore
                except Exception:
                    logger.exception("停止批量任务线程失败")

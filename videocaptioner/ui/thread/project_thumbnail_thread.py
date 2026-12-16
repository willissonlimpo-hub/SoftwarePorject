import logging

from PyQt5.QtCore import QThread, pyqtSignal

from videocaptioner.ui.common.project_covers import ensure_project_cover

logger = logging.getLogger(__name__)


class ProjectThumbnailWorker(QThread):
    coverReady = pyqtSignal(str, str)

    def __init__(self, jobs, user_id, parent=None):
        super().__init__(parent)
        self.jobs = list(jobs)
        self.user_id = user_id
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        for project_id, source_path in self.jobs:
            if self._cancelled:
                return
            try:
                cover = ensure_project_cover(source_path, self.user_id, project_id)
            except Exception:
                logger.exception("生成项目封面失败: %s", source_path)
                continue
            if cover and not self._cancelled:
                self.coverReady.emit(project_id, str(cover))

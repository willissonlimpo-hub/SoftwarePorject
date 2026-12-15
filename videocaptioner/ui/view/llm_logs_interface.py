"""Readable function history and exact model request details."""
import json

from PyQt5.QtCore import QFileSystemWatcher, Qt, QTimer, pyqtSlot
from PyQt5.QtGui import QColor, QFontMetrics
from PyQt5.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    ComboBox,
    InfoBar,
    InfoBarPosition,
    MessageBox,
    MessageBoxBase,
    PlainTextEdit,
    PushButton,
    SearchLineEdit,
    TableWidget,
    ToolButton,
)
from qfluentwidgets import FluentIcon as FIF

from videocaptioner.config import LLM_LOG_FILE, LOG_PATH
from videocaptioner.core.llm.log_metrics import (
    STAGES,
    duration_text,
    function_records,
    metrics,
    outcome,
    stage_name,
    token_text,
)
from videocaptioner.ui.common.studio_theme import (
    EmptyTableState,
    GlassPanel,
    colors,
    label,
    polish_dialog,
    studio_font,
)

PAGE_SIZE = 50
STATUS_NAMES = {"success": "完成", "error": "失败", "running": "进行中", "skipped": "已跳过", "incomplete": "未完成"}


def model_name(entry):
    return entry.get("models") or entry.get("request", {}).get("model") or "—"


class LogDetailDialog(MessageBoxBase):
    def __init__(self, log_entry, parent=None):
        super().__init__(parent)
        self.log_entry = log_entry
        self.viewLayout.setSpacing(12)
        self.viewLayout.addWidget(label(stage_name(log_entry) + " · " + STATUS_NAMES.get(outcome(log_entry), "完成"), "pageTitle"))
        row = QHBoxLayout()
        row.setSpacing(12)
        for title, value in [("功能耗时" if log_entry.get("kind") == "operation" else "请求耗时", duration_text(log_entry.get("duration_ms"))),
                             ("输入 Token", token_text(log_entry, "input")),
                             ("输出 Token", token_text(log_entry, "output")),
                             ("总 Token", token_text(log_entry, "total"))]:
            card = GlassPanel()
            layout = QVBoxLayout(card)
            layout.setContentsMargins(14, 12, 14, 12)
            layout.addWidget(label(title, "caption"))
            layout.addWidget(label(value, "section"))
            row.addWidget(card, 1)
        self.viewLayout.addLayout(row)
        data = metrics(log_entry)
        details = [log_entry.get("time", ""), "文件：" + (log_entry.get("file_name") or "—"),
                   "任务：" + (log_entry.get("task_id") or "—"), "模型：" + model_name(log_entry)]
        if log_entry.get("kind") == "operation":
            details.append(f"模型请求：{log_entry.get('request_count', 0)} 次 · 失败尝试：{log_entry.get('failed_requests', 0)} 次")
            details.append("耗时包含该功能的处理与等待；Token 汇总包含已返回用量的重试请求。")
            if len(log_entry.get("children", [])) < log_entry.get("request_count", 0):
                details.append("部分请求明细已轮转或清理，功能汇总仍保留完整统计。")
            if data.get("missing"):
                details.append(f"{data['missing']} 次请求未返回用量，+ 表示仅统计已知用量。")
        else:
            details.extend(["HTTP：" + str(log_entry.get("status", "无响应")),
                            "SDK 重试序号：" + str(log_entry.get("retry_index", "历史记录未记录")),
                            "地址：" + log_entry.get("url", "—")])
        for key, title in [("cached", "缓存输入 Token"), ("reasoning", "推理 Token")]:
            if data.get(key) is not None:
                details.append(f"{title}：{data[key]:,}（已计入总用量）")
        if log_entry.get("output_path"):
            details.append("输出：" + log_entry["output_path"])
        if log_entry.get("note"):
            details.append(str(log_entry["note"]))
        if log_entry.get("error"):
            details.append("错误：" + str(log_entry["error"]))
        info = label("\n".join(details), "muted")
        info.setWordWrap(True)
        info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.viewLayout.addWidget(info)
        self.detail_mode = ComboBox()
        self.detail_mode.addItems(["请求列表" if log_entry.get("kind") == "operation" else "请求内容", "响应内容", "完整记录"])
        self.viewLayout.addWidget(self.detail_mode)
        self.content_edit = PlainTextEdit()
        self.content_edit.setReadOnly(True)
        self.content_edit.setMinimumHeight(210)
        self.viewLayout.addWidget(self.content_edit)
        self.detail_mode.currentIndexChanged.connect(self._update_content)
        self._update_content()
        copy_button = PushButton(FIF.COPY, "复制当前内容")
        copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self.content_edit.toPlainText()))
        self.buttonLayout.insertWidget(0, copy_button)
        self.yesButton.setText("关闭")
        self.cancelButton.hide()
        self.widget.setMinimumWidth(720)

    def _update_content(self):
        entry = self.log_entry
        index = self.detail_mode.currentIndex()
        if index == 2:
            data = entry
        elif entry.get("kind") == "operation":
            children = entry.get("children", [])
            data = children if index == 0 else [child.get("response", {}) for child in children]
        else:
            data = entry.get("request" if index == 0 else "response", {})
        self.content_edit.setPlainText(json.dumps(data, indent=2, ensure_ascii=False))


class LLMLogsInterface(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("llmLogsInterface")
        self.setWindowTitle("运行记录")
        self.all_logs, self.filtered_logs = [], []
        self.current_page = 0
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(24, 16, 24, 24)
        self.main_layout.setSpacing(16)
        self._setup_ui()
        self.reload_timer = QTimer(self)
        self.reload_timer.setSingleShot(True)
        self.reload_timer.setInterval(180)
        self.reload_timer.timeout.connect(self._load_logs)
        self.file_watcher = QFileSystemWatcher(self)
        LOG_PATH.mkdir(parents=True, exist_ok=True)
        self.file_watcher.addPath(str(LOG_PATH))
        self.file_watcher.fileChanged.connect(self._schedule_reload)
        self.file_watcher.directoryChanged.connect(self._schedule_reload)
        self._load_logs()

    def showEvent(self,event):
        super().showEvent(event)
        self.reload_timer.start()

    @pyqtSlot(str)
    def _schedule_reload(self, _path):
        self.reload_timer.start()

    def _setup_ui(self):
        self.mode_combo = ComboBox()
        self.mode_combo.addItems(["功能记录", "请求明细"])
        self.mode_combo.setMinimumWidth(124)
        summary = QHBoxLayout()
        summary.setSpacing(12)
        self.summary_labels = []
        for title in ["记录数", "累计耗时", "已返回 Token", "异常记录"]:
            card = GlassPanel()
            layout = QVBoxLayout(card)
            layout.setContentsMargins(16, 12, 16, 12)
            layout.setSpacing(6)
            caption = label(title, "caption")
            value = label("—", "pageTitle")
            layout.addWidget(caption)
            layout.addWidget(value)
            summary.addWidget(card, 1)
            self.summary_labels.append((caption, value, card))
        self.summary_labels[1][2].setToolTip("当前筛选记录的耗时合计；并发请求的合计不等于实际等待时间。")
        self.summary_labels[2][2].setToolTip("仅累加接口返回的用量；+ 表示部分请求未返回用量。缓存输入和推理 Token 已包含在总用量中。")
        self.main_layout.addLayout(summary)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(12)
        toolbar.addWidget(self.mode_combo)
        self.search_edit = SearchLineEdit()
        self.search_edit.setPlaceholderText("搜索文件、任务或模型")
        self.search_edit.setMinimumWidth(180)
        toolbar.addWidget(self.search_edit, 1)
        self.stage_combo = ComboBox()
        self.stage_combo.addItem("全部功能", userData="")
        for key, text in STAGES.items():
            self.stage_combo.addItem(text, userData=key)
        self.stage_combo.setMinimumWidth(120)
        toolbar.addWidget(self.stage_combo)
        self.status_combo = ComboBox()
        for title, value in [("全部状态", ""), ("已完成", "success"), ("失败", "error"), ("未完成", "incomplete"), ("已跳过", "skipped")]:
            self.status_combo.addItem(title, userData=value)
        self.status_combo.setMinimumWidth(112)
        toolbar.addWidget(self.status_combo)
        self.refresh_btn = PushButton(FIF.SYNC, "刷新")
        self.clear_btn = PushButton(FIF.DELETE, "清空")
        toolbar.addWidget(self.refresh_btn)
        toolbar.addWidget(self.clear_btn)
        self.main_layout.addLayout(toolbar)
        self.table = TableWidget()
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideRight)
        self.table.setColumnCount(9)
        self.table.setHorizontalHeaderLabels(["开始时间", "功能", "文件", "模型", "状态", "耗时", "输入 Token", "输出 Token", "总 Token"])
        header = self.table.horizontalHeader()
        function_width = max(112, max(QFontMetrics(studio_font()).horizontalAdvance(name) for name in STAGES.values()) + 36)
        for column, width in enumerate([122, function_width, 0, 108, 80, 82, 86, 86, 90]):
            header.setSectionResizeMode(column, QHeaderView.Stretch if column == 2 else QHeaderView.Fixed)
            if width:
                self.table.setColumnWidth(column, width)
        header.setMinimumSectionSize(60)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(50)
        self.table.setEditTriggers(self.table.NoEditTriggers)
        self.table.setSelectionBehavior(self.table.SelectRows)
        self.table.setSelectionMode(self.table.SingleSelection)
        self.table.setBorderVisible(True)
        self.table.setToolTip("双击查看用量、请求与错误详情")
        self.empty_state = EmptyTableState(self.table, "暂无运行记录", "执行转录、字幕处理或导出后自动记录")
        self.main_layout.addWidget(self.table, 1)
        footer = QHBoxLayout()
        footer.setSpacing(12)
        self.status_label = label("共 0 条", "muted")
        footer.addWidget(self.status_label)
        footer.addStretch()
        self.prev_btn = ToolButton(FIF.LEFT_ARROW)
        self.next_btn = ToolButton(FIF.RIGHT_ARROW)
        self.page_label = label("1 / 1", "muted")
        footer.addWidget(self.prev_btn)
        footer.addWidget(self.page_label)
        footer.addWidget(self.next_btn)
        self.main_layout.addLayout(footer)
        self.refresh_btn.clicked.connect(self._load_logs)
        self.clear_btn.clicked.connect(self._clear_logs)
        self.search_edit.textChanged.connect(self._filter_logs)
        for combo in [self.mode_combo, self.stage_combo, self.status_combo]:
            combo.currentIndexChanged.connect(self._filter_logs)
        self.table.doubleClicked.connect(self._show_detail)
        self.prev_btn.clicked.connect(lambda: self._change_page(-1))
        self.next_btn.clicked.connect(lambda: self._change_page(1))

    def _load_logs(self):
        from videocaptioner.core.data.session import current_user
        user = current_user()
        if user:
            try:
                logs = user.events()
            except ValueError as error:
                InfoBar.error('读取记录失败', str(error),parent=self,duration=3000)
                return
        else:
            logs = []
            try:
                with LLM_LOG_FILE.open(encoding="utf-8") as file:
                    for line in file:
                        try:
                            item = json.loads(line)
                            if isinstance(item, dict):
                                logs.append(item)
                        except ValueError:
                            continue
            except FileNotFoundError:
                pass
            except OSError as error:
                InfoBar.error("读取日志失败", str(error), parent=self, duration=3000)
                return
        self.all_logs = sorted(logs, key=lambda item: item.get("time", ""), reverse=True)
        if LLM_LOG_FILE.exists() and str(LLM_LOG_FILE) not in self.file_watcher.files():
            self.file_watcher.addPath(str(LLM_LOG_FILE))
        self._filter_logs(reset_page=False)

    def _filter_logs(self, *_args, reset_page=True):
        records = function_records(self.all_logs) if self.mode_combo.currentIndex() == 0 else [item for item in self.all_logs if item.get("kind") != "operation"]
        text = self.search_edit.text().strip().casefold()
        stage, status = self.stage_combo.currentData(), self.status_combo.currentData()
        self.filtered_logs = [item for item in records if (not stage or item.get("stage") == stage)
                              and (not status or outcome(item) == status)
                              and (not text or text in (stage_name(item) + json.dumps(item, ensure_ascii=False)).casefold())]
        if reset_page:
            self.current_page = 0
        self.current_page = min(self.current_page, max(0, (len(self.filtered_logs) - 1) // PAGE_SIZE))
        self._update_table()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "table"):
            self.table.setColumnHidden(3, self.width() < 960 and self.mode_combo.currentIndex() == 0)

    def _update_table(self):
        self.table.setColumnHidden(3, self.width() < 960 and self.mode_combo.currentIndex() == 0)
        self.table.setRowCount(0)
        start = self.current_page * PAGE_SIZE
        palette = colors()
        for entry in self.filtered_logs[start:start + PAGE_SIZE]:
            row = self.table.rowCount()
            self.table.insertRow(row)
            stage = stage_name(entry)
            values = [entry.get("time", "")[5:].replace("T", " "), stage,
                      entry.get("file_name") or "—", model_name(entry), STATUS_NAMES.get(outcome(entry), "完成"),
                      duration_text(entry.get("duration_ms")), token_text(entry, "input"),
                      token_text(entry, "output"), token_text(entry, "total")]
            for column, text in enumerate(values):
                cell = QTableWidgetItem(str(text))
                cell.setTextAlignment((Qt.AlignLeft if column in (1, 2, 3) else Qt.AlignCenter) | Qt.AlignVCenter)
                hint = str(text)
                if column == 1:
                    hint += "\n" + ("功能记录" if entry.get("kind") == "operation" else "单次请求（历史记录无法还原功能总耗时）")
                    hint += "\n任务：" + (entry.get("task_id") or "—")
                if column == 8 and metrics(entry).get("missing"):
                    hint += f"\n{metrics(entry)['missing']} 次请求未返回用量，当前仅为已知用量。"
                cell.setToolTip(hint)
                if column == 4:
                    cell.setForeground(QColor(palette["danger" if outcome(entry) == "error" else "muted" if outcome(entry) in ("running", "incomplete", "skipped") else "success"]))
                self.table.setItem(row, column, cell)
        count = len(self.filtered_logs)
        pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page_label.setText(f"{self.current_page + 1} / {pages}")
        self.prev_btn.setEnabled(self.current_page > 0)
        self.next_btn.setEnabled(self.current_page < pages - 1)
        self.status_label.setWordWrap(False)
        self.status_label.setText(f"共 {count} 条 · 双击查看详情")
        durations = [item["duration_ms"] for item in self.filtered_logs if item.get("duration_ms") is not None]
        known = [metrics(item).get("total") for item in self.filtered_logs if item.get("token_applicable") is not False]
        unknown = any(value is None for value in known) or any(metrics(item).get("missing") for item in self.filtered_logs)
        total = sum(value for value in known if value is not None)
        token_label = f"{total:,}" + ("+" if unknown else "") if any(value is not None for value in known) else "—"
        values = [str(count), duration_text(sum(durations)) if durations else "—", token_label,
                  str(sum(outcome(item) == "error" for item in self.filtered_logs))]
        self.summary_labels[0][0].setText("记录数" if self.mode_combo.currentIndex() == 0 else "请求次数")
        for (_, value_label, _), value in zip(self.summary_labels, values):
            value_label.setText(value)

    def _show_detail(self, index):
        position = self.current_page * PAGE_SIZE + index.row()
        if 0 <= position < len(self.filtered_logs):
            dialog = LogDetailDialog(self.filtered_logs[position], self)
            polish_dialog(dialog)
            dialog.exec()

    def _change_page(self, step):
        pages = max(1, (len(self.filtered_logs) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.current_page = max(0, min(pages - 1, self.current_page + step))
        self._update_table()

    def _clear_logs(self):
        dialog = MessageBox("清空运行记录", "确定清空所有记录？此操作无法撤销。", self)
        polish_dialog(dialog)
        if dialog.exec():
            try:
                from videocaptioner.core.data.session import current_user
                if current_user():
                    current_user().clear_events()
                LLM_LOG_FILE.unlink(missing_ok=True)
                self._load_logs()
            except (OSError, ValueError) as error:
                InfoBar.error("清空失败", str(error), parent=self, position=InfoBarPosition.TOP)

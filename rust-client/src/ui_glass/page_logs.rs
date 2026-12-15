use crate::app::{Action, AppState};
use crate::bridge::{Response, State};
use crate::ui_glass::kit::UiKit;
use rust_glass::prelude::{Button, Icon};
use serde_json::{Map, Value};

pub const METHOD_QUERY: &str = "llm_logs.query";
pub const METHOD_OPEN_DETAIL: &str = "llm_logs.open_detail";
pub const METHOD_CLEAR: &str = "llm_logs.clear";

pub const PAGE_SIZE: usize = 50;

const MODE_OPTIONS: &[&str] = &["功能记录", "请求明细"];
const STAGE_OPTIONS: &[(&str, &str)] = &[
    ("", "全部功能"),
    ("transcribe", "语音转录"),
    ("split", "字幕断句"),
    ("optimize", "字幕校正"),
    ("translate", "字幕翻译"),
    ("synthesis", "视频导出"),
    ("connection", "连接测试"),
    ("subtitle", "字幕准备"),
];
const STATUS_OPTIONS: &[(&str, &str)] = &[
    ("", "全部状态"),
    ("success", "已完成"),
    ("error", "失败"),
    ("incomplete", "未完成"),
    ("skipped", "已跳过"),
];

const TABLE_WEIGHTS: &[f32] = &[1.2, 1.1, 2.0, 1.25, 0.9, 0.85, 0.85, 0.85, 0.95, 0.72];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Pending {
    Query,
    OpeningDetail,
    Clearing,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct LogTokenUsage {
    pub input: Option<i64>,
    pub output: Option<i64>,
    pub total: Option<i64>,
    pub cached: Option<i64>,
    pub reasoning: Option<i64>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LogEntry {
    pub id: String,
    pub time: String,
    pub stage: String,
    pub stage_name: String,
    pub file_name: String,
    pub task_id: String,
    pub model: String,
    pub outcome: String,
    pub kind: String,
    pub duration_ms: Option<i64>,
    pub tokens: LogTokenUsage,
    pub request_count: usize,
    pub token_applicable: bool,
}

impl LogEntry {
    fn from_value(value: &Value) -> Result<Self, String> {
        let obj = value
            .as_object()
            .ok_or_else(|| "运行记录条目不是对象".to_string())?;
        let id = string_field(obj, "id")
            .filter(|value| !value.is_empty())
            .ok_or_else(|| "运行记录条目缺少 id".to_string())?;
        let time = string_field(obj, "time").unwrap_or_default();
        let stage = string_field(obj, "stage").unwrap_or_default();
        let stage_name = string_field(obj, "stage_name")
            .filter(|value| !value.is_empty())
            .unwrap_or_else(|| stage_label(&stage).to_string());
        let file_name = string_field(obj, "file_name")
            .filter(|value| !value.is_empty())
            .unwrap_or_else(|| "—".to_string());
        let task_id = string_field(obj, "task_id").unwrap_or_else(|| "—".to_string());
        let model = string_field(obj, "model")
            .or_else(|| nested_model(obj))
            .filter(|value| !value.is_empty())
            .unwrap_or_else(|| "—".to_string());
        let outcome = string_field(obj, "outcome")
            .filter(|value| !value.is_empty())
            .unwrap_or_else(|| "success".to_string());
        let kind = string_field(obj, "kind").unwrap_or_default();
        let duration_ms = number_field(obj, "duration_ms").and_then(|value| {
            if value < 0.0 {
                None
            } else {
                Some(value.round() as i64)
            }
        });
        let tokens = obj
            .get("tokens")
            .and_then(Value::as_object)
            .map(parse_tokens)
            .unwrap_or_default();
        let request_count = obj
            .get("request_count")
            .and_then(Value::as_u64)
            .map(|value| value as usize)
            .unwrap_or(0);
        let token_applicable = obj
            .get("token_applicable")
            .and_then(Value::as_bool)
            .unwrap_or(true);
        Ok(Self {
            id,
            time,
            stage,
            stage_name,
            file_name,
            task_id,
            model,
            outcome,
            kind,
            duration_ms,
            tokens,
            request_count,
            token_applicable,
        })
    }

    fn outcome_label(&self) -> &'static str {
        status_label(&self.outcome)
    }

    fn input_text(&self) -> String {
        self.token_text(self.tokens.input)
    }

    fn output_text(&self) -> String {
        self.token_text(self.tokens.output)
    }

    fn total_text(&self) -> String {
        self.token_text(self.tokens.total)
    }

    fn token_text(&self, value: Option<i64>) -> String {
        if !self.token_applicable {
            return "不适用".to_string();
        }
        match value {
            Some(value) => format_count(value),
            None if self.kind == "operation" && self.request_count == 0 => "无模型请求".to_string(),
            None => "未返回".to_string(),
        }
    }
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct LogSummary {
    pub count: usize,
    pub duration_ms: i64,
    pub total_tokens: i64,
    pub errors: usize,
}

pub struct LogsPage {
    mode_index: usize,
    keyword: String,
    stage_index: usize,
    status_index: usize,
    page: usize,
    pages: usize,
    total: usize,
    entries: Vec<LogEntry>,
    summary: LogSummary,
    pending: Option<Pending>,
    reload_after_response: bool,
    auto_loaded: bool,
    task_active: bool,
    error: Option<String>,
    notice: Option<String>,
}

impl Default for LogsPage {
    fn default() -> Self {
        Self {
            mode_index: 0,
            keyword: String::new(),
            stage_index: 0,
            status_index: 0,
            page: 1,
            pages: 1,
            total: 0,
            entries: Vec::new(),
            summary: LogSummary::default(),
            pending: None,
            reload_after_response: false,
            auto_loaded: false,
            task_active: false,
            error: None,
            notice: None,
        }
    }
}

impl LogsPage {
    pub fn observe_state(&mut self, state: &State) {
        self.task_active = state.busy || state.subtitle_processing || state.batch_active;
    }

    pub fn mark_dispatch_failed(&mut self, message: impl Into<String>) {
        if self.pending.is_some() {
            self.pending = None;
            self.reload_after_response = false;
            self.error = Some(message.into());
            self.notice = None;
        }
    }

    pub fn handle_response(&mut self, method: &str, response: &Response) -> Option<Action> {
        match (method, self.pending) {
            (METHOD_QUERY, Some(Pending::Query)) => {
                self.pending = None;
                if let Some(message) = response_error(response) {
                    self.error = Some(message);
                    self.notice = None;
                } else if let Some(result) = response.result.as_ref() {
                    match parse_query_response(result) {
                        Ok(parsed) => {
                            self.entries = parsed.entries;
                            self.total = parsed.total;
                            self.page = parsed.page;
                            self.pages = parsed.pages;
                            self.summary = parsed.summary;
                            self.error = None;
                            self.notice = None;
                        }
                        Err(message) => {
                            self.error = Some(format!("无法解析运行记录: {message}"));
                            self.notice = None;
                        }
                    }
                } else {
                    self.error = Some("后台没有返回运行记录".to_string());
                    self.notice = None;
                }
                self.follow_up_query()
            }
            (METHOD_OPEN_DETAIL, Some(Pending::OpeningDetail)) => {
                self.pending = None;
                if let Some(message) = response_error(response) {
                    self.error = Some(message);
                    self.notice = None;
                } else {
                    self.error = None;
                    self.notice = Some("已关闭记录详情".to_string());
                }
                None
            }
            (METHOD_CLEAR, Some(Pending::Clearing)) => {
                self.pending = None;
                if let Some(message) = response_error(response) {
                    self.error = Some(message);
                    self.notice = None;
                    return None;
                }
                let cleared = response
                    .result
                    .as_ref()
                    .and_then(|result| result.get("cleared"))
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                if cleared {
                    self.error = None;
                    self.notice = Some("运行记录已清空".to_string());
                    self.entries.clear();
                    self.total = 0;
                    self.page = 1;
                    self.pages = 1;
                    self.summary = LogSummary::default();
                    self.pending = Some(Pending::Query);
                    Some(self.build_query_action())
                } else {
                    self.error = None;
                    self.notice = Some("已取消清空运行记录".to_string());
                    None
                }
            }
            _ => None,
        }
    }

    pub fn draw(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
    ) {
        if app_state.is_some_and(|state| state.is_ready())
            && !self.auto_loaded
            && self.pending.is_none()
        {
            self.auto_loaded = true;
            self.error = None;
            self.notice = None;
            self.pending = Some(Pending::Query);
            actions.push(self.build_query_action());
        }

        let mut filter_changed = false;
        let mut refresh_clicked = false;
        let mut clear_clicked = false;
        let mut previous_clicked = false;
        let mut next_clicked = false;
        let mut detail_target: Option<String> = None;
        let entries = self.entries.clone();

        ui.secondary("查看各功能耗时、模型用量与请求详情。");
        ui.space(3.0);

        let summary = self.summary;
        ui.grid(4, 10.0, |ui, column| {
            ui.card(|ui| {
                let (title, value) = match column {
                    0 => (
                        if self.mode_index == 0 {
                            "记录数"
                        } else {
                            "请求次数"
                        },
                        format_count(summary.count as i64),
                    ),
                    1 => (
                        "累计耗时",
                        if summary.count == 0 {
                            "—".to_string()
                        } else {
                            format_duration(Some(summary.duration_ms))
                        },
                    ),
                    2 => ("已返回 Token", format_optional_tokens(summary.total_tokens)),
                    _ => ("异常记录", format_count(summary.errors as i64)),
                };
                ui.caption(title);
                ui.space(1.0);
                ui.strong(&value);
            });
        });

        ui.space(3.0);
        ui.card(|ui| {
            ui.horizontal(|ui| {
                ui.subheading("筛选记录");
                if self.task_active {
                    ui.secondary("后台有任务正在运行，完成后点击刷新可查看最新记录。");
                }
            });
            ui.space(1.0);
            ui.weighted_row(&[1.0, 2.5, 1.2, 1.05], 10.0, |ui, column| match column {
                0 => {
                    ui.label("模式");
                    let mut mode = self.mode_index.min(MODE_OPTIONS.len() - 1);
                    if ui.combo(&mut mode, MODE_OPTIONS, 120.0) {
                        self.mode_index = mode;
                        filter_changed = true;
                    }
                }
                1 => {
                    ui.label("关键词");
                    if ui
                        .text_edit(&mut self.keyword, "搜索文件、任务或模型")
                        .changed()
                    {
                        filter_changed = true;
                    }
                }
                2 => {
                    ui.label("功能");
                    let labels = STAGE_OPTIONS
                        .iter()
                        .map(|(_, label)| *label)
                        .collect::<Vec<_>>();
                    let mut stage = self.stage_index.min(labels.len() - 1);
                    if ui.combo(&mut stage, &labels, 140.0) {
                        self.stage_index = stage;
                        filter_changed = true;
                    }
                }
                _ => {
                    ui.label("状态");
                    let labels = STATUS_OPTIONS
                        .iter()
                        .map(|(_, label)| *label)
                        .collect::<Vec<_>>();
                    let mut status = self.status_index.min(labels.len() - 1);
                    if ui.combo(&mut status, &labels, 120.0) {
                        self.status_index = status;
                        filter_changed = true;
                    }
                }
            });
            ui.space(2.0);
            ui.horizontal(|ui| {
                let refresh = ui.add(Button::new("刷新").icon(Icon::Forward));
                let clear = ui.add(Button::new("清空").icon(Icon::Trash));
                refresh_clicked = refresh.clicked();
                clear_clicked = clear.clicked();
                if self.pending.is_some() {
                    ui.secondary("正在等待后台响应...");
                } else {
                    ui.secondary("每页 50 条；清空操作会先弹出确认窗口。");
                }
            });
        });

        if let Some(error) = &self.error {
            ui.space(3.0);
            ui.card(|ui| {
                ui.subheading("读取运行记录失败");
                ui.label(error);
            });
        } else if let Some(notice) = &self.notice {
            ui.space(2.0);
            ui.secondary(notice);
        }

        ui.space(3.0);
        ui.card(|ui| {
            ui.horizontal(|ui| {
                ui.subheading("记录列表");
                ui.secondary(&format!(
                    "共 {} 条 · 第 {} / {} 页 · 点击“查看”打开详情",
                    self.total,
                    self.page.max(1),
                    self.pages.max(1)
                ));
            });
            ui.space(2.0);
            ui.weighted_row(TABLE_WEIGHTS, 6.0, |ui, column| {
                ui.strong(
                    [
                        "开始时间",
                        "功能",
                        "文件",
                        "模型",
                        "状态",
                        "耗时",
                        "输入 Token",
                        "输出 Token",
                        "总 Token",
                        "详情",
                    ][column],
                );
            });
            ui.space(1.0);
            ui.separator();
            ui.space(1.0);
            if entries.is_empty() {
                if self.pending == Some(Pending::Query) {
                    ui.subheading("正在读取运行记录");
                    ui.secondary("请稍候，正在从后台载入日志条目。");
                } else {
                    ui.subheading("暂无运行记录");
                    ui.secondary("执行转录、字幕处理或导出后，记录会自动显示在这里。");
                }
            } else {
                ui.scroll("logs_table_scroll", 420.0, |ui| {
                    for entry in &entries {
                        ui.weighted_row(TABLE_WEIGHTS, 6.0, |ui, column| match column {
                            0 => ui.secondary(&clip_text(&format_time(&entry.time), 18)),
                            1 => {
                                ui.label(&entry.stage_name);
                                if !entry.task_id.is_empty() && entry.task_id != "—" {
                                    ui.caption(&clip_text(&entry.task_id, 18));
                                }
                            }
                            2 => ui.label(&clip_text(&entry.file_name, 30)),
                            3 => ui.secondary(&clip_text(&entry.model, 22)),
                            4 => ui.strong(entry.outcome_label()),
                            5 => ui.secondary(&format_duration(entry.duration_ms)),
                            6 => ui.secondary(&entry.input_text()),
                            7 => ui.secondary(&entry.output_text()),
                            8 => ui.secondary(&entry.total_text()),
                            _ => {
                                if ui.button("查看").clicked() {
                                    detail_target = Some(entry.id.clone());
                                }
                            }
                        });
                        ui.space(1.0);
                        ui.separator();
                        ui.space(1.0);
                    }
                });
            }
        });

        ui.space(3.0);
        ui.card(|ui| {
            ui.horizontal(|ui| {
                ui.secondary(&format!(
                    "共 {} 条 · {}",
                    self.total,
                    if self.pending == Some(Pending::Query) {
                        "正在加载"
                    } else {
                        "点击“查看”打开请求与用量详情"
                    }
                ));
                previous_clicked = ui.button("上一页").clicked();
                ui.label(&format!("{} / {}", self.page.max(1), self.pages.max(1)));
                next_clicked = ui.button("下一页").clicked();
            });
        });

        if filter_changed {
            self.page = 1;
            self.queue_reload(actions);
        } else if refresh_clicked {
            self.queue_reload(actions);
        } else if previous_clicked {
            if self.page > 1 {
                self.page -= 1;
                self.queue_reload(actions);
            }
        } else if next_clicked {
            if self.page < self.pages {
                self.page += 1;
                self.queue_reload(actions);
            }
        } else if clear_clicked {
            if self.pending.is_none() {
                self.pending = Some(Pending::Clearing);
                self.reload_after_response = false;
                self.error = None;
                self.notice = None;
                actions.push(raw_request(METHOD_CLEAR, Map::new()));
            } else {
                self.reload_after_response = true;
            }
        }

        if let Some(id) = detail_target {
            if self.pending.is_none() {
                self.pending = Some(Pending::OpeningDetail);
                self.error = None;
                self.notice = None;
                let mut params = Map::new();
                params.insert("id".to_string(), Value::String(id));
                actions.push(raw_request(METHOD_OPEN_DETAIL, params));
            }
        }
    }

    fn queue_reload(&mut self, actions: &mut Vec<Action>) {
        self.error = None;
        self.notice = None;
        if self.pending.is_none() {
            self.pending = Some(Pending::Query);
            actions.push(self.build_query_action());
        } else {
            self.reload_after_response = true;
        }
    }

    fn follow_up_query(&mut self) -> Option<Action> {
        if !self.reload_after_response {
            return None;
        }
        self.reload_after_response = false;
        self.pending = Some(Pending::Query);
        Some(self.build_query_action())
    }

    fn build_query_action(&self) -> Action {
        let mut params = Map::new();
        params.insert(
            "mode".to_string(),
            Value::String(
                if self.mode_index == 0 {
                    "operations"
                } else {
                    "all"
                }
                .to_string(),
            ),
        );
        let keyword = self.keyword.trim();
        if !keyword.is_empty() {
            params.insert("keyword".to_string(), Value::String(keyword.to_string()));
        }
        if let Some((stage, _)) = STAGE_OPTIONS.get(self.stage_index) {
            if !stage.is_empty() {
                params.insert("stage".to_string(), Value::String((*stage).to_string()));
            }
        }
        if let Some((status, _)) = STATUS_OPTIONS.get(self.status_index) {
            if !status.is_empty() {
                params.insert("status".to_string(), Value::String((*status).to_string()));
            }
        }
        params.insert(
            "page".to_string(),
            Value::Number((self.page.max(1) as u64).into()),
        );
        params.insert(
            "page_size".to_string(),
            Value::Number((PAGE_SIZE as u64).into()),
        );
        raw_request(METHOD_QUERY, params)
    }
}

struct ParsedQuery {
    entries: Vec<LogEntry>,
    total: usize,
    page: usize,
    pages: usize,
    summary: LogSummary,
}

fn parse_query_response(value: &Value) -> Result<ParsedQuery, String> {
    let obj = value
        .as_object()
        .ok_or_else(|| "查询结果不是对象".to_string())?;
    let raw_entries = obj
        .get("entries")
        .and_then(Value::as_array)
        .ok_or_else(|| "查询结果缺少 entries".to_string())?;
    let mut entries = Vec::with_capacity(raw_entries.len());
    for item in raw_entries {
        entries.push(LogEntry::from_value(item)?);
    }
    let total = obj
        .get("total")
        .and_then(Value::as_u64)
        .map(|value| value as usize)
        .unwrap_or(entries.len());
    let pages = obj
        .get("pages")
        .and_then(Value::as_u64)
        .map(|value| value.max(1) as usize)
        .unwrap_or_else(|| count_pages(total));
    let page = obj
        .get("page")
        .and_then(Value::as_u64)
        .map(|value| value.max(1) as usize)
        .unwrap_or(1)
        .min(pages);
    let summary_obj = obj.get("summary").and_then(Value::as_object);
    let summary = LogSummary {
        count: summary_u64(summary_obj, "count")
            .map(|value| value as usize)
            .unwrap_or(total),
        duration_ms: summary_i64(summary_obj, "duration_ms").unwrap_or(0),
        total_tokens: summary_i64(summary_obj, "total_tokens").unwrap_or(0),
        errors: summary_u64(summary_obj, "errors")
            .map(|value| value as usize)
            .unwrap_or(0),
    };
    Ok(ParsedQuery {
        entries,
        total,
        page,
        pages,
        summary,
    })
}

fn parse_tokens(obj: &Map<String, Value>) -> LogTokenUsage {
    LogTokenUsage {
        input: token_value(obj, "input"),
        output: token_value(obj, "output"),
        total: token_value(obj, "total"),
        cached: token_value(obj, "cached"),
        reasoning: token_value(obj, "reasoning"),
    }
}

fn token_value(obj: &Map<String, Value>, key: &str) -> Option<i64> {
    obj.get(key).and_then(|value| {
        value
            .as_i64()
            .or_else(|| value.as_u64().and_then(|v| i64::try_from(v).ok()))
            .or_else(|| {
                value
                    .as_f64()
                    .filter(|v| v.is_finite() && *v >= 0.0)
                    .map(|v| v.round() as i64)
            })
            .filter(|value| *value >= 0)
    })
}

fn nested_model(obj: &Map<String, Value>) -> Option<String> {
    obj.get("request")
        .and_then(Value::as_object)
        .and_then(|request| string_field(request, "model"))
}

fn string_field(obj: &Map<String, Value>, key: &str) -> Option<String> {
    obj.get(key).and_then(Value::as_str).map(str::to_string)
}

fn number_field(obj: &Map<String, Value>, key: &str) -> Option<f64> {
    let value = obj.get(key)?;
    if value.is_boolean() {
        return None;
    }
    value.as_f64()
}

fn summary_u64(obj: Option<&Map<String, Value>>, key: &str) -> Option<u64> {
    obj?.get(key)?.as_u64()
}

fn summary_i64(obj: Option<&Map<String, Value>>, key: &str) -> Option<i64> {
    let value = obj?.get(key)?;
    value
        .as_i64()
        .or_else(|| value.as_u64().and_then(|v| i64::try_from(v).ok()))
        .or_else(|| {
            value
                .as_f64()
                .filter(|v| v.is_finite() && *v >= 0.0)
                .map(|v| v.round() as i64)
        })
}

fn count_pages(total: usize) -> usize {
    if total == 0 {
        1
    } else {
        total.div_ceil(PAGE_SIZE)
    }
}

fn stage_label(stage: &str) -> &str {
    match stage {
        "transcribe" => "语音转录",
        "split" => "字幕断句",
        "optimize" => "字幕校正",
        "translate" => "字幕翻译",
        "synthesis" => "视频导出",
        "connection" => "连接测试",
        "subtitle" => "字幕准备",
        _ => "其他请求",
    }
}

fn status_label(status: &str) -> &'static str {
    match status {
        "success" => "完成",
        "error" => "失败",
        "running" => "进行中",
        "skipped" => "已跳过",
        "incomplete" => "未完成",
        _ => "完成",
    }
}

fn format_time(value: &str) -> String {
    let compact = value.replace('T', " ");
    if compact.is_empty() {
        return "—".to_string();
    }
    let looks_like_iso_date = compact.chars().nth(4) == Some('-');
    let source: String = if looks_like_iso_date {
        compact.chars().skip(5).take(16).collect()
    } else {
        compact.chars().take(19).collect()
    };
    source.trim().to_string()
}

fn format_duration(value: Option<i64>) -> String {
    let Some(value) = value else {
        return "—".to_string();
    };
    if value < 0 {
        return "—".to_string();
    }
    if value < 1_000 {
        format!("{} ms", format_count(value))
    } else if value < 60_000 {
        format!("{:.2} s", value as f64 / 1_000.0)
    } else {
        format!(
            "{} 分 {:.1} 秒",
            value / 60_000,
            (value % 60_000) as f64 / 1_000.0
        )
    }
}

fn format_count(value: i64) -> String {
    let sign = if value < 0 { "-" } else { "" };
    let digits = value.unsigned_abs().to_string();
    let mut out = String::new();
    for (index, ch) in digits.chars().enumerate() {
        if index > 0 && (digits.len() - index) % 3 == 0 {
            out.push(',');
        }
        out.push(ch);
    }
    format!("{sign}{out}")
}

fn format_optional_tokens(value: i64) -> String {
    if value <= 0 {
        "—".to_string()
    } else {
        format_count(value)
    }
}

fn clip_text(value: &str, max_chars: usize) -> String {
    let count = value.chars().count();
    if count <= max_chars {
        return value.to_string();
    }
    let mut out: String = value.chars().take(max_chars.saturating_sub(1)).collect();
    out.push('…');
    out
}

fn raw_request(method: &str, params: Map<String, Value>) -> Action {
    Action::RawRequest {
        method: method.to_string(),
        params: Value::Object(params),
    }
}

fn response_error(response: &Response) -> Option<String> {
    if response.ok {
        return None;
    }
    Some(match &response.error {
        Some(error) => format!("{}: {}", error.code, error.message),
        None => "后台返回失败，但没有提供错误信息".to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::{BridgeError, RequestId};
    use serde_json::json;

    fn success(result: Value) -> Response {
        Response::success(RequestId::new("test"), result)
    }

    fn failure(code: &str, message: &str) -> Response {
        Response::failure(
            Some(RequestId::new("test")),
            BridgeError::new(code, message),
        )
    }

    fn entry(id: &str) -> Value {
        json!({
            "id": id,
            "time": "2026-12-15T23:20:30",
            "stage": "translate",
            "stage_name": "字幕翻译",
            "file_name": "demo.mp4",
            "task_id": "task-1",
            "model": "deepseek-chat",
            "outcome": "success",
            "kind": "operation",
            "duration_ms": 1520,
            "request_count": 2,
            "tokens": {"input": 1200, "output": 300, "total": 1500},
            "token_applicable": true
        })
    }

    fn page_with_entries() -> LogsPage {
        let mut page = LogsPage::default();
        page.pending = Some(Pending::Query);
        page.handle_response(
            METHOD_QUERY,
            &success(json!({
                "entries": [entry("op-1")],
                "total": 51,
                "page": 1,
                "pages": 2,
                "summary": {
                    "count": 51,
                    "duration_ms": 1520,
                    "total_tokens": 1500,
                    "errors": 3
                }
            })),
        );
        page
    }

    #[test]
    fn parses_query_entries_and_summary() {
        let page = page_with_entries();
        assert_eq!(page.pending, None);
        assert_eq!(page.entries.len(), 1);
        assert_eq!(page.entries[0].stage_name, "字幕翻译");
        assert_eq!(page.entries[0].total_text(), "1,500");
        assert_eq!(page.total, 51);
        assert_eq!(page.pages, 2);
        assert_eq!(page.summary.errors, 3);
    }

    #[test]
    fn builds_trimmed_query_params_for_operations() {
        let mut page = LogsPage::default();
        page.mode_index = 0;
        page.keyword = "  demo.mp4  ".to_string();
        page.stage_index = 4;
        page.status_index = 2;
        page.page = 3;
        let action = page.build_query_action();
        assert_eq!(action.method(), METHOD_QUERY);
        assert_eq!(
            action.params(),
            json!({
                "mode": "operations",
                "keyword": "demo.mp4",
                "stage": "translate",
                "status": "error",
                "page": 3,
                "page_size": 50
            })
        );
    }

    #[test]
    fn all_requests_mode_omits_empty_filters() {
        let mut page = LogsPage::default();
        page.mode_index = 1;
        page.keyword = "   ".to_string();
        let action = page.build_query_action();
        let params = action.params();
        assert_eq!(params["mode"], json!("all"));
        assert!(params.get("keyword").is_none());
        assert!(params.get("stage").is_none());
        assert!(params.get("status").is_none());
    }

    #[test]
    fn clear_cancel_keeps_entries_and_explains() {
        let mut page = page_with_entries();
        page.pending = Some(Pending::Clearing);
        let follow = page.handle_response(METHOD_CLEAR, &success(json!({"cleared": false})));
        assert!(follow.is_none());
        assert_eq!(page.pending, None);
        assert_eq!(page.entries.len(), 1);
        assert!(page.notice.unwrap().contains("取消"));
    }

    #[test]
    fn clear_confirmed_resets_and_reloads() {
        let mut page = page_with_entries();
        page.pending = Some(Pending::Clearing);
        let follow = page
            .handle_response(METHOD_CLEAR, &success(json!({"cleared": true})))
            .expect("clear confirmed should re-query");
        assert_eq!(follow.method(), METHOD_QUERY);
        assert_eq!(page.pending, Some(Pending::Query));
        assert!(page.entries.is_empty());
        assert_eq!(page.total, 0);
    }

    #[test]
    fn detail_response_and_backend_error_are_readable() {
        let mut page = page_with_entries();
        page.pending = Some(Pending::OpeningDetail);
        page.handle_response(METHOD_OPEN_DETAIL, &success(json!({"opened": true})));
        assert!(page.notice.as_deref().unwrap().contains("详情"));

        page.pending = Some(Pending::Query);
        page.handle_response(METHOD_QUERY, &failure("INTERNAL", "日志文件不可读"));
        assert_eq!(page.pending, None);
        assert!(page.error.as_deref().unwrap().contains("日志文件不可读"));
    }

    #[test]
    fn filter_change_during_query_queues_one_follow_up() {
        let mut page = page_with_entries();
        page.pending = Some(Pending::Query);
        page.reload_after_response = true;
        let follow = page
            .handle_response(
                METHOD_QUERY,
                &success(json!({
                    "entries": [],
                    "total": 0,
                    "page": 1,
                    "pages": 1,
                    "summary": {"count": 0, "duration_ms": 0, "total_tokens": 0, "errors": 0}
                })),
            )
            .expect("filter change should send a fresh query");
        assert_eq!(follow.method(), METHOD_QUERY);
        assert_eq!(page.pending, Some(Pending::Query));
        assert!(!page.reload_after_response);
    }

    #[test]
    fn malformed_response_is_rejected_without_panicking() {
        let mut page = page_with_entries();
        page.pending = Some(Pending::Query);
        page.handle_response(METHOD_QUERY, &success(json!({"entries": "bad"})));
        assert_eq!(page.pending, None);
        assert!(page.error.as_deref().unwrap().contains("entries"));
        assert_eq!(page.entries.len(), 1);
    }

    #[test]
    fn duration_tokens_time_and_clipping_format_readably() {
        assert_eq!(format_duration(Some(420)), "420 ms");
        assert_eq!(format_duration(Some(1520)), "1.52 s");
        assert_eq!(format_duration(Some(65_400)), "1 分 5.4 秒");
        assert_eq!(format_count(1_234_567), "1,234,567");
        assert_eq!(format_time("2026-12-15T23:20:30"), "12-15 23:20:30");
        assert_eq!(clip_text("abcdef", 4), "abc…");
    }

    #[test]
    fn dispatch_failure_clears_pending_and_shows_error() {
        let mut page = LogsPage::default();
        page.pending = Some(Pending::Query);
        page.mark_dispatch_failed("bridge closed");
        assert_eq!(page.pending, None);
        assert_eq!(page.error.as_deref(), Some("bridge closed"));
        assert_eq!(page.notice, None);
    }
}

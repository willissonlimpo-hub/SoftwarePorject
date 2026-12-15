use crate::app::{Action, AppState};
use crate::bridge::{Event, Response, State};
use crate::ui_glass::kit::UiKit;
use crate::ui_glass::store::build_pick_file_params;
use rust_glass::input::Key;
use rust_glass::prelude::{Button, Icon, MenuButton, MenuItem};
use rust_glass::widgets::progress::ProgressBar;
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::path::PathBuf;

pub const METHOD_LOAD: &str = "subtitle.load";
pub const METHOD_GET: &str = "subtitle.get";
pub const METHOD_UPDATE: &str = "subtitle.update";
pub const METHOD_MERGE: &str = "subtitle.merge";
pub const METHOD_DELETE: &str = "subtitle.delete";
pub const METHOD_RETRANSLATE: &str = "subtitle.retranslate";
pub const METHOD_PROCESS: &str = "subtitle.process";
pub const METHOD_CANCEL: &str = "subtitle.cancel";
pub const METHOD_SAVE: &str = "subtitle.save";
pub const METHOD_PICK_FILE: &str = "dialog.pick_file";
pub const METHOD_VIDEO_OPEN: &str = "video.open";
pub const METHOD_VIDEO_PLAY: &str = "video.play_segment";
pub const METHOD_OPEN_PROMPT: &str = "dialog.open_prompt";
pub const METHOD_OPEN_SETTINGS: &str = "dialog.open_subtitle_settings";

const SUBTITLE_FILTERS: &str = "字幕文件 (*.srt *.ass *.vtt *.json);;所有文件 (*.*)";
const SAVE_FORMATS: &[&str] = &["srt", "ass", "vtt", "json", "txt"];
const SUBTITLE_LAYOUTS: &[&str] = &["原文在上", "译文在上", "仅原文", "仅译文"];
const TARGET_LANGUAGES: &[&str] = &[
    "简体中文",
    "繁体中文",
    "英语",
    "英语(美国)",
    "英语(英国)",
    "日本語",
    "韩语",
    "粤语",
    "泰语",
    "越南语",
    "法语",
    "德语",
    "西班牙语",
    "俄语",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SubtitleSegment {
    pub id: String,
    pub start_ms: u64,
    pub end_ms: u64,
    pub original: String,
    pub translated: String,
}

impl SubtitleSegment {
    fn from_value(value: &Value) -> Result<Self, String> {
        let obj = value
            .as_object()
            .ok_or_else(|| "字幕片段不是对象".to_string())?;
        let id = obj
            .get("id")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|id| !id.is_empty())
            .ok_or_else(|| "字幕片段缺少 id".to_string())?
            .to_string();
        let start_ms = required_u64(obj, "start_ms")?;
        let end_ms = required_u64(obj, "end_ms")?;
        if end_ms < start_ms {
            return Err(format!("字幕片段 {id} 的结束时间早于开始时间"));
        }
        let original = optional_string(obj, "original").unwrap_or_default();
        let translated = optional_string(obj, "translated").unwrap_or_default();
        Ok(Self {
            id,
            start_ms,
            end_ms,
            original,
            translated,
        })
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct SubtitleDocument {
    path: Option<String>,
    video_path: Option<String>,
    layout: Option<String>,
    processing: bool,
    segments: Vec<SubtitleSegment>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Pending {
    Loading,
    Refreshing,
    PickingOpen,
    PickingSave,
    OpeningVideo,
    OpeningPrompt,
    OpeningSettings,
    Updating,
    Merging,
    Deleting,
    Retranslating,
    Saving,
    Processing,
    Cancelling,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum EditColumn {
    Original,
    Translated,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum RowMenuAction {
    Merge,
    Delete,
    Retranslate,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum ProcessKind {
    Optimize,
    Retranslate,
}

pub struct EditPage {
    document: Option<SubtitleDocument>,
    selected_ids: BTreeSet<String>,
    current_id: Option<String>,
    editing_cell: Option<EditColumn>,
    context_row: Option<String>,
    draft_start: String,
    draft_end: String,
    draft_original: String,
    draft_translated: String,
    draft_dirty: bool,
    manual_path: String,
    save_format_index: usize,
    pending: Option<Pending>,
    error: Option<String>,
    notice: Option<String>,
    processing: bool,
    process_starting: bool,
    process_kind: Option<ProcessKind>,
    process_task_id: Option<String>,
    percent: u8,
    status_message: String,
    video_window_id: Option<String>,
    auto_load_path: Option<String>,
    checked_current: bool,
}

impl Default for EditPage {
    fn default() -> Self {
        Self {
            document: None,
            selected_ids: BTreeSet::new(),
            current_id: None,
            editing_cell: None,
            context_row: None,
            draft_start: String::new(),
            draft_end: String::new(),
            draft_original: String::new(),
            draft_translated: String::new(),
            draft_dirty: false,
            manual_path: String::new(),
            save_format_index: 0,
            pending: None,
            error: None,
            notice: None,
            processing: false,
            process_starting: false,
            process_kind: None,
            process_task_id: None,
            percent: 0,
            status_message: String::new(),
            video_window_id: None,
            auto_load_path: None,
            checked_current: false,
        }
    }
}

impl EditPage {
    pub fn begin_load_path(&mut self, path: impl Into<String>) -> Option<Action> {
        let path = normalize_path(&path.into());
        if path.is_empty() {
            self.error = Some("请先填写字幕文件路径".to_string());
            self.notice = None;
            return None;
        }
        self.pending = Some(Pending::Loading);
        self.error = None;
        self.notice = Some("正在读取字幕文件...".to_string());
        Some(raw_request(METHOD_LOAD, json!({ "path": path })))
    }

    pub fn ensure_loaded(&mut self, path: Option<&str>) -> Option<Action> {
        if self.pending.is_some() || self.processing {
            return None;
        }
        let incoming = path.map(normalize_path).filter(|path| !path.is_empty());
        if let Some(path) = incoming {
            if self.auto_load_path.as_deref() == Some(path.as_str()) {
                return None;
            }
            self.auto_load_path = Some(path.clone());
            if self
                .document
                .as_ref()
                .and_then(|document| document.path.as_deref())
                == Some(path.as_str())
            {
                return None;
            }
            return self.begin_load_path(path);
        }
        if !self.checked_current {
            self.checked_current = true;
            self.pending = Some(Pending::Refreshing);
            self.error = None;
            return Some(raw_request(METHOD_GET, json!({})));
        }
        None
    }

    pub fn observe_state(&mut self, state: &State) {
        if state.subtitle_processing || (state.busy && state.stage == "subtitle_processing") {
            self.processing = true;
            if state.task_id.is_some() {
                self.process_task_id = state.task_id.clone();
            }
            if self.status_message.is_empty() || self.status_message.starts_with("正在启动") {
                self.status_message = "正在处理字幕...".to_string();
            }
            self.percent = self.percent.max(1);
        }
    }

    pub fn mark_dispatch_failed(&mut self, message: impl Into<String>) {
        let had_pending = self.pending.is_some();
        let was_processing = self.processing || matches!(self.pending, Some(Pending::Processing));
        self.pending = None;
        self.process_starting = false;
        self.process_kind = None;
        if was_processing {
            self.processing = false;
            self.process_task_id = None;
            self.status_message = "字幕处理失败".to_string();
        }
        if had_pending || was_processing {
            self.error = Some(message.into());
            self.notice = None;
        }
    }

    pub fn handle_response(&mut self, method: &str, response: &Response) -> Option<Action> {
        match method {
            METHOD_PICK_FILE => self.handle_pick_response(response),
            METHOD_VIDEO_OPEN if self.pending == Some(Pending::OpeningVideo) => {
                self.handle_video_open_response(response)
            }
            METHOD_OPEN_PROMPT if self.pending == Some(Pending::OpeningPrompt) => {
                self.handle_dialog_response(response, "翻译提示词")
            }
            METHOD_OPEN_SETTINGS if self.pending == Some(Pending::OpeningSettings) => {
                self.handle_dialog_response(response, "字幕处理参数")
            }
            METHOD_LOAD if self.pending == Some(Pending::Loading) => {
                self.handle_load_response(response, false)
            }
            METHOD_GET if self.pending == Some(Pending::Refreshing) => {
                self.handle_load_response(response, true)
            }
            METHOD_UPDATE if self.pending == Some(Pending::Updating) => {
                self.handle_segments_response(response, "字幕片段已更新")
            }
            METHOD_MERGE if self.pending == Some(Pending::Merging) => {
                self.handle_segments_response(response, "已合并所选字幕")
            }
            METHOD_DELETE if self.pending == Some(Pending::Deleting) => {
                self.handle_segments_response(response, "已删除所选字幕")
            }
            METHOD_RETRANSLATE if self.pending == Some(Pending::Retranslating) => {
                self.handle_process_response(response)
            }
            METHOD_SAVE if self.pending == Some(Pending::Saving) => {
                self.handle_save_response(response)
            }
            METHOD_PROCESS if self.pending == Some(Pending::Processing) => {
                self.handle_process_response(response)
            }
            METHOD_CANCEL if self.pending == Some(Pending::Cancelling) => {
                self.handle_cancel_response(response)
            }
            _ => None,
        }
    }

    pub fn handle_event(&mut self, event: &Event) -> bool {
        match event.event.as_str() {
            "subtitle.updated" => self.apply_subtitle_updated(&event.data),
            "task.progress"
                if event.data.get("stage").and_then(Value::as_str) == Some("subtitle") =>
            {
                if !self.accepts_process_event(&event.data) {
                    return false;
                }
                self.percent = event
                    .data
                    .get("percent")
                    .and_then(Value::as_f64)
                    .unwrap_or(self.percent as f64)
                    .clamp(0.0, 100.0)
                    .round() as u8;
                if let Some(message) = value_non_empty(&event.data, "message") {
                    self.status_message = message.to_string();
                }
                true
            }
            "task.finished"
                if event.data.get("stage").and_then(Value::as_str) == Some("subtitle") =>
            {
                if !self.accepts_process_event(&event.data) {
                    return false;
                }
                self.finish_processing(
                    value_non_empty(&event.data, "summary")
                        .unwrap_or("字幕处理完成")
                        .to_string(),
                );
                true
            }
            "task.error" if event.data.get("stage").and_then(Value::as_str) == Some("subtitle") => {
                if !self.accepts_process_event(&event.data) {
                    return false;
                }
                let message = value_non_empty(&event.data, "message")
                    .unwrap_or("字幕处理失败，后台没有提供详细原因")
                    .to_string();
                self.fail_processing(message);
                true
            }
            "task.cancelled"
                if event.data.get("stage").and_then(Value::as_str) == Some("subtitle") =>
            {
                if !self.accepts_process_event(&event.data) {
                    return false;
                }
                self.finish_cancelled();
                true
            }
            _ => false,
        }
    }

    pub fn draw(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
    ) {
        if let Some(app_state) = app_state.filter(|state| state.is_ready()) {
            let state = &app_state.state;
            self.observe_state(state);
            let subtitle_active =
                state.subtitle_processing || (state.busy && state.stage == "subtitle_processing");
            if subtitle_active {
                // The auto workflow enters this tab while subtitle processing is
                // already running. subtitle.load is rejected with BUSY, whereas
                // subtitle.get is safe and returns the live model.
                if self.document.is_none() && self.pending.is_none() {
                    self.pending = Some(Pending::Refreshing);
                    self.error = None;
                    actions.push(raw_request(METHOD_GET, json!({})));
                }
            } else if !state.busy {
                if let Some(action) = self.ensure_loaded(state.subtitle_path.as_deref()) {
                    actions.push(action);
                }
            }
        }

        ui.heading("编辑字幕");
        ui.space(4.0);

        ui.card(|ui| {
            self.draw_toolbar(ui, actions);
            ui.space(2.0);
            ui.separator();
            ui.space(2.0);
            self.draw_process_settings(ui, app_state, actions);
        });

        if let Some(error) = &self.error {
            ui.space(3.0);
            ui.card(|ui| {
                ui.subheading("需要处理");
                ui.label(error);
            });
        } else if let Some(notice) = &self.notice {
            ui.space(2.0);
            ui.secondary(notice);
        }

        ui.space(3.0);
        let has_segments = self
            .document
            .as_ref()
            .is_some_and(|document| !document.segments.is_empty());
        let need_translate = config_bool(app_state, "need_translate", false);
        if has_segments {
            self.draw_segment_table(ui, need_translate, actions);
        } else {
            self.draw_empty_state(ui);
        }

        ui.space(3.0);
        self.draw_footer(ui, actions);
    }

    fn handle_pick_response(&mut self, response: &Response) -> Option<Action> {
        let pending = self.pending?;
        if !matches!(pending, Pending::PickingOpen | Pending::PickingSave) {
            return None;
        }
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let result = response.result.as_ref().and_then(Value::as_object);
        let cancelled = result
            .and_then(|item| item.get("cancelled"))
            .and_then(Value::as_bool)
            .unwrap_or(false);
        if cancelled {
            self.notice = Some("已取消选择文件".to_string());
            return None;
        }
        let path = result
            .and_then(|item| item.get("paths"))
            .and_then(Value::as_array)
            .and_then(|paths| {
                paths
                    .iter()
                    .filter_map(Value::as_str)
                    .find(|p| !p.trim().is_empty())
            });
        let Some(path) = path else {
            self.error = Some("文件对话框没有返回可用路径".to_string());
            self.notice = None;
            return None;
        };
        match pending {
            Pending::PickingOpen => self.begin_load_path(path),
            Pending::PickingSave => {
                let format = SAVE_FORMATS
                    .get(self.save_format_index)
                    .copied()
                    .unwrap_or("srt");
                let output = with_extension(path, format);
                self.pending = Some(Pending::Saving);
                self.error = None;
                self.notice = Some("正在保存字幕...".to_string());
                Some(raw_request(
                    METHOD_SAVE,
                    json!({ "path": output, "format": format }),
                ))
            }
            _ => None,
        }
    }

    fn handle_dialog_response(&mut self, response: &Response, label: &str) -> Option<Action> {
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
        } else {
            self.error = None;
            self.notice = Some(format!("已关闭{label}窗口，配置变更会自动同步。"));
        }
        None
    }

    fn handle_video_open_response(&mut self, response: &Response) -> Option<Action> {
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let Some(window_id) = response
            .result
            .as_ref()
            .and_then(|result| value_non_empty(result, "window_id"))
        else {
            self.error = Some("后台没有返回视频窗口编号".to_string());
            self.notice = None;
            return None;
        };
        self.video_window_id = Some(window_id.to_string());
        self.error = None;
        self.notice = Some("已打开视频预览；点击字幕行可播放对应片段。".to_string());
        None
    }

    fn handle_load_response(&mut self, response: &Response, is_refresh: bool) -> Option<Action> {
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let Some(result) = response.result.as_ref() else {
            self.error = Some("后台没有返回字幕结果".to_string());
            self.notice = None;
            return None;
        };
        match parse_document(result) {
            Ok(document) => {
                let has_path = document.path.is_some();
                self.manual_path = document.path.clone().unwrap_or_default();
                self.auto_load_path = document.path.clone();
                self.processing = document.processing;
                self.process_starting = document.processing;
                self.process_kind = None;
                self.process_task_id = None;
                if document.processing {
                    self.status_message = "正在处理字幕...".to_string();
                    self.percent = self.percent.max(1);
                }
                let first = document.segments.first().map(|segment| segment.id.clone());
                let empty = document.segments.is_empty();
                self.document = Some(document);
                self.selected_ids.clear();
                if let Some(id) = first.clone() {
                    self.selected_ids.insert(id);
                }
                self.current_id = first;
                self.editing_cell = None;
                self.context_row = None;
                self.load_draft();
                self.error = None;
                self.notice = if !has_path && empty {
                    None
                } else if empty {
                    Some("已读取字幕文件，但其中没有字幕片段".to_string())
                } else if is_refresh {
                    Some("字幕列表已刷新".to_string())
                } else {
                    Some("字幕文件已加载".to_string())
                };
            }
            Err(message) => {
                self.error = Some(message);
                self.notice = None;
            }
        }
        None
    }

    fn handle_segments_response(
        &mut self,
        response: &Response,
        success_notice: &str,
    ) -> Option<Action> {
        let pending = self.pending;
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let Some(result) = response.result.as_ref() else {
            self.error = Some("后台没有返回字幕片段".to_string());
            self.notice = None;
            return None;
        };
        match parse_segments_result(result) {
            Ok(segments) => {
                let old_order = self
                    .document
                    .as_ref()
                    .map(|document| {
                        document
                            .segments
                            .iter()
                            .map(|segment| segment.id.clone())
                            .collect::<Vec<_>>()
                    })
                    .unwrap_or_default();
                let merged_anchor = (pending == Some(Pending::Merging))
                    .then(|| {
                        old_order
                            .iter()
                            .position(|id| self.selected_ids.contains(id))
                    })
                    .flatten()
                    .and_then(|index| segments.get(index).map(|segment| segment.id.clone()))
                    .or_else(|| segments.first().map(|segment| segment.id.clone()));
                if let Some(document) = self.document.as_mut() {
                    document.segments = segments;
                }
                match pending {
                    Some(Pending::Deleting) => {
                        self.current_id = None;
                        self.selected_ids.clear();
                        self.select_first();
                    }
                    Some(Pending::Merging) => {
                        self.current_id = merged_anchor.clone();
                        self.selected_ids.clear();
                        if let Some(id) = merged_anchor {
                            self.selected_ids.insert(id);
                        }
                        self.load_draft();
                    }
                    _ => {
                        self.reconcile_selection();
                        self.load_draft();
                    }
                }
                self.editing_cell = None;
                self.context_row = None;
                self.error = None;
                self.notice = Some(success_notice.to_string());
            }
            Err(message) => {
                self.error = Some(message);
                self.notice = None;
            }
        }
        None
    }

    fn handle_save_response(&mut self, response: &Response) -> Option<Action> {
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let path = response
            .result
            .as_ref()
            .and_then(|result| value_non_empty(result, "path"))
            .unwrap_or("目标文件")
            .to_string();
        self.error = None;
        self.notice = Some(format!("字幕已保存至：{path}"));
        None
    }

    fn handle_process_response(&mut self, response: &Response) -> Option<Action> {
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.fail_processing(message);
            return None;
        }
        let task_id = response
            .result
            .as_ref()
            .and_then(|result| value_non_empty(result, "task_id"))
            .map(str::to_string);
        if task_id.is_none() {
            self.fail_processing("后台返回的字幕任务编号为空".to_string());
            return None;
        }
        self.process_task_id = task_id;
        if self.process_starting {
            self.process_starting = false;
            if self.processing {
                self.percent = self.percent.max(1);
                self.status_message = match self.process_kind {
                    Some(ProcessKind::Retranslate) => "正在重新翻译所选字幕...".to_string(),
                    _ => "正在处理字幕...".to_string(),
                };
            }
        }
        None
    }

    fn handle_cancel_response(&mut self, response: &Response) -> Option<Action> {
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let cancelled = response
            .result
            .as_ref()
            .and_then(|result| result.get("cancelled"))
            .and_then(Value::as_bool)
            .unwrap_or(false);
        if cancelled {
            self.finish_cancelled();
        } else {
            self.error = None;
            self.notice = Some("当前任务暂不支持立即停止，完成后才会结束。".to_string());
        }
        None
    }

    fn apply_subtitle_updated(&mut self, data: &Value) -> bool {
        let event_task = value_non_empty(data, "task_id");
        if let (Some(current), Some(incoming)) = (self.process_task_id.as_deref(), event_task) {
            if current != incoming {
                return false;
            }
        }
        let mode = data.get("mode").and_then(Value::as_str).unwrap_or("");
        let Some(document) = self.document.as_mut() else {
            return false;
        };
        let mut changed = false;
        match mode {
            "replace" => {
                let Some(items) = data.get("segments").and_then(Value::as_array) else {
                    return false;
                };
                let mut segments = Vec::with_capacity(items.len());
                for item in items {
                    match SubtitleSegment::from_value(item) {
                        Ok(segment) => segments.push(segment),
                        Err(_) => return false,
                    }
                }
                document.segments = segments;
                changed = true;
            }
            "patch" => {
                let Some(updates) = data.get("updates").and_then(Value::as_array) else {
                    return false;
                };
                for update in updates {
                    let Some(id) = update.get("id").and_then(Value::as_str) else {
                        continue;
                    };
                    let Some(segment) = document.segments.iter_mut().find(|item| item.id == id)
                    else {
                        continue;
                    };
                    if let Some(original) = update.get("original").and_then(Value::as_str) {
                        segment.original = original.to_string();
                        changed = true;
                    }
                    if let Some(translated) = update.get("translated").and_then(Value::as_str) {
                        segment.translated = translated.to_string();
                        changed = true;
                    }
                }
            }
            _ => {}
        }
        if changed {
            self.reconcile_selection();
            if !self.draft_dirty {
                self.load_draft();
            }
            self.error = None;
            self.notice = Some("字幕内容已更新".to_string());
        }
        changed
    }

    fn accepts_process_event(&mut self, data: &Value) -> bool {
        if !self.processing && !self.process_starting {
            return false;
        }
        let event_id = value_non_empty(data, "task_id");
        match (self.process_task_id.as_deref(), event_id) {
            (Some(current), Some(incoming)) => current == incoming,
            (None, Some(incoming)) if self.process_starting || self.processing => {
                self.process_task_id = Some(incoming.to_string());
                true
            }
            (_, None) => true,
            _ => false,
        }
    }

    fn finish_processing(&mut self, message: String) {
        let retranslated = self.process_kind == Some(ProcessKind::Retranslate);
        self.processing = false;
        self.process_starting = false;
        self.process_kind = None;
        self.pending = None;
        self.editing_cell = None;
        self.percent = 100;
        self.status_message = message;
        self.error = None;
        self.notice = Some(if retranslated {
            "已更新所选字幕的译文".to_string()
        } else {
            "字幕处理完成".to_string()
        });
    }

    fn fail_processing(&mut self, message: String) {
        let retranslated = self.process_kind == Some(ProcessKind::Retranslate);
        self.processing = false;
        self.process_starting = false;
        self.process_kind = None;
        self.pending = None;
        self.editing_cell = None;
        self.status_message = if retranslated {
            "重新翻译失败".to_string()
        } else {
            "字幕处理失败".to_string()
        };
        self.error = Some(message);
        self.notice = None;
    }

    fn finish_cancelled(&mut self) {
        let retranslated = self.process_kind == Some(ProcessKind::Retranslate);
        self.processing = false;
        self.process_starting = false;
        self.process_kind = None;
        self.pending = None;
        self.editing_cell = None;
        self.status_message = if retranslated {
            "重新翻译已取消".to_string()
        } else {
            "字幕处理已取消".to_string()
        };
        self.error = None;
        self.notice = Some(if retranslated {
            "已取消重新翻译".to_string()
        } else {
            "已取消字幕处理".to_string()
        });
    }

    fn draw_toolbar(&mut self, ui: &mut UiKit, actions: &mut Vec<Action>) {
        let idle = self.pending.is_none() && !self.processing;
        let mut pick_open = false;
        let mut save_format: Option<usize> = None;
        let mut preview_video = false;
        let mut open_prompt = false;
        let mut open_settings = false;

        ui.subheading("字幕文件");
        if let Some(path) = self
            .document
            .as_ref()
            .and_then(|document| document.path.as_deref())
        {
            ui.monospace(path);
            let count = self
                .document
                .as_ref()
                .map(|document| document.segments.len())
                .unwrap_or(0);
            ui.secondary(&format!(
                "{count} 条字幕 · {}",
                if self.processing {
                    "正在处理"
                } else if self.pending.is_some() {
                    "请稍候"
                } else if self.draft_dirty {
                    "有未保存修改"
                } else {
                    "已加载"
                }
            ));
        } else {
            ui.secondary("尚未加载字幕文件");
        }

        ui.space(2.0);
        ui.horizontal(|ui| {
            if ui.add(Button::new("导入字幕").icon(Icon::Folder)).clicked() {
                pick_open = true;
            }

            let format_labels = SAVE_FORMATS
                .iter()
                .map(|format| format.to_ascii_uppercase())
                .collect::<Vec<_>>();
            let (save_menu, picked) =
                ui.menu_button(MenuButton::new("另存为").icon(Icon::Download), |ui| {
                    let mut picked = None;
                    for (index, label) in format_labels.iter().enumerate() {
                        if ui
                            .add(MenuItem::new(label).checked(index == self.save_format_index))
                            .clicked()
                        {
                            picked = Some(index);
                        }
                    }
                    picked
                });
            if let Some(Some(index)) = picked {
                ui.close_popup(save_menu.id);
                save_format = Some(index);
            }

            if ui.add(Button::new("预览视频").icon(Icon::Play)).clicked() {
                preview_video = true;
            }

            let (more_menu, picked) =
                ui.menu_button(MenuButton::new("更多").icon(Icon::Ellipsis), |ui| {
                    let prompt = ui.add(MenuItem::new("翻译提示词").icon(Icon::Pencil));
                    let settings = ui.add(MenuItem::new("处理参数").icon(Icon::Sliders));
                    (prompt.clicked(), settings.clicked())
                });
            if let Some((prompt, settings)) = picked {
                if prompt || settings {
                    ui.close_popup(more_menu.id);
                    open_prompt = prompt;
                    open_settings = settings;
                }
            }
        });

        if idle && pick_open {
            self.pending = Some(Pending::PickingOpen);
            self.error = None;
            self.notice = None;
            actions.push(raw_request(
                METHOD_PICK_FILE,
                build_pick_file_params("选择字幕文件", SUBTITLE_FILTERS, "", "", false, false),
            ));
        } else if idle && preview_video {
            if let Some(document) = self.document.as_ref() {
                if let Some(video_path) = document.video_path.as_deref() {
                    self.pending = Some(Pending::OpeningVideo);
                    self.error = None;
                    self.notice = Some("正在打开视频预览...".to_string());
                    actions.push(raw_request(
                        METHOD_VIDEO_OPEN,
                        json!({
                            "video_path": video_path,
                            "subtitle_path": document.path,
                            "autoplay": true
                        }),
                    ));
                } else {
                    self.error = Some("当前字幕没有关联视频，无法预览视频。".to_string());
                    self.notice = None;
                }
            }
        } else if idle && save_format.is_some() && self.has_segments() {
            let index = save_format.unwrap_or(0);
            self.save_format_index = index.min(SAVE_FORMATS.len() - 1);
            let format = SAVE_FORMATS[self.save_format_index];
            let default_path = self
                .document
                .as_ref()
                .and_then(|document| document.path.as_deref())
                .map(|path| with_extension(path, format))
                .unwrap_or_else(|| format!("subtitle.{format}"));
            self.pending = Some(Pending::PickingSave);
            self.error = None;
            self.notice = None;
            actions.push(raw_request(
                METHOD_PICK_FILE,
                build_pick_file_params(
                    "保存字幕文件",
                    &format!("字幕文件 (*.{format});;所有文件 (*.*)"),
                    "",
                    &default_path,
                    false,
                    true,
                ),
            ));
        } else if idle && open_prompt {
            self.pending = Some(Pending::OpeningPrompt);
            self.error = None;
            self.notice = None;
            actions.push(raw_request(METHOD_OPEN_PROMPT, json!({})));
        } else if idle && open_settings {
            self.pending = Some(Pending::OpeningSettings);
            self.error = None;
            self.notice = None;
            actions.push(raw_request(METHOD_OPEN_SETTINGS, json!({})));
        }
    }

    fn draw_process_settings(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
    ) {
        let ready = app_state.is_some_and(|state| state.is_ready() && !state.config.is_empty());
        let editable = self.pending.is_none() && !self.processing;
        let need_optimize = config_bool(app_state, "need_optimize", false);
        let need_split = config_bool(app_state, "need_split", false);
        let need_translate = config_bool(app_state, "need_translate", false);
        let target_language = config_string(app_state, "target_language", "简体中文");
        let document_layout = self
            .document
            .as_ref()
            .and_then(|document| document.layout.as_deref())
            .unwrap_or("原文在上");
        let layout = config_string(app_state, "subtitle_layout", document_layout);

        {
            ui.subheading("字幕处理");
            let mut layout_index = SUBTITLE_LAYOUTS
                .iter()
                .position(|value| *value == layout)
                .unwrap_or(0);
            let mut language_index = TARGET_LANGUAGES
                .iter()
                .position(|value| *value == target_language)
                .unwrap_or(0);
            ui.horizontal(|ui| {
                ui.label("字幕排布");
                if ui.combo(&mut layout_index, SUBTITLE_LAYOUTS, 170.0) && editable && ready {
                    actions.push(config_string_action(
                        "subtitle_layout",
                        SUBTITLE_LAYOUTS[layout_index],
                    ));
                }
                ui.label("译文语言");
                if ui.combo(&mut language_index, TARGET_LANGUAGES, 180.0) && editable && ready {
                    actions.push(config_string_action(
                        "target_language",
                        TARGET_LANGUAGES[language_index],
                    ));
                }
            });
            ui.space(2.0);
            let mut optimize_clicked = false;
            let mut split_clicked = false;
            let mut translate_clicked = false;
            let mut process_clicked = false;
            let can_process = self.has_segments() && editable && !self.draft_dirty;
            ui.horizontal(|ui| {
                let mut optimize = need_optimize;
                if ui.toggle(&mut optimize, "字幕校正").changed {
                    optimize_clicked = true;
                    if editable && ready {
                        actions.push(config_bool_action("need_optimize", optimize));
                    }
                }
                let mut split = need_split;
                if ui.toggle(&mut split, "自动断句").changed {
                    split_clicked = true;
                    if editable && ready {
                        actions.push(config_bool_action("need_split", split));
                    }
                }
                let mut translate = need_translate;
                if ui.toggle(&mut translate, "翻译").changed {
                    translate_clicked = true;
                    if editable && ready {
                        actions.push(config_bool_action("need_translate", translate));
                    }
                }
                process_clicked = ui.enabled_button("处理字幕", can_process, true).clicked();
            });
            if !ready {
                ui.caption("配置读取中；连接完成后可调整处理开关。");
            } else if !editable {
                ui.caption("当前有字幕操作正在进行，完成后再修改处理选项。");
            }
            let _ = (optimize_clicked, split_clicked, translate_clicked);
            if can_process && process_clicked {
                self.start_processing(actions);
            }
        }
    }

    fn start_processing(&mut self, actions: &mut Vec<Action>) {
        self.processing = true;
        self.process_starting = true;
        self.process_kind = Some(ProcessKind::Optimize);
        self.process_task_id = None;
        self.pending = Some(Pending::Processing);
        self.editing_cell = None;
        self.percent = 0;
        self.status_message = "正在启动字幕处理...".to_string();
        self.error = None;
        self.notice = None;
        actions.push(raw_request(METHOD_PROCESS, json!({})));
    }

    fn draw_empty_state(&mut self, ui: &mut UiKit) {
        ui.card(|ui| {
            if self.pending == Some(Pending::Loading) || self.pending == Some(Pending::Refreshing) {
                ui.subheading("正在读取字幕");
                ui.secondary("请稍候，正在从后台载入字幕片段。");
            } else {
                ui.subheading("还没有字幕");
                ui.secondary("点击上方“导入字幕”，或粘贴 .srt / .ass / .vtt / .json 路径后打开。");
                ui.space(3.0);
                ui.separator();
                ui.space(3.0);
                ui.secondary("加载后可选择片段、双击原文或译文修改，也可以合并或删除字幕行。");
            }
        });
    }

    fn draw_segment_table(
        &mut self,
        ui: &mut UiKit,
        need_translate: bool,
        actions: &mut Vec<Action>,
    ) {
        let old_current = self.current_id.clone();
        let can_edit = self.pending.is_none() && !self.processing;
        let segments = self
            .document
            .as_ref()
            .map(|document| document.segments.clone())
            .unwrap_or_default();
        let mut selected_ids = self.selected_ids.clone();
        let mut current_id = self.current_id.clone();
        let mut editing_cell = self.editing_cell;
        let mut context_row = self.context_row.clone();
        let mut row_action: Option<(String, Option<EditColumn>)> = None;
        let mut row_click: Option<(String, bool, bool)> = None;
        let mut play_segment: Option<(u64, u64)> = None;
        let mut table_error: Option<String> = None;
        let mut merge_clicked = false;
        let mut delete_clicked = false;
        let mut retranslate_clicked = false;
        let mut clear_clicked = false;
        let mut save_clicked = false;
        let mut reset_clicked = false;
        let ctrl_held = ui.multi_select_modifier();
        let shift_held = ui.range_select_modifier();
        let draft_start = self.draft_start.clone();
        let draft_end = self.draft_end.clone();
        let mut draft_original = self.draft_original.clone();
        let mut draft_translated = self.draft_translated.clone();
        let mut draft_dirty = self.draft_dirty;

        ui.card(|ui| {
            ui.horizontal(|ui| {
                ui.subheading(&format!("字幕表格 · {} 条", segments.len()));
                let mut summary = format!("已选择 {} 条", selected_ids.len());
                if draft_dirty {
                    summary.push_str(" · 有未保存修改");
                }
                ui.secondary(&summary);
            });
            ui.horizontal(|ui| {
                if ui
                    .add_enabled(can_edit && selected_ids.len() > 1, Button::new("合并所选"))
                    .clicked()
                {
                    merge_clicked = true;
                }
                if ui
                    .add_enabled(
                        can_edit && !selected_ids.is_empty(),
                        Button::new("删除所选"),
                    )
                    .clicked()
                {
                    delete_clicked = true;
                }
                if ui
                    .add_enabled(!selected_ids.is_empty(), Button::new("清除选择"))
                    .clicked()
                {
                    clear_clicked = true;
                }
                if ui
                    .add_enabled(can_edit && draft_dirty, Button::new("保存本段").prominent())
                    .clicked()
                {
                    save_clicked = true;
                }
                if ui
                    .add_enabled(draft_dirty, Button::new("还原修改"))
                    .clicked()
                {
                    reset_clicked = true;
                }
            });
            ui.caption("双击原文或译文编辑；Ctrl / Shift 点击可多选，右键可合并、删除或重新翻译。");
            ui.space(2.0);
            let column_weights = [0.62, 1.18, 1.18, 2.5, 2.5];
            let last_column = if need_translate {
                "译文"
            } else {
                "优化字幕"
            };
            ui.weighted_row(&column_weights, 8.0, |ui, column| match column {
                0 => {
                    let mut all_selected = !segments.is_empty()
                        && segments
                            .iter()
                            .all(|segment| selected_ids.contains(&segment.id));
                    let checkbox = ui.horizontal(|ui| {
                        let response = ui.checkbox(&mut all_selected, "");
                        ui.strong("行");
                        response
                    });
                    if checkbox.changed() {
                        if all_selected {
                            selected_ids =
                                segments.iter().map(|segment| segment.id.clone()).collect();
                        } else {
                            selected_ids.clear();
                        }
                    }
                }
                _ => {
                    ui.strong(["", "开始时间", "结束时间", "原文", last_column][column]);
                }
            });
            ui.space(1.0);
            ui.separator();
            ui.space(1.0);
            ui.scroll("edit_subtitle_table", 430.0, |ui| {
                for (index, segment) in segments.iter().enumerate() {
                    let selected = selected_ids.contains(&segment.id);
                    let current_row = current_id.as_deref() == Some(segment.id.as_str());
                    let original_editor =
                        can_edit && current_row && editing_cell == Some(EditColumn::Original);
                    let translated_editor =
                        can_edit && current_row && editing_cell == Some(EditColumn::Translated);
                    let mut picked = selected;
                    let mut context_anchor: Option<rust_glass::Response> = None;
                    let mut context_trigger: Option<rust_glass::Response> = None;
                    ui.weighted_row(&column_weights, 8.0, |ui, column| match column {
                        0 => {
                            let checkbox = ui.horizontal(|ui| {
                                let response = ui.checkbox(&mut picked, "");
                                ui.caption(&format!("{:02}", index + 1));
                                response
                            });
                            if checkbox.changed() {
                                if picked {
                                    selected_ids.insert(segment.id.clone());
                                } else {
                                    selected_ids.remove(&segment.id);
                                }
                            }
                            if checkbox.secondary_clicked {
                                context_trigger = Some(checkbox);
                            }
                            context_anchor = Some(checkbox);
                        }
                        1 => {
                            let response = ui.clickable_text_cell(
                                &format_timestamp(segment.start_ms),
                                true,
                                selected,
                            );
                            if response.secondary_clicked {
                                context_trigger = Some(response);
                            }
                            if can_edit && response.clicked {
                                row_click = Some((segment.id.clone(), ctrl_held, shift_held));
                            }
                            context_anchor = Some(response);
                        }
                        2 => {
                            let response = ui.clickable_text_cell(
                                &format_timestamp(segment.end_ms),
                                true,
                                selected,
                            );
                            if response.secondary_clicked {
                                context_trigger = Some(response);
                            }
                            if can_edit && response.clicked {
                                row_click = Some((segment.id.clone(), ctrl_held, shift_held));
                            }
                            context_anchor = Some(response);
                        }
                        3 if original_editor => {
                            let response =
                                ui.flat_text_edit_cell(&mut draft_original, "原文字幕", 2);
                            if response.changed() {
                                draft_dirty = true;
                            }
                            if response.secondary_clicked {
                                context_trigger = Some(response);
                            }
                            context_anchor = Some(response);
                        }
                        3 => {
                            let display = if segment.original.trim().is_empty() {
                                "（原文为空）"
                            } else {
                                segment.original.trim()
                            };
                            let response = ui.clickable_text_cell(display, false, selected);
                            if response.secondary_clicked {
                                context_trigger = Some(response);
                            }
                            if can_edit && response.double_clicked {
                                row_action = Some((segment.id.clone(), Some(EditColumn::Original)));
                            } else if can_edit && response.clicked {
                                row_click = Some((segment.id.clone(), ctrl_held, shift_held));
                            }
                            context_anchor = Some(response);
                        }
                        4 if translated_editor => {
                            let response = ui.flat_text_edit_cell(
                                &mut draft_translated,
                                "译文字幕（可留空）",
                                2,
                            );
                            if response.changed() {
                                draft_dirty = true;
                            }
                            if response.secondary_clicked {
                                context_trigger = Some(response);
                            }
                            context_anchor = Some(response);
                        }
                        _ => {
                            let display = if segment.translated.trim().is_empty() {
                                "（暂无译文）"
                            } else {
                                segment.translated.trim()
                            };
                            let response = ui.clickable_text_cell(display, true, selected);
                            if response.secondary_clicked {
                                context_trigger = Some(response);
                            }
                            if can_edit && response.double_clicked {
                                row_action =
                                    Some((segment.id.clone(), Some(EditColumn::Translated)));
                            } else if can_edit && response.clicked {
                                row_click = Some((segment.id.clone(), ctrl_held, shift_held));
                            }
                            context_anchor = Some(response);
                        }
                    });

                    let selected_before_menu = selected_ids.contains(&segment.id);
                    let mut menu_allowed = can_edit;
                    if context_trigger.is_some() {
                        if !selected_before_menu {
                            if draft_dirty && current_id.as_deref() != Some(segment.id.as_str()) {
                                table_error = Some(
                                    "当前片段有未保存修改，请先保存或还原后再切换。".to_string(),
                                );
                                menu_allowed = false;
                            } else {
                                selected_ids.clear();
                                selected_ids.insert(segment.id.clone());
                                current_id = Some(segment.id.clone());
                                editing_cell = None;
                            }
                        }
                        if menu_allowed {
                            context_row = Some(segment.id.clone());
                        }
                    }
                    if menu_allowed && context_row.as_deref() == Some(segment.id.as_str()) {
                        if let Some(mut anchor) = context_anchor {
                            if let Some(trigger) = context_trigger {
                                anchor.secondary_clicked = true;
                                anchor.rect = trigger.rect;
                                anchor.pointer = trigger.pointer;
                            }
                            let selected_count = selected_ids.len();
                            let picked = ui.context_menu(&anchor, 224.0, |ui| {
                                let mut picked = None;
                                if ui
                                    .add_enabled(
                                        selected_count > 1,
                                        MenuItem::new("合并").icon(Icon::Link).shortcut("Ctrl+M"),
                                    )
                                    .clicked()
                                {
                                    picked = Some(RowMenuAction::Merge);
                                }
                                if ui
                                    .add_enabled(
                                        selected_count > 0,
                                        MenuItem::new("删除")
                                            .icon(Icon::Trash)
                                            .shortcut("Delete")
                                            .destructive(),
                                    )
                                    .clicked()
                                {
                                    picked = Some(RowMenuAction::Delete);
                                }
                                if ui
                                    .add_enabled(
                                        need_translate && selected_count > 0,
                                        MenuItem::new("重新翻译")
                                            .icon(Icon::Share)
                                            .shortcut("Ctrl+T"),
                                    )
                                    .clicked()
                                {
                                    picked = Some(RowMenuAction::Retranslate);
                                }
                                picked
                            });
                            if let Some(action) = picked {
                                context_row = None;
                                match action {
                                    RowMenuAction::Merge => merge_clicked = true,
                                    RowMenuAction::Delete => delete_clicked = true,
                                    RowMenuAction::Retranslate => retranslate_clicked = true,
                                }
                            }
                        }
                    }
                    ui.space(1.0);
                    ui.separator();
                    ui.space(1.0);
                }
            });
        });

        self.draft_start = draft_start;
        self.draft_end = draft_end;
        self.draft_original = draft_original;
        self.draft_translated = draft_translated;
        self.draft_dirty = draft_dirty;

        if let Some((id, ctrl, shift)) = row_click {
            let (new_selection, new_current) = selection_after_click(
                &selected_ids,
                &segments,
                current_id.as_deref(),
                &id,
                ctrl,
                shift,
            );
            let switching_row = new_current != current_id;
            if switching_row && self.draft_dirty {
                table_error = Some("当前片段有未保存修改，请先保存或还原后再切换。".to_string());
            } else {
                selected_ids = new_selection;
                current_id = new_current;
                editing_cell = None;
                if self.video_window_id.is_some() {
                    play_segment = segments
                        .iter()
                        .find(|segment| segment.id == id)
                        .map(|segment| segment_play_range(segment.start_ms, segment.end_ms));
                }
            }
        }
        if clear_clicked {
            selected_ids.clear();
        }
        if let Some((id, requested_edit)) = row_action {
            let switching_row = current_id.as_deref() != Some(id.as_str());
            if self.draft_dirty && switching_row {
                table_error = Some("当前片段有未保存修改，请先保存或还原后再切换。".to_string());
            } else {
                editing_cell = requested_edit;
                current_id = Some(id.clone());
                selected_ids.clear();
                selected_ids.insert(id);
            }
        }
        self.selected_ids = selected_ids;
        self.current_id = current_id;
        self.editing_cell = editing_cell;
        self.context_row = context_row;
        if self.current_id.is_none() {
            self.select_first();
        } else if self.current_id != old_current && !self.draft_dirty {
            self.load_draft();
        }
        if let Some(message) = table_error {
            self.error = Some(message);
            self.notice = None;
        }
        if can_edit && self.editing_cell.is_none() {
            let merge_key = ui.take_command_shortcut(Key::Char('m'));
            let delete_key = ui.take_plain_shortcut(Key::Delete);
            let retranslate_key = ui.take_command_shortcut(Key::Char('t'));
            if merge_key {
                merge_clicked = true;
            }
            if delete_key {
                delete_clicked = true;
            }
            if retranslate_key {
                if need_translate {
                    retranslate_clicked = true;
                } else {
                    self.error =
                        Some("请先在字幕处理设置中启用“翻译”后再重新翻译所选字幕。".to_string());
                    self.notice = None;
                }
            }
        }

        if can_edit && save_clicked {
            if let Some(action) = self.begin_update() {
                self.editing_cell = None;
                actions.push(action);
            }
        } else if reset_clicked {
            self.editing_cell = None;
            self.load_draft();
            self.error = None;
            self.notice = Some("已还原当前片段的修改".to_string());
        } else if can_edit && retranslate_clicked {
            if let Some(action) = self.begin_retranslate() {
                self.editing_cell = None;
                actions.push(action);
            }
        } else if can_edit && merge_clicked {
            if let Some(action) = self.begin_merge() {
                self.editing_cell = None;
                actions.push(action);
            }
        } else if can_edit && delete_clicked {
            if let Some(action) = self.begin_delete() {
                self.editing_cell = None;
                actions.push(action);
            }
        }
        if let (Some((start_ms, end_ms)), Some(window_id)) =
            (play_segment, self.video_window_id.as_deref())
        {
            actions.push(raw_request(
                METHOD_VIDEO_PLAY,
                json!({
                    "window_id": window_id,
                    "start_ms": start_ms,
                    "end_ms": end_ms
                }),
            ));
        }
    }

    fn draw_footer(&mut self, ui: &mut UiKit, actions: &mut Vec<Action>) {
        if !self.processing && self.pending != Some(Pending::Processing) {
            return;
        }
        let mut cancel_clicked = false;
        ui.card(|ui| {
            ui.horizontal(|ui| {
                ui.subheading("处理状态");
                ui.secondary(&self.status_message);
            });
            let retranslating = self.process_kind == Some(ProcessKind::Retranslate);
            ui.add(ProgressBar::new(self.percent as f32 / 100.0).height(8.0));
            if !retranslating {
                let cancel = ui.button("取消处理");
                cancel_clicked = cancel.clicked();
            }
        });

        if self.processing
            && self.process_kind != Some(ProcessKind::Retranslate)
            && self.pending.is_none()
            && cancel_clicked
        {
            self.pending = Some(Pending::Cancelling);
            self.notice = Some("正在请求取消字幕处理...".to_string());
            self.error = None;
            actions.push(raw_request(METHOD_CANCEL, json!({})));
        }
    }

    fn begin_update(&mut self) -> Option<Action> {
        let Some(current) = self.current_segment().cloned() else {
            self.error = Some("请先选择要修改的字幕片段".to_string());
            return None;
        };
        let start_ms = match parse_timestamp(&self.draft_start) {
            Ok(value) => value,
            Err(message) => {
                self.error = Some(format!("开始时间无效：{message}"));
                self.notice = None;
                return None;
            }
        };
        let end_ms = match parse_timestamp(&self.draft_end) {
            Ok(value) => value,
            Err(message) => {
                self.error = Some(format!("结束时间无效：{message}"));
                self.notice = None;
                return None;
            }
        };
        if end_ms < start_ms {
            self.error = Some("结束时间不能早于开始时间".to_string());
            self.notice = None;
            return None;
        }
        self.pending = Some(Pending::Updating);
        self.error = None;
        self.notice = Some("正在保存字幕修改...".to_string());
        Some(raw_request(
            METHOD_UPDATE,
            json!({
                "segments": [{
                    "id": current.id,
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "original": self.draft_original,
                    "translated": self.draft_translated
                }]
            }),
        ))
    }

    fn begin_merge(&mut self) -> Option<Action> {
        if self.draft_dirty {
            self.error = Some("当前片段有未保存修改，请先保存或还原后再合并。".to_string());
            self.notice = None;
            return None;
        }
        let ids = self.valid_selected_ids();
        if ids.len() < 2 {
            self.error = Some("请至少勾选两条字幕后再合并".to_string());
            self.notice = None;
            return None;
        }
        self.pending = Some(Pending::Merging);
        self.error = None;
        self.notice = Some("正在合并字幕...".to_string());
        Some(raw_request(METHOD_MERGE, json!({ "ids": ids })))
    }

    fn begin_delete(&mut self) -> Option<Action> {
        if self.draft_dirty {
            self.error = Some("当前片段有未保存修改，请先保存或还原后再删除。".to_string());
            self.notice = None;
            return None;
        }
        let ids = self.valid_selected_ids();
        if ids.is_empty() {
            self.error = Some("请先勾选要删除的字幕".to_string());
            self.notice = None;
            return None;
        }
        self.pending = Some(Pending::Deleting);
        self.error = None;
        self.notice = Some(if ids.len() == 1 {
            "正在删除字幕...".to_string()
        } else {
            format!("正在删除 {} 条字幕...", ids.len())
        });
        Some(raw_request(METHOD_DELETE, json!({ "ids": ids })))
    }

    fn begin_retranslate(&mut self) -> Option<Action> {
        if self.processing || self.pending.is_some() {
            return None;
        }
        if self.draft_dirty {
            self.error = Some("当前片段有未保存修改，请先保存或还原后再重新翻译。".to_string());
            self.notice = None;
            return None;
        }
        let ids = self.valid_selected_ids();
        if ids.is_empty() {
            self.error = Some("请先选择要重新翻译的字幕".to_string());
            self.notice = None;
            return None;
        }
        self.processing = true;
        self.process_starting = true;
        self.process_kind = Some(ProcessKind::Retranslate);
        self.process_task_id = None;
        self.pending = Some(Pending::Retranslating);
        self.editing_cell = None;
        self.percent = 0;
        self.status_message = "正在重新翻译所选字幕...".to_string();
        self.error = None;
        self.notice = None;
        Some(raw_request(METHOD_RETRANSLATE, json!({ "ids": ids })))
    }

    fn valid_selected_ids(&self) -> Vec<String> {
        let Some(document) = self.document.as_ref() else {
            return Vec::new();
        };
        document
            .segments
            .iter()
            .filter(|segment| self.selected_ids.contains(&segment.id))
            .map(|segment| segment.id.clone())
            .collect()
    }

    fn reconcile_selection(&mut self) {
        let existing = self
            .document
            .as_ref()
            .map(|document| {
                document
                    .segments
                    .iter()
                    .map(|segment| segment.id.clone())
                    .collect::<Vec<_>>()
            })
            .unwrap_or_default();
        self.selected_ids
            .retain(|id| existing.iter().any(|item| item == id));
        if let Some(current) = self.current_id.as_ref() {
            if !existing.contains(current) {
                self.current_id = existing.first().cloned();
            }
        } else {
            self.current_id = existing.first().cloned();
        }
        if self.selected_ids.is_empty() {
            if let Some(current) = self.current_id.clone() {
                self.selected_ids.insert(current);
            }
        }
        if self.current_id.is_none() {
            self.draft_dirty = false;
            self.clear_draft();
        }
    }

    fn select_first(&mut self) {
        self.current_id = self
            .document
            .as_ref()
            .and_then(|document| document.segments.first().map(|segment| segment.id.clone()));
        self.selected_ids.clear();
        if let Some(id) = self.current_id.clone() {
            self.selected_ids.insert(id);
        }
        self.load_draft();
    }

    fn load_draft(&mut self) {
        if let Some(segment) = self.current_segment().cloned() {
            self.draft_start = format_timestamp(segment.start_ms);
            self.draft_end = format_timestamp(segment.end_ms);
            self.draft_original = segment.original.clone();
            self.draft_translated = segment.translated.clone();
        } else {
            self.clear_draft();
        }
        self.draft_dirty = false;
    }

    fn clear_draft(&mut self) {
        self.draft_start.clear();
        self.draft_end.clear();
        self.draft_original.clear();
        self.draft_translated.clear();
    }

    fn current_segment(&self) -> Option<&SubtitleSegment> {
        let current = self.current_id.as_deref()?;
        self.document
            .as_ref()?
            .segments
            .iter()
            .find(|segment| segment.id == current)
    }

    fn has_segments(&self) -> bool {
        self.document
            .as_ref()
            .is_some_and(|document| !document.segments.is_empty())
    }
}

fn parse_document(value: &Value) -> Result<SubtitleDocument, String> {
    let obj = value
        .as_object()
        .ok_or_else(|| "字幕响应不是对象".to_string())?;
    let segments = parse_segment_values(obj.get("segments"))?;
    let path = non_empty(obj, "path").map(str::to_string);
    let expected_count = obj.get("count").and_then(Value::as_u64);
    if let Some(count) = expected_count {
        if count as usize != segments.len() {
            return Err(format!(
                "后台返回的字幕数量不一致：count={count}，segments={}",
                segments.len()
            ));
        }
    }
    Ok(SubtitleDocument {
        path,
        video_path: non_empty(obj, "video_path").map(str::to_string),
        layout: non_empty(obj, "layout").map(str::to_string),
        processing: obj
            .get("processing")
            .and_then(Value::as_bool)
            .unwrap_or(false),
        segments,
    })
}

fn parse_segments_result(value: &Value) -> Result<Vec<SubtitleSegment>, String> {
    let obj = value
        .as_object()
        .ok_or_else(|| "字幕响应不是对象".to_string())?;
    let segments = parse_segment_values(obj.get("segments"))?;
    if let Some(count) = obj.get("count").and_then(Value::as_u64) {
        if count as usize != segments.len() {
            return Err(format!(
                "后台返回的字幕数量不一致：count={count}，segments={}",
                segments.len()
            ));
        }
    }
    Ok(segments)
}

fn parse_segment_values(value: Option<&Value>) -> Result<Vec<SubtitleSegment>, String> {
    let Some(value) = value else {
        return Ok(Vec::new());
    };
    let items = value
        .as_array()
        .ok_or_else(|| "segments 必须是数组".to_string())?;
    let mut segments = Vec::with_capacity(items.len());
    let mut ids = BTreeSet::new();
    for item in items {
        let segment = SubtitleSegment::from_value(item)?;
        if !ids.insert(segment.id.clone()) {
            return Err(format!("字幕片段 id 重复：{}", segment.id));
        }
        segments.push(segment);
    }
    Ok(segments)
}

pub fn format_timestamp(ms: u64) -> String {
    let hours = ms / 3_600_000;
    let minutes = (ms % 3_600_000) / 60_000;
    let seconds = (ms % 60_000) / 1_000;
    let millis = ms % 1_000;
    format!("{hours:02}:{minutes:02}:{seconds:02}.{millis:03}")
}

pub fn parse_timestamp(input: &str) -> Result<u64, String> {
    let text = input.trim().replace(',', ".");
    let pieces = text.split(':').collect::<Vec<_>>();
    let (hours, minutes, seconds) = match pieces.as_slice() {
        [minutes, seconds] => (0_u64, *minutes, *seconds),
        [hours, minutes, seconds] => (
            hours
                .parse::<u64>()
                .map_err(|_| "小时必须是非负整数".to_string())?,
            *minutes,
            *seconds,
        ),
        _ => return Err("请使用 mm:ss.mmm 或 hh:mm:ss.mmm 格式".to_string()),
    };
    let minutes = minutes
        .parse::<u64>()
        .map_err(|_| "分钟必须是非负整数".to_string())?;
    if minutes >= 60 {
        return Err("分钟必须在 00 到 59 之间".to_string());
    }
    let (whole_seconds, fraction) = match seconds.split_once('.') {
        Some((whole, fraction)) => (whole, Some(fraction)),
        None => (seconds, None),
    };
    let seconds = whole_seconds
        .parse::<u64>()
        .map_err(|_| "秒必须是非负整数".to_string())?;
    if seconds >= 60 {
        return Err("秒必须在 00 到 59 之间".to_string());
    }
    let millis = match fraction {
        None => 0,
        Some(fraction) => {
            if fraction.is_empty()
                || fraction.len() > 3
                || !fraction.chars().all(|c| c.is_ascii_digit())
            {
                return Err("毫秒最多 3 位数字".to_string());
            }
            let mut value = fraction
                .parse::<u64>()
                .map_err(|_| "毫秒格式错误".to_string())?;
            for _ in fraction.len()..3 {
                value *= 10;
            }
            value
        }
    };
    Ok(hours * 3_600_000 + minutes * 60_000 + seconds * 1_000 + millis)
}

fn normalize_path(path: &str) -> String {
    path.trim().trim_matches('"').trim().to_string()
}

fn selection_after_click(
    selected: &BTreeSet<String>,
    segments: &[SubtitleSegment],
    current: Option<&str>,
    clicked: &str,
    ctrl: bool,
    shift: bool,
) -> (BTreeSet<String>, Option<String>) {
    if shift {
        let anchor = current.and_then(|id| {
            segments
                .iter()
                .position(|segment| segment.id.as_str() == id)
        });
        let target = segments
            .iter()
            .position(|segment| segment.id.as_str() == clicked);
        if let (Some(anchor), Some(target)) = (anchor, target) {
            let (start, end) = if anchor <= target {
                (anchor, target)
            } else {
                (target, anchor)
            };
            let range = segments[start..=end]
                .iter()
                .map(|segment| segment.id.clone())
                .collect::<BTreeSet<_>>();
            return (
                range,
                current
                    .map(str::to_string)
                    .or_else(|| Some(clicked.to_string())),
            );
        }
    }
    if ctrl {
        let mut next = selected.clone();
        let was_selected = next.contains(clicked);
        if was_selected {
            next.remove(clicked);
        } else {
            next.insert(clicked.to_string());
        }
        let next_current = if !was_selected {
            Some(clicked.to_string())
        } else if current == Some(clicked) {
            next.iter()
                .next()
                .cloned()
                .or_else(|| Some(clicked.to_string()))
        } else {
            current.map(str::to_string)
        };
        return (next, next_current);
    }
    let mut next = BTreeSet::new();
    next.insert(clicked.to_string());
    (next, Some(clicked.to_string()))
}

fn segment_play_range(start_ms: u64, end_ms: u64) -> (u64, u64) {
    let shortened_end = end_ms.saturating_sub(50);
    let end_ms = if shortened_end > start_ms {
        shortened_end
    } else {
        end_ms
    };
    (start_ms, end_ms)
}

fn with_extension(path: &str, format: &str) -> String {
    PathBuf::from(normalize_path(path))
        .with_extension(format)
        .to_string_lossy()
        .to_string()
}

fn raw_request(method: &str, params: Value) -> Action {
    Action::RawRequest {
        method: method.to_string(),
        params,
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

fn non_empty<'a>(obj: &'a Map<String, Value>, key: &str) -> Option<&'a str> {
    obj.get(key)
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|value| !value.is_empty())
}

fn value_non_empty<'a>(value: &'a Value, key: &str) -> Option<&'a str> {
    value
        .get(key)
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|item| !item.is_empty())
}

fn optional_string(obj: &Map<String, Value>, key: &str) -> Option<String> {
    obj.get(key).and_then(Value::as_str).map(str::to_string)
}

fn required_u64(obj: &Map<String, Value>, key: &str) -> Result<u64, String> {
    obj.get(key)
        .and_then(Value::as_u64)
        .ok_or_else(|| format!("字幕片段缺少非负整数字段 {key}"))
}

fn config_string(app_state: Option<&AppState>, key: &str, default: &str) -> String {
    app_state
        .and_then(|state| state.config.get(key))
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|value| !value.is_empty())
        .unwrap_or(default)
        .to_string()
}

fn config_bool(app_state: Option<&AppState>, key: &str, default: bool) -> bool {
    app_state
        .and_then(|state| state.config.get(key))
        .and_then(Value::as_bool)
        .unwrap_or(default)
}

fn config_bool_action(key: &str, value: bool) -> Action {
    let mut values = Map::new();
    values.insert(key.to_string(), Value::Bool(value));
    Action::ConfigSet { values }
}

fn config_string_action(key: &str, value: &str) -> Action {
    let mut values = Map::new();
    values.insert(key.to_string(), Value::String(value.to_string()));
    Action::ConfigSet { values }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::{BridgeError, Event, RequestId};

    fn success(result: Value) -> Response {
        Response::success(RequestId::new("test"), result)
    }

    fn failure(code: &str, message: &str) -> Response {
        Response::failure(
            Some(RequestId::new("test")),
            BridgeError::new(code, message),
        )
    }

    fn segment(id: &str, start: u64, end: u64, original: &str) -> Value {
        json!({
            "id": id,
            "start_ms": start,
            "end_ms": end,
            "original": original,
            "translated": ""
        })
    }

    fn loaded_page() -> EditPage {
        let mut page = EditPage::default();
        page.pending = Some(Pending::Loading);
        page.handle_response(
            METHOD_LOAD,
            &success(json!({
                "path": "C:\\media\\demo.srt",
                "video_path": "C:\\media\\demo.mp4",
                "layout": "原文在上",
                "segments": [
                    segment("1", 1000, 2500, "第一句"),
                    segment("2", 3000, 5000, "第二句")
                ],
                "count": 2
            })),
        );
        page
    }

    #[test]
    fn timestamp_round_trips_and_rejects_bad_values() {
        assert_eq!(format_timestamp(3_723_456), "01:02:03.456");
        assert_eq!(parse_timestamp("01:02:03.456").unwrap(), 3_723_456);
        assert_eq!(parse_timestamp("02:03,5").unwrap(), 123_500);
        assert!(parse_timestamp("01:60:00").is_err());
        assert!(parse_timestamp("12.1234").is_err());
    }

    #[test]
    fn load_parses_document_and_selects_first_segment() {
        let page = loaded_page();
        assert_eq!(page.document.as_ref().unwrap().segments.len(), 2);
        assert_eq!(page.current_id.as_deref(), Some("1"));
        assert_eq!(page.draft_original, "第一句");
        assert!(page.selected_ids.contains("1"));
    }

    #[test]
    fn initial_empty_get_does_not_claim_a_subtitle_file_was_loaded() {
        let mut page = EditPage::default();
        page.pending = Some(Pending::Refreshing);
        page.handle_response(
            METHOD_GET,
            &success(json!({
                "path": null,
                "processing": false,
                "segments": [],
                "count": 0
            })),
        );
        assert!(page.document.is_some());
        assert_eq!(page.notice, None);
        assert_eq!(page.error, None);
    }

    #[test]
    fn more_dialog_responses_clear_pending_and_surface_errors() {
        let mut page = loaded_page();
        page.pending = Some(Pending::OpeningPrompt);
        page.handle_response(
            METHOD_OPEN_PROMPT,
            &success(json!({"confirmed": true, "prompt": "保留术语"})),
        );
        assert_eq!(page.pending, None);
        assert!(page.notice.as_deref().unwrap().contains("翻译提示词"));

        page.pending = Some(Pending::OpeningSettings);
        page.handle_response(METHOD_OPEN_SETTINGS, &failure("INTERNAL", "无法打开"));
        assert_eq!(page.pending, None);
        assert!(page.error.as_deref().unwrap().contains("无法打开"));
        assert_eq!(page.notice, None);
    }

    #[test]
    fn response_with_mismatched_count_is_rejected() {
        let mut page = EditPage::default();
        page.pending = Some(Pending::Refreshing);
        page.handle_response(
            METHOD_GET,
            &success(json!({
                "path": null,
                "processing": false,
                "segments": [segment("1", 0, 1000, "x")],
                "count": 2
            })),
        );
        assert!(page.document.is_none());
        assert!(page.error.unwrap().contains("数量不一致"));
    }

    #[test]
    fn update_validates_time_and_sends_full_segment() {
        let mut page = loaded_page();
        page.draft_start = "00:00:02.000".to_string();
        page.draft_end = "00:00:01.000".to_string();
        assert!(page.begin_update().is_none());
        assert!(page.error.as_deref().unwrap().contains("不能早于"));

        page.draft_end = "00:00:03.500".to_string();
        page.draft_original = "改过的原文".to_string();
        let action = page.begin_update().unwrap();
        match action {
            Action::RawRequest { method, params } => {
                assert_eq!(method, METHOD_UPDATE);
                assert_eq!(params["segments"][0]["id"], "1");
                assert_eq!(params["segments"][0]["start_ms"], 2000);
                assert_eq!(params["segments"][0]["original"], "改过的原文");
            }
            other => panic!("unexpected action: {other:?}"),
        }
    }

    #[test]
    fn update_response_replaces_segments_and_clears_dirty() {
        let mut page = loaded_page();
        page.editing_cell = Some(EditColumn::Original);
        page.draft_original = "新文本".to_string();
        page.draft_dirty = true;
        page.pending = Some(Pending::Updating);
        page.handle_response(
            METHOD_UPDATE,
            &success(json!({
                "segments": [
                    segment("1", 1000, 2500, "新文本"),
                    segment("2", 3000, 5000, "第二句")
                ],
                "count": 2
            })),
        );
        assert_eq!(page.draft_original, "新文本");
        assert!(!page.draft_dirty);
        assert_eq!(page.editing_cell, None);
        assert!(page.notice.unwrap().contains("已更新"));
    }

    #[test]
    fn merge_requires_two_selected_rows_and_sends_sorted_ids() {
        let mut page = loaded_page();
        page.selected_ids.clear();
        page.selected_ids.insert("2".to_string());
        assert!(page.begin_merge().is_none());
        page.selected_ids.insert("1".to_string());
        let action = page.begin_merge().unwrap();
        match action {
            Action::RawRequest { method, params } => {
                assert_eq!(method, METHOD_MERGE);
                assert_eq!(params["ids"], json!(["1", "2"]));
            }
            other => panic!("unexpected action: {other:?}"),
        }
    }

    #[test]
    fn row_selection_supports_plain_ctrl_and_shift_clicks() {
        let segments = vec![
            SubtitleSegment {
                id: "1".to_string(),
                start_ms: 0,
                end_ms: 1000,
                original: "一".to_string(),
                translated: String::new(),
            },
            SubtitleSegment {
                id: "2".to_string(),
                start_ms: 1000,
                end_ms: 2000,
                original: "二".to_string(),
                translated: String::new(),
            },
            SubtitleSegment {
                id: "3".to_string(),
                start_ms: 2000,
                end_ms: 3000,
                original: "三".to_string(),
                translated: String::new(),
            },
        ];
        let mut selected = BTreeSet::from(["1".to_string()]);

        let (range, current) =
            selection_after_click(&selected, &segments, Some("1"), "3", false, true);
        assert_eq!(range, BTreeSet::from(["1".into(), "2".into(), "3".into()]));
        assert_eq!(current.as_deref(), Some("1"));

        let (added, current) =
            selection_after_click(&selected, &segments, Some("1"), "3", true, false);
        assert_eq!(added, BTreeSet::from(["1".into(), "3".into()]));
        assert_eq!(current.as_deref(), Some("3"));

        selected.insert("2".to_string());
        let (removed, current) =
            selection_after_click(&selected, &segments, Some("2"), "2", true, false);
        assert_eq!(removed, BTreeSet::from(["1".into()]));
        assert_eq!(current.as_deref(), Some("1"));

        let (plain, current) =
            selection_after_click(&selected, &segments, Some("1"), "3", false, false);
        assert_eq!(plain, BTreeSet::from(["3".into()]));
        assert_eq!(current.as_deref(), Some("3"));
    }

    #[test]
    fn merge_and_delete_refuse_to_discard_a_dirty_inline_draft() {
        let mut page = loaded_page();
        page.selected_ids.insert("2".to_string());
        page.draft_dirty = true;
        assert!(page.begin_merge().is_none());
        assert!(page.error.as_deref().unwrap().contains("未保存"));
        assert!(page.begin_delete().is_none());
        assert!(page.error.as_deref().unwrap().contains("未保存"));
        assert!(page.begin_retranslate().is_none());
        assert!(page.error.as_deref().unwrap().contains("未保存"));
        assert_eq!(page.pending, None);
    }

    #[test]
    fn retranslate_tracks_task_and_finishes_as_translation() {
        let mut page = loaded_page();
        page.selected_ids.remove("1");
        page.selected_ids.insert("2".to_string());
        let action = page.begin_retranslate().unwrap();
        match action {
            Action::RawRequest { method, params } => {
                assert_eq!(method, METHOD_RETRANSLATE);
                assert_eq!(params["ids"], json!(["2"]));
            }
            other => panic!("unexpected action: {other:?}"),
        }
        assert_eq!(page.pending, Some(Pending::Retranslating));
        assert_eq!(page.process_kind, Some(ProcessKind::Retranslate));
        page.handle_response(
            METHOD_RETRANSLATE,
            &success(json!({"task_id": "retranslate-1"})),
        );
        assert_eq!(page.process_task_id.as_deref(), Some("retranslate-1"));
        assert!(page.handle_event(&Event::new(
            "task.finished",
            json!({
                "task_id": "retranslate-1",
                "stage": "subtitle",
                "summary": "重新翻译完成"
            })
        )));
        assert!(!page.processing);
        assert_eq!(page.status_message, "重新翻译完成");
        assert_eq!(page.notice.as_deref(), Some("已更新所选字幕的译文"));
    }

    #[test]
    fn video_preview_response_tracks_the_window_for_row_playback() {
        let mut page = loaded_page();
        page.pending = Some(Pending::OpeningVideo);
        page.handle_response(METHOD_VIDEO_OPEN, &success(json!({"window_id": "video-7"})));
        assert_eq!(page.pending, None);
        assert_eq!(page.video_window_id.as_deref(), Some("video-7"));
        assert!(page.notice.as_deref().unwrap().contains("点击字幕行"));

        page.pending = Some(Pending::OpeningVideo);
        page.handle_response(METHOD_VIDEO_OPEN, &failure("NOT_FOUND", "未安装 VLC"));
        assert_eq!(page.pending, None);
        assert!(page.error.as_deref().unwrap().contains("VLC"));
    }

    #[test]
    fn row_playback_trims_the_end_without_crossing_the_start() {
        assert_eq!(segment_play_range(1_000, 1_740), (1_000, 1_690));
        assert_eq!(segment_play_range(1_000, 1_020), (1_000, 1_020));
        assert_eq!(segment_play_range(1_000, 1_050), (1_000, 1_050));
    }

    #[test]
    fn merge_response_selects_the_rebuilt_first_row() {
        let mut page = loaded_page();
        page.selected_ids = BTreeSet::from(["1".into(), "2".into()]);
        page.pending = Some(Pending::Merging);
        page.handle_response(
            METHOD_MERGE,
            &success(json!({
                "segments": [segment("1", 1000, 5000, "第一句 第二句")],
                "count": 1
            })),
        );
        assert_eq!(page.current_id.as_deref(), Some("1"));
        assert_eq!(page.selected_ids, BTreeSet::from(["1".into()]));
        assert_eq!(page.draft_original, "第一句 第二句");
    }

    #[test]
    fn delete_response_reconciles_selection() {
        let mut page = loaded_page();
        page.selected_ids.clear();
        page.selected_ids.insert("1".to_string());
        page.pending = Some(Pending::Deleting);
        page.handle_response(
            METHOD_DELETE,
            &success(json!({
                "segments": [segment("1", 3000, 5000, "第二句")],
                "count": 1
            })),
        );
        assert_eq!(page.document.as_ref().unwrap().segments.len(), 1);
        assert_eq!(page.current_id.as_deref(), Some("1"));
        assert_eq!(page.draft_original, "第二句");
        assert!(page.notice.unwrap().contains("已删除"));
    }

    #[test]
    fn subtitle_updated_patch_and_replace_are_applied() {
        let mut page = loaded_page();
        assert!(page.handle_event(&Event::new(
            "subtitle.updated",
            json!({
                "mode": "patch",
                "updates": [{"id": "1", "translated": "译文"}]
            })
        )));
        assert_eq!(
            page.document.as_ref().unwrap().segments[0].translated,
            "译文"
        );

        assert!(page.handle_event(&Event::new(
            "subtitle.updated",
            json!({
                "mode": "replace",
                "segments": [segment("9", 0, 900, "替换")]
            })
        )));
        assert_eq!(page.current_id.as_deref(), Some("9"));
        assert_eq!(page.draft_original, "替换");
    }

    #[test]
    fn processing_events_filter_other_tasks_and_handle_completion() {
        let mut page = loaded_page();
        page.processing = true;
        page.process_task_id = Some("task-edit".to_string());
        page.pending = Some(Pending::Processing);
        assert!(!page.handle_event(&Event::new(
            "task.progress",
            json!({"task_id": "other", "stage": "subtitle", "percent": 20, "message": "x"})
        )));
        assert!(page.handle_event(&Event::new(
            "task.progress",
            json!({"task_id": "task-edit", "stage": "subtitle", "percent": 40, "message": "校正中"})
        )));
        assert_eq!(page.percent, 40);
        assert!(page.handle_event(&Event::new(
            "task.finished",
            json!({"task_id": "task-edit", "stage": "subtitle", "summary": "完成"})
        )));
        assert!(!page.processing);
        assert_eq!(page.percent, 100);
    }

    #[test]
    fn observe_state_tracks_auto_subtitle_processing() {
        let mut page = EditPage::default();
        page.observe_state(&State {
            busy: true,
            stage: "subtitle_processing".to_string(),
            task_id: Some("auto-task".to_string()),
            subtitle_processing: true,
            ..State::default()
        });
        assert!(page.processing);
        assert_eq!(page.process_task_id.as_deref(), Some("auto-task"));
        assert!(page.handle_event(&Event::new(
            "task.progress",
            json!({
                "task_id": "auto-task",
                "stage": "subtitle",
                "percent": 25,
                "message": "自动处理"
            })
        )));
        assert_eq!(page.percent, 25);
    }

    #[test]
    fn backend_errors_are_readable_and_preserve_draft() {
        let mut page = loaded_page();
        page.draft_original = "未落盘".to_string();
        page.draft_dirty = true;
        page.pending = Some(Pending::Updating);
        page.handle_response(METHOD_UPDATE, &failure("BUSY", "字幕处理中，无法编辑"));
        assert_eq!(page.draft_original, "未落盘");
        assert!(page.draft_dirty);
        assert!(page.error.unwrap().contains("BUSY"));
    }

    #[test]
    fn picker_cancel_and_save_follow_up_work() {
        let mut page = loaded_page();
        page.pending = Some(Pending::PickingSave);
        page.save_format_index = 1;
        let action = page
            .handle_response(
                METHOD_PICK_FILE,
                &success(json!({"paths": ["C:\\out\\demo"], "cancelled": false})),
            )
            .unwrap();
        match action {
            Action::RawRequest { method, params } => {
                assert_eq!(method, METHOD_SAVE);
                assert_eq!(params["format"], "ass");
                assert!(params["path"].as_str().unwrap().ends_with(".ass"));
            }
            other => panic!("unexpected action: {other:?}"),
        }

        let mut page = loaded_page();
        page.pending = Some(Pending::PickingOpen);
        assert!(page
            .handle_response(
                METHOD_PICK_FILE,
                &success(json!({"paths": [], "cancelled": true}))
            )
            .is_none());
        assert!(page.error.is_none());
        assert!(page.notice.unwrap().contains("取消"));
    }

    #[test]
    fn cancel_false_keeps_processing_state() {
        let mut page = loaded_page();
        page.processing = true;
        page.pending = Some(Pending::Cancelling);
        page.handle_response(METHOD_CANCEL, &success(json!({"cancelled": false})));
        assert!(page.processing);
        assert!(page.notice.unwrap().contains("不支持立即停止"));
    }
}

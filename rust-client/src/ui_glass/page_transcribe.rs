use crate::app::{Action, AppState};
use crate::bridge::{Event, Response, State};
use crate::ui_glass::kit::UiKit;
use crate::ui_glass::page_workflow::{format_duration, output_kind_label, PreparedInfo};
use rust_glass::widgets::progress::ProgressBar;
use serde_json::Value;

pub const METHOD_START: &str = "workflow.start";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WorkbenchAdvance {
    Edit,
    Export,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Status {
    Idle,
    Starting,
    Downloading,
    Transcribing,
    Subtitle,
    Exporting,
    Completed,
    Failed,
    Cancelled,
}

impl Status {
    fn is_active(self) -> bool {
        matches!(
            self,
            Self::Starting
                | Self::Downloading
                | Self::Transcribing
                | Self::Subtitle
                | Self::Exporting
        )
    }
}

pub struct TranscribePage {
    source: Option<String>,
    task_id: Option<String>,
    start_pending: bool,
    mode: String,
    status: Status,
    percent: u8,
    message: String,
    error: Option<String>,
    summary: Option<String>,
    outputs: Vec<String>,
    last_observed_stage: String,
}

impl Default for TranscribePage {
    fn default() -> Self {
        Self {
            source: None,
            task_id: None,
            start_pending: false,
            mode: "review".to_string(),
            status: Status::Idle,
            percent: 0,
            message: String::new(),
            error: None,
            summary: None,
            outputs: Vec::new(),
            last_observed_stage: String::new(),
        }
    }
}

impl TranscribePage {
    pub fn begin_start(&mut self, source: impl Into<String>) -> Option<Action> {
        let source = source.into();
        let source = source.trim().trim_matches('"').trim();
        self.start_pending = false;
        if source.is_empty() {
            self.status = Status::Failed;
            self.error = Some("缺少要转录的素材路径".to_string());
            return None;
        }
        self.source = Some(source.to_string());
        self.task_id = None;
        self.start_pending = true;
        self.mode = "review".to_string();
        self.status = Status::Starting;
        self.percent = 0;
        self.message = "正在启动转录任务...".to_string();
        self.error = None;
        self.summary = None;
        self.outputs.clear();
        self.last_observed_stage.clear();
        Some(Action::RawRequest {
            method: METHOD_START.to_string(),
            params: serde_json::json!({ "source": source }),
        })
    }

    pub fn handle_response(&mut self, method: &str, response: &Response) -> Option<Action> {
        if method != METHOD_START || !self.start_pending {
            return None;
        }
        self.start_pending = false;
        if let Some(message) = response_error(response) {
            self.status = Status::Failed;
            self.error = Some(message);
            self.message = "任务启动失败".to_string();
            return None;
        }
        let Some(result) = response.result.as_ref().and_then(Value::as_object) else {
            self.status = Status::Failed;
            self.error = Some("后台没有返回任务编号".to_string());
            self.message = "任务启动失败".to_string();
            return None;
        };
        let task_id = result
            .get("task_id")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|id| !id.is_empty())
            .map(str::to_string);
        if task_id.is_none() {
            self.status = Status::Failed;
            self.error = Some("后台返回的任务编号为空".to_string());
            self.message = "任务启动失败".to_string();
            return None;
        }
        self.task_id = task_id;
        self.mode = result
            .get("mode")
            .and_then(Value::as_str)
            .filter(|mode| *mode == "auto" || *mode == "review")
            .unwrap_or("review")
            .to_string();
        // The Qt handler may emit state/task events before the response reaches Rust.
        // Keep any progress or terminal state already received, but still adopt
        // the authoritative task id and workflow mode from the response.
        if self.status == Status::Starting {
            match result.get("stage").and_then(Value::as_str) {
                Some("downloading") => {
                    self.status = Status::Downloading;
                    self.message = "正在下载视频...".to_string();
                }
                _ => {
                    self.status = Status::Transcribing;
                    self.message = "正在准备识别...".to_string();
                }
            }
            self.error = None;
        }
        None
    }

    pub fn handle_event(&mut self, event: &Event) -> Option<WorkbenchAdvance> {
        if !matches!(
            event.event.as_str(),
            "task.progress" | "task.finished" | "task.error" | "task.cancelled"
        ) || !self.accepts_task(&event.data)
        {
            return None;
        }

        match event.event.as_str() {
            "task.progress" => self.apply_progress(&event.data),
            "task.finished" => self.apply_finished(&event.data),
            "task.error" => {
                let message = event
                    .data
                    .get("message")
                    .and_then(Value::as_str)
                    .map(str::trim)
                    .filter(|text| !text.is_empty())
                    .unwrap_or("转录失败，后台没有提供详细原因")
                    .to_string();
                self.status = Status::Failed;
                self.message = "任务失败".to_string();
                self.error = Some(message);
                None
            }
            "task.cancelled" => {
                self.status = Status::Cancelled;
                self.message = "任务已取消".to_string();
                None
            }
            _ => None,
        }
    }

    pub fn observe_state(&mut self, state: &State) -> Option<WorkbenchAdvance> {
        if !self.status.is_active() || state.stage == self.last_observed_stage {
            return None;
        }
        match self.task_id.as_deref() {
            Some(current) => {
                if let Some(state_id) = state.task_id.as_deref() {
                    if state_id != current {
                        return None;
                    }
                } else if !matches!(state.stage.as_str(), "done" | "error" | "cancelled") {
                    return None;
                }
            }
            None => {
                if !state.busy || state.task_id.is_none() {
                    return None;
                }
                self.task_id = state.task_id.clone();
            }
        }
        self.last_observed_stage = state.stage.clone();
        match state.stage.as_str() {
            "downloading" => self.status = Status::Downloading,
            "transcribing" => {
                self.status = Status::Transcribing;
                if self.message.is_empty() || self.message == "正在准备识别..." {
                    self.message = "正在识别语音".to_string();
                }
            }
            "transcribed" => {
                self.status = Status::Completed;
                self.percent = 100;
                if self.mode == "review" {
                    return Some(WorkbenchAdvance::Edit);
                }
            }
            "subtitle_processing" => {
                self.status = Status::Subtitle;
                if self.mode == "auto" {
                    return Some(WorkbenchAdvance::Edit);
                }
            }
            "exporting" => {
                self.status = Status::Exporting;
                if self.mode == "auto" {
                    return Some(WorkbenchAdvance::Export);
                }
            }
            "done" => {
                self.status = Status::Completed;
                self.percent = 100;
            }
            "error" => {
                self.status = Status::Failed;
                self.error
                    .get_or_insert_with(|| "工作流执行失败".to_string());
            }
            "cancelled" => self.status = Status::Cancelled,
            _ => {}
        }
        None
    }

    pub fn mark_dispatch_failed(&mut self, message: impl Into<String>) {
        if self.start_pending {
            self.start_pending = false;
            self.status = Status::Failed;
            self.message = "任务启动失败".to_string();
            self.error = Some(message.into());
        }
    }

    pub fn draw(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        prepared: Option<&PreparedInfo>,
        actions: &mut Vec<Action>,
    ) {
        ui.heading("转录");
        ui.space(4.0);

        draw_settings(ui, app_state);
        ui.space(4.0);
        draw_media(ui, prepared, self.source.as_deref());
        ui.space(4.0);
        self.draw_status(ui, actions);
    }

    fn accepts_task(&mut self, data: &Value) -> bool {
        if !self.status.is_active() {
            return false;
        }
        let stage = data.get("stage").and_then(Value::as_str).unwrap_or("");
        if !matches!(stage, "download" | "transcribe" | "subtitle" | "synthesis") {
            return false;
        }
        let event_id = data
            .get("task_id")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|id| !id.is_empty());
        if let Some(current) = self.task_id.as_deref() {
            return event_id.is_none_or(|id| id == current);
        }
        if self.status == Status::Starting {
            if let Some(id) = event_id {
                self.task_id = Some(id.to_string());
            }
            return true;
        }
        false
    }

    fn apply_progress(&mut self, data: &Value) -> Option<WorkbenchAdvance> {
        let stage = data.get("stage").and_then(Value::as_str).unwrap_or("");
        let percent = data
            .get("percent")
            .and_then(Value::as_f64)
            .unwrap_or(0.0)
            .clamp(0.0, 100.0)
            .round() as u8;
        let message = data.get("message").and_then(Value::as_str).unwrap_or("");
        if !message.trim().is_empty() {
            self.message = message.trim().to_string();
        }
        match stage {
            "download" => {
                self.status = Status::Downloading;
                if self.message.is_empty() {
                    self.message = "正在下载视频".to_string();
                }
            }
            "transcribe" => {
                self.status = Status::Transcribing;
                if self.message.is_empty() {
                    self.message = "正在识别语音".to_string();
                }
            }
            "subtitle" => {
                self.status = Status::Subtitle;
                self.percent = percent;
                self.last_observed_stage = "subtitle_processing".to_string();
                return (self.mode == "auto").then_some(WorkbenchAdvance::Edit);
            }
            "synthesis" => {
                self.status = Status::Exporting;
                self.percent = percent;
                self.last_observed_stage = "exporting".to_string();
                return (self.mode == "auto").then_some(WorkbenchAdvance::Export);
            }
            _ => return None,
        }
        self.percent = percent;
        None
    }

    fn apply_finished(&mut self, data: &Value) -> Option<WorkbenchAdvance> {
        let stage = data.get("stage").and_then(Value::as_str).unwrap_or("");
        self.percent = 100;
        self.outputs = output_paths(data);
        if let Some(summary) = data
            .get("summary")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|text| !text.is_empty())
        {
            self.summary = Some(summary.to_string());
        }
        match stage {
            "transcribe" => {
                self.message = self
                    .summary
                    .clone()
                    .unwrap_or_else(|| "转录完成".to_string());
                if self.mode == "auto" {
                    self.status = Status::Subtitle;
                    None
                } else {
                    self.status = Status::Completed;
                    Some(WorkbenchAdvance::Edit)
                }
            }
            "subtitle" => {
                self.status = Status::Subtitle;
                self.message = self
                    .summary
                    .clone()
                    .unwrap_or_else(|| "字幕处理完成".to_string());
                (self.mode == "auto").then_some(WorkbenchAdvance::Edit)
            }
            "synthesis" => {
                self.status = Status::Completed;
                self.message = self
                    .summary
                    .clone()
                    .unwrap_or_else(|| "导出完成".to_string());
                (self.mode == "auto").then_some(WorkbenchAdvance::Export)
            }
            "download" => {
                self.status = Status::Transcribing;
                self.percent = 0;
                self.message = "视频下载完成，准备识别".to_string();
                None
            }
            _ => None,
        }
    }

    fn draw_status(&mut self, ui: &mut UiKit, actions: &mut Vec<Action>) {
        ui.card(|ui| {
            ui.subheading("处理状态");
            match self.status {
                Status::Idle => {
                    ui.secondary(
                        "尚未开始转录。请先在“导入”页准备素材，再点击“开始转录”或“开始处理”。",
                    );
                }
                Status::Starting => {
                    ui.label("正在启动转录任务...");
                    ui.add(ProgressBar::new(0.04).height(8.0));
                }
                Status::Downloading
                | Status::Transcribing
                | Status::Subtitle
                | Status::Exporting => {
                    let title = match self.status {
                        Status::Downloading => "正在下载视频",
                        Status::Transcribing => "正在识别语音",
                        Status::Subtitle => "正在处理字幕",
                        Status::Exporting => "正在导出视频",
                        _ => "",
                    };
                    ui.label(&format!("{title} · {}%", self.percent));
                    ui.add(ProgressBar::new(self.percent as f32 / 100.0).height(8.0));
                    if !self.message.is_empty() {
                        ui.secondary(&self.message);
                    }
                }
                Status::Completed => {
                    ui.label(self.summary.as_deref().unwrap_or("处理完成"));
                    ui.secondary("当前阶段已经完成，可以继续下一步。");
                    draw_outputs(ui, &self.outputs);
                }
                Status::Failed => {
                    ui.label("转录没有完成");
                    ui.secondary(
                        self.error
                            .as_deref()
                            .unwrap_or("任务执行失败，请检查模型与素材后重试。"),
                    );
                    if let Some(source) = self.source.clone() {
                        if ui.prominent_button("重试转录").clicked() {
                            if let Some(action) = self.begin_start(source) {
                                actions.push(action);
                            }
                        }
                    }
                }
                Status::Cancelled => {
                    ui.label("任务已取消");
                    ui.secondary("可以返回导入页重新开始。");
                }
            }
        });
    }
}

fn draw_settings(ui: &mut UiKit, app_state: Option<&AppState>) {
    let mode = config_string(app_state, "workflow_mode", "review");
    let model = config_string(app_state, "transcribe_model", "未选择");
    let output_format = config_string(app_state, "transcribe_output_format", "SRT");
    ui.card(|ui| {
        ui.subheading("识别设置");
        ui.horizontal(|ui| {
            ui.label("处理方式");
            ui.secondary(if mode == "auto" {
                "自动完成"
            } else {
                "逐步确认"
            });
            ui.label("识别引擎");
            ui.secondary(&model);
        });
        ui.horizontal(|ui| {
            ui.label("字幕格式");
            ui.secondary(&output_format);
            ui.caption("可在“导入”页或偏好设置中调整。");
        });
    });
}

fn draw_media(ui: &mut UiKit, prepared: Option<&PreparedInfo>, source: Option<&str>) {
    ui.card(|ui| {
        ui.subheading("媒体概览");
        let Some(info) = prepared else {
            if let Some(source) = source {
                ui.label(display_name(source));
                ui.monospace(source);
                ui.secondary("素材尚未准备完成，暂时无法显示时长与画质。");
            } else {
                ui.secondary("尚未选择素材。");
            }
            return;
        };
        ui.label(display_name(&info.source));
        ui.monospace(&info.source);
        match &info.media {
            Some(media) => {
                let duration = media
                    .duration_ms
                    .map(format_duration)
                    .unwrap_or_else(|| "未知".to_string());
                let resolution = match (media.width, media.height) {
                    (Some(width), Some(height)) if width > 0 && height > 0 => {
                        format!("{width} × {height}")
                    }
                    _ => "未知或纯音频".to_string(),
                };
                ui.horizontal(|ui| {
                    ui.label(&format!("时长 {duration}"));
                    ui.secondary(&format!("画质 {resolution}"));
                    ui.secondary(&format!("音轨 {} 条", media.audio_tracks.len()));
                });
                for track in &media.audio_tracks {
                    let mut details = vec![format!("#{}", track.index)];
                    if let Some(title) = &track.title {
                        details.push(title.clone());
                    }
                    if let Some(language) = &track.language {
                        details.push(language.clone());
                    }
                    ui.secondary(&format!("音轨 {}", details.join(" · ")));
                }
            }
            None => ui.secondary("未读取到媒体信息。"),
        }
    });
}

fn draw_outputs(ui: &mut UiKit, outputs: &[String]) {
    if outputs.is_empty() {
        return;
    }
    ui.space(2.0);
    ui.separator();
    ui.space(2.0);
    for path in outputs {
        ui.horizontal(|ui| {
            ui.label(&format!("{} ", output_kind_label(output_kind(path))));
            ui.monospace(path);
        });
    }
}

fn output_paths(data: &Value) -> Vec<String> {
    data.get("outputs")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(|item| item.get("path").and_then(Value::as_str))
                .map(str::trim)
                .filter(|path| !path.is_empty())
                .map(str::to_string)
                .collect()
        })
        .unwrap_or_default()
}

fn output_kind(path: &str) -> &str {
    let lower = path.to_ascii_lowercase();
    if lower.ends_with(".mp4") || lower.ends_with(".mkv") || lower.ends_with(".mov") {
        "video"
    } else if lower.ends_with(".ass") || lower.ends_with(".srt") || lower.ends_with(".vtt") {
        "subtitle"
    } else {
        "transcript"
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

fn config_string(app_state: Option<&AppState>, key: &str, default: &str) -> String {
    app_state
        .and_then(|state| state.config.get(key))
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .unwrap_or(default)
        .to_string()
}

fn display_name(source: &str) -> &str {
    source
        .trim_end_matches(['/', '\\'])
        .rsplit(['/', '\\'])
        .next()
        .filter(|name| !name.is_empty())
        .unwrap_or(source)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::{BridgeError, RequestId};
    use serde_json::json;

    fn started(mode: &str) -> TranscribePage {
        let mut page = TranscribePage::default();
        page.begin_start(" C:\\media\\demo.mp4 ");
        page.handle_response(
            METHOD_START,
            &Response::success(
                RequestId::new("1"),
                json!({"task_id": "task-1", "stage": "transcribing", "mode": mode}),
            ),
        );
        page
    }

    #[test]
    fn builds_trimmed_start_request_and_rejects_empty_source() {
        let mut page = TranscribePage::default();
        let action = page.begin_start("  C:\\media\\demo.mp4  ").unwrap();
        assert_eq!(action.method(), METHOD_START);
        assert_eq!(action.params(), json!({"source": "C:\\media\\demo.mp4"}));
        assert!(page.begin_start("  ").is_none());
        assert_eq!(page.status, Status::Failed);
    }

    #[test]
    fn start_response_sets_task_and_failure_is_readable() {
        let page = started("auto");
        assert_eq!(page.task_id.as_deref(), Some("task-1"));
        assert_eq!(page.mode, "auto");
        assert_eq!(page.status, Status::Transcribing);

        let mut failed = TranscribePage::default();
        failed.begin_start("demo.mp4");
        failed.handle_response(
            METHOD_START,
            &Response::failure(
                Some(RequestId::new("2")),
                BridgeError::new("FILE_NOT_FOUND", "文件不存在"),
            ),
        );
        assert_eq!(failed.status, Status::Failed);
        assert!(failed.error.unwrap().contains("FILE_NOT_FOUND"));
    }

    #[test]
    fn progress_updates_only_the_current_task() {
        let mut page = started("review");
        page.handle_event(&Event::new(
            "task.progress",
            json!({"task_id": "other", "stage": "transcribe", "percent": 99, "message": "错误任务"}),
        ));
        assert_eq!(page.percent, 0);
        page.handle_event(&Event::new(
            "task.progress",
            json!({"task_id": "task-1", "stage": "transcribe", "percent": 42, "message": "正在识别"}),
        ));
        assert_eq!(page.percent, 42);
        assert_eq!(page.message, "正在识别");
    }

    #[test]
    fn response_still_arrives_after_an_early_progress_event() {
        let mut page = TranscribePage::default();
        page.begin_start("demo.mp4");
        page.handle_event(&Event::new(
            "task.progress",
            json!({
                "task_id": "task-1",
                "stage": "transcribe",
                "percent": 7,
                "message": "初始化模型"
            }),
        ));
        assert_eq!(page.task_id.as_deref(), Some("task-1"));
        assert_eq!(page.status, Status::Transcribing);

        page.handle_response(
            METHOD_START,
            &Response::success(
                RequestId::new("1"),
                json!({"task_id": "task-1", "stage": "transcribing", "mode": "auto"}),
            ),
        );
        assert_eq!(page.mode, "auto");
        assert_eq!(page.percent, 7);
        assert_eq!(page.message, "初始化模型");
        assert!(!page.start_pending);
    }

    #[test]
    fn response_does_not_erase_an_error_that_arrived_first() {
        let mut page = TranscribePage::default();
        page.begin_start("demo.mp4");
        page.handle_event(&Event::new(
            "task.error",
            json!({"task_id": "task-1", "stage": "transcribe", "message": "模型不可用"}),
        ));
        page.handle_response(
            METHOD_START,
            &Response::success(
                RequestId::new("1"),
                json!({"task_id": "task-1", "stage": "transcribing", "mode": "auto"}),
            ),
        );
        assert_eq!(page.status, Status::Failed);
        assert_eq!(page.error.as_deref(), Some("模型不可用"));
        assert_eq!(page.mode, "auto");
    }

    #[test]
    fn unrelated_batch_progress_is_ignored_while_starting() {
        let mut page = TranscribePage::default();
        page.begin_start("demo.mp4");
        page.handle_event(&Event::new(
            "task.progress",
            json!({
                "task_id": "batch-1",
                "stage": "batch",
                "percent": 50,
                "message": "批量任务"
            }),
        ));
        assert_eq!(page.task_id, None);
        assert_eq!(page.status, Status::Starting);
        assert_eq!(page.percent, 0);
    }

    #[test]
    fn review_finishes_into_edit_stage() {
        let mut page = started("review");
        let advance = page.handle_event(&Event::new(
            "task.finished",
            json!({
                "task_id": "task-1",
                "stage": "transcribe",
                "outputs": [{"kind": "subtitle", "path": "demo.srt"}],
                "summary": "转录完成"
            }),
        ));
        assert_eq!(advance, Some(WorkbenchAdvance::Edit));
        assert_eq!(page.status, Status::Completed);
        assert_eq!(page.outputs, vec!["demo.srt"]);
    }

    #[test]
    fn auto_follows_real_subtitle_and_synthesis_events() {
        let mut page = started("auto");
        assert_eq!(
            page.handle_event(&Event::new(
                "task.progress",
                json!({"task_id": "task-1", "stage": "subtitle", "percent": 10, "message": "校正"}),
            )),
            Some(WorkbenchAdvance::Edit)
        );
        assert_eq!(
            page.handle_event(&Event::new(
                "task.progress",
                json!({"task_id": "task-1", "stage": "synthesis", "percent": 20, "message": "合成"}),
            )),
            Some(WorkbenchAdvance::Export)
        );
    }

    #[test]
    fn auto_waits_for_real_subtitle_stage_and_ignores_stale_state() {
        let mut page = TranscribePage::default();
        page.begin_start("demo.mp4");
        let stale = State {
            stage: "done".to_string(),
            ..State::default()
        };
        assert_eq!(page.observe_state(&stale), None);
        assert_eq!(page.status, Status::Starting);

        let mut page = started("auto");
        assert_eq!(
            page.handle_event(&Event::new(
                "task.finished",
                json!({"task_id": "task-1", "stage": "transcribe", "outputs": []}),
            )),
            None
        );
        assert_eq!(page.status, Status::Subtitle);
        let state = State {
            busy: true,
            stage: "subtitle_processing".to_string(),
            task_id: Some("task-1".to_string()),
            ..State::default()
        };
        assert_eq!(page.observe_state(&state), Some(WorkbenchAdvance::Edit));
    }

    #[test]
    fn task_error_and_clamped_progress_are_handled() {
        let mut page = started("review");
        page.handle_event(&Event::new(
            "task.progress",
            json!({"task_id": "task-1", "stage": "transcribe", "percent": 160, "message": ""}),
        ));
        assert_eq!(page.percent, 100);
        page.handle_event(&Event::new(
            "task.error",
            json!({"task_id": "task-1", "stage": "transcribe", "message": "模型不可用"}),
        ));
        assert_eq!(page.status, Status::Failed);
        assert_eq!(page.error.as_deref(), Some("模型不可用"));
    }
}

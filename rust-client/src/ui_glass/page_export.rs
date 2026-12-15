use crate::app::{Action, AppState};
use crate::bridge::{Event, Response, State};
use crate::ui_glass::kit::UiKit;
use crate::ui_glass::store::build_pick_file_params;
use rust_glass::prelude::TextEdit;
use rust_glass::widgets::progress::ProgressBar;
use serde_json::{json, Map, Value};
use std::path::Path;

pub const METHOD_START_SYNTHESIS: &str = "workflow.start_synthesis";
pub const METHOD_PICK_FILE: &str = "dialog.pick_file";
pub const METHOD_VIDEO_OPEN: &str = "video.open";

const VIDEO_FILTERS: &str =
    "视频文件 (*.mp4 *.mkv *.mov *.avi *.flv *.wmv *.webm *.m4v);;所有文件 (*.*)";
const SUBTITLE_FILTERS: &str = "字幕文件 (*.srt *.ass *.vtt *.json);;所有文件 (*.*)";
const OUTPUT_MODES: ChoiceSpec = ChoiceSpec {
    values: &["true", "false"],
    labels: &["字幕视频", "仅字幕文件"],
};
const QUALITY_OPTIONS: ChoiceSpec = ChoiceSpec {
    values: &["极高质量", "高质量", "中等质量", "低质量"],
    labels: &["极高质量", "高质量", "中等质量", "低质量"],
};
const SUBTITLE_MODE_LABELS: &[&str] = &["可关闭字幕", "压制字幕 · ASS", "压制字幕 · 圆角背景"];

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct ExportPageOutput {
    pub open_style: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Pending {
    PickingVideo,
    PickingSubtitle,
    Starting,
    Playing,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Status {
    Idle,
    Starting,
    Running,
    Completed,
    SubtitleReady,
    Failed,
    Cancelled,
}

pub struct ExportPage {
    video_input: String,
    subtitle_input: String,
    pending: Option<Pending>,
    status: Status,
    task_id: Option<String>,
    percent: u8,
    error: Option<String>,
    notice: Option<String>,
    result_path: Option<String>,
    last_need_video: bool,
    auto_video: Option<String>,
    auto_subtitle: Option<String>,
    manual_video: bool,
    manual_subtitle: bool,
    state_output_seen: Option<String>,
}

impl Default for ExportPage {
    fn default() -> Self {
        Self {
            video_input: String::new(),
            subtitle_input: String::new(),
            pending: None,
            status: Status::Idle,
            task_id: None,
            percent: 0,
            error: None,
            notice: None,
            result_path: None,
            last_need_video: true,
            auto_video: None,
            auto_subtitle: None,
            manual_video: false,
            manual_subtitle: false,
            state_output_seen: None,
        }
    }
}

impl ExportPage {
    pub fn is_busy(&self) -> bool {
        matches!(self.status, Status::Starting | Status::Running)
            || matches!(self.pending, Some(Pending::Starting))
    }

    pub fn observe_state(&mut self, state: &State) {
        self.sync_auto_paths(state);

        if state.busy && state.stage == "exporting" {
            if self.status == Status::Idle {
                self.status = Status::Running;
                self.percent = self.percent.max(1);
            }
            if self.task_id.is_none() {
                self.task_id = state.task_id.clone();
            }
        }

        if !state.busy && state.stage == "done" && !state.output_paths.is_empty() {
            let key = state.output_paths.join("\n");
            if self.state_output_seen.as_deref() != Some(key.as_str()) {
                self.state_output_seen = Some(key);
                if self.result_path.is_none() {
                    if let Some(path) = state.output_paths.first().cloned() {
                        self.result_path = Some(path);
                    }
                }
            }
            if matches!(self.status, Status::Starting | Status::Running) {
                self.pending = None;
                self.task_id = None;
                self.percent = 100;
                self.error = None;
                let is_video = self.result_path.as_deref().is_some_and(is_video_path);
                self.last_need_video = is_video;
                self.status = if is_video {
                    Status::Completed
                } else {
                    Status::SubtitleReady
                };
            }
        } else if !state.busy && state.stage == "cancelled" && self.is_busy() {
            self.pending = None;
            self.task_id = None;
            self.status = Status::Cancelled;
            self.percent = 0;
            self.result_path = None;
            self.error = None;
            self.notice = Some("已取消导出，现有文件未修改".to_string());
        }
    }

    pub fn mark_dispatch_failed(&mut self, message: impl Into<String>) {
        let had_pending = self.pending.is_some();
        if !had_pending && self.status != Status::Starting {
            return;
        }
        if matches!(self.pending, Some(Pending::Starting)) || self.status == Status::Starting {
            self.status = Status::Failed;
            self.task_id = None;
        }
        self.pending = None;
        self.error = Some(message.into());
        self.notice = None;
    }

    pub fn handle_response(&mut self, method: &str, response: &Response) -> Option<Action> {
        match (method, self.pending) {
            (METHOD_PICK_FILE, Some(Pending::PickingVideo | Pending::PickingSubtitle)) => {
                self.handle_pick_response(response)
            }
            (METHOD_START_SYNTHESIS, Some(Pending::Starting)) => {
                self.handle_start_response(response);
                None
            }
            (METHOD_VIDEO_OPEN, Some(Pending::Playing)) => {
                self.pending = None;
                if let Some(message) = response_error(response) {
                    self.error = Some(message);
                    self.notice = None;
                } else {
                    self.error = None;
                    self.notice = Some("已打开结果视频窗口".to_string());
                }
                None
            }
            _ => None,
        }
    }

    pub fn handle_event(&mut self, event: &Event) -> bool {
        let stage = event.data.get("stage").and_then(Value::as_str);
        match event.event.as_str() {
            "task.progress" if stage == Some("synthesis") => {
                if !self.accepts_task(&event.data) {
                    return false;
                }
                self.status = Status::Running;
                self.percent = event
                    .data
                    .get("percent")
                    .and_then(Value::as_f64)
                    .unwrap_or(self.percent as f64)
                    .clamp(0.0, 100.0)
                    .round() as u8;
                self.error = None;
                true
            }
            "task.finished" if stage == Some("synthesis") => {
                if !self.accepts_task(&event.data) {
                    return false;
                }
                self.pending = None;
                self.status = if self.last_need_video {
                    Status::Completed
                } else {
                    Status::SubtitleReady
                };
                self.percent = 100;
                self.task_id = None;
                self.error = None;
                if let Some(path) = output_paths(&event.data).into_iter().next() {
                    self.result_path = Some(path);
                }
                self.notice = None;
                true
            }
            "task.error" if stage == Some("synthesis") => {
                if !self.accepts_task(&event.data) {
                    return false;
                }
                self.pending = None;
                self.status = Status::Failed;
                self.task_id = None;
                self.error = Some(
                    value_non_empty(&event.data, "message")
                        .unwrap_or("导出失败，后台没有提供详细原因")
                        .to_string(),
                );
                self.notice = None;
                true
            }
            "task.cancelled" if stage == Some("synthesis") => {
                if !self.accepts_task(&event.data) {
                    return false;
                }
                self.pending = None;
                self.status = Status::Cancelled;
                self.task_id = None;
                self.percent = 0;
                self.result_path = None;
                self.error = None;
                self.notice = Some("已取消导出，现有文件未修改".to_string());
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
    ) -> ExportPageOutput {
        let config_ready =
            app_state.is_some_and(|state| state.is_ready() && !state.config.is_empty());
        let need_video = config_bool(app_state, "need_video", true);
        let soft_subtitle = config_bool(app_state, "soft_subtitle", false);
        let render_mode = config_string(app_state, "subtitle_render_mode", "圆角背景");
        let video_quality = config_string(app_state, "video_quality", "中等质量");
        self.last_need_video = need_video;

        if let Some(app_state) = app_state.filter(|state| state.is_ready()) {
            self.observe_state(&app_state.state);
        }

        let backend_busy = app_state.is_some_and(|state| state.state.busy);
        let locked =
            self.is_busy() || backend_busy || matches!(self.pending, Some(Pending::Starting));
        let hard_subtitle = need_video && !soft_subtitle;
        let mut output = ExportPageOutput::default();

        ui.heading("导出");
        ui.space(4.0);

        let mut start_clicked = false;
        let mut play_clicked = false;
        ui.card(|ui| {
            ui.subheading("合成素材");
            ui.caption("视频");
            ui.horizontal(|ui| {
                if need_video && !locked {
                    let changed = ui
                        .add(
                            TextEdit::new(&mut self.video_input)
                                .hint("选择视频文件")
                                .width(450.0),
                        )
                        .changed;
                    if changed {
                        self.auto_video = None;
                        self.manual_video = true;
                        self.invalidate_result();
                    }
                    if ui
                        .button(if self.pending == Some(Pending::PickingVideo) {
                            "正在选择..."
                        } else {
                            "选择文件"
                        })
                        .clicked()
                    {
                        actions.push(self.pick_action(false));
                    }
                } else {
                    ui.secondary(if need_video {
                        if self.video_input.trim().is_empty() {
                            "等待选择视频文件"
                        } else {
                            self.video_input.as_str()
                        }
                    } else {
                        "仅字幕文件，不需要视频"
                    });
                }
            });

            ui.space(2.0);
            ui.caption("字幕");
            ui.horizontal(|ui| {
                if !locked {
                    let changed = ui
                        .add(
                            TextEdit::new(&mut self.subtitle_input)
                                .hint("选择字幕文件")
                                .width(450.0),
                        )
                        .changed;
                    if changed {
                        self.auto_subtitle = None;
                        self.manual_subtitle = true;
                        self.invalidate_result();
                    }
                    if ui
                        .button(if self.pending == Some(Pending::PickingSubtitle) {
                            "正在选择..."
                        } else {
                            "选择文件"
                        })
                        .clicked()
                    {
                        actions.push(self.pick_action(true));
                    }
                } else {
                    ui.secondary(if self.subtitle_input.trim().is_empty() {
                        "等待选择字幕文件"
                    } else {
                        self.subtitle_input.as_str()
                    });
                }
            });

            ui.space(2.0);
            ui.separator();
            ui.space(2.0);
            ui.horizontal(|ui| {
                let play = ui.button(if self.pending == Some(Pending::Playing) {
                    "正在打开..."
                } else {
                    "播放结果"
                });
                play_clicked = play.clicked();
                if ui
                    .prominent_button(if locked {
                        "正在导出"
                    } else if need_video {
                        "导出视频"
                    } else {
                        "查看字幕"
                    })
                    .clicked()
                {
                    start_clicked = true;
                }
            });
            if matches!(self.status, Status::Starting | Status::Running) {
                let ratio = if self.percent == 0 {
                    0.04
                } else {
                    self.percent as f32 / 100.0
                };
                ui.add(ProgressBar::new(ratio).height(8.0));
            }
        });

        ui.space(4.0);
        ui.card(|ui| {
            ui.subheading("导出选项");
            if !config_ready {
                ui.caption("配置读取中；连接完成后这里会显示当前设置。");
            }
            ui.horizontal(|ui| {
                ui.label("输出内容");
                if config_ready && !locked {
                    let current = if need_video { "true" } else { "false" };
                    draw_bool_combo(
                        ui,
                        "need_video",
                        OUTPUT_MODES,
                        current == "true",
                        165.0,
                        actions,
                    );
                } else {
                    ui.secondary(if need_video {
                        "字幕视频"
                    } else {
                        "仅字幕文件"
                    });
                }
                ui.space(12.0);
                ui.label("字幕方式");
                if config_ready && need_video && !locked {
                    let mut selected = subtitle_mode_index(soft_subtitle, &render_mode);
                    if ui.combo(&mut selected, SUBTITLE_MODE_LABELS, 205.0) {
                        actions.push(subtitle_mode_action(selected));
                    }
                } else {
                    ui.secondary(if !need_video {
                        "仅字幕文件不生成视频"
                    } else if soft_subtitle {
                        "可关闭字幕"
                    } else if render_mode == "ASS 样式" {
                        "压制字幕 · ASS"
                    } else {
                        "压制字幕 · 圆角背景"
                    });
                }
            });
            ui.horizontal(|ui| {
                ui.label("视频质量");
                if config_ready && hard_subtitle && !locked {
                    let (labels, values, mut selected) =
                        build_choices(Some(&video_quality), "中等质量", QUALITY_OPTIONS);
                    let refs = labels.iter().map(String::as_str).collect::<Vec<_>>();
                    if ui.combo(&mut selected, &refs, 165.0) {
                        actions.push(config_string_action("video_quality", &values[selected]));
                    }
                } else {
                    ui.secondary(if !need_video || soft_subtitle {
                        "仅压制字幕时调整"
                    } else {
                        video_quality.as_str()
                    });
                }
                ui.space(12.0);
                ui.label("字幕外观");
                if hard_subtitle && !locked {
                    if ui.button("编辑样式").clicked() {
                        output.open_style = true;
                    }
                } else {
                    ui.secondary(if !need_video || soft_subtitle {
                        "使用可关闭字幕时无需编辑样式"
                    } else {
                        "可在字幕样式页调整"
                    });
                }
            });
        });

        ui.space(4.0);
        let output_preview =
            self.output_preview(app_state, need_video, soft_subtitle, &render_mode);
        ui.card(|ui| {
            ui.subheading("输出路径");
            ui.path_display(&output_preview, "选择素材后显示输出路径");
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

        if play_clicked && self.pending != Some(Pending::Playing) {
            let can_play = self.status == Status::Completed
                && self
                    .result_path
                    .as_deref()
                    .is_some_and(|path| is_video_path(path) && Path::new(path).is_file())
                && !locked;
            if can_play {
                if let Some(path) = self.result_path.clone() {
                    self.pending = Some(Pending::Playing);
                    self.error = None;
                    actions.push(Action::RawRequest {
                        method: METHOD_VIDEO_OPEN.to_string(),
                        params: json!({ "video_path": path, "autoplay": true }),
                    });
                }
            } else {
                self.error = Some(if self.result_path.is_none() {
                    "还没有可播放的导出结果，请先完成导出。".to_string()
                } else {
                    "当前结果不是可播放的视频文件。".to_string()
                });
                self.notice = None;
            }
        }

        if start_clicked && !locked {
            if let Some(action) = self.begin_start(need_video, soft_subtitle) {
                actions.push(action);
            }
        }

        output
    }

    fn handle_pick_response(&mut self, response: &Response) -> Option<Action> {
        let pending = self.pending?;
        let picking_video = pending == Pending::PickingVideo;
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let result = response.result.as_ref().and_then(Value::as_object);
        let cancelled = result
            .and_then(|obj| obj.get("cancelled"))
            .and_then(Value::as_bool)
            .unwrap_or(false);
        if cancelled {
            self.error = None;
            self.notice = Some(if picking_video {
                "已取消选择视频文件".to_string()
            } else {
                "已取消选择字幕文件".to_string()
            });
            return None;
        }
        let Some(path) = result
            .and_then(|obj| obj.get("paths"))
            .and_then(Value::as_array)
            .and_then(|paths| {
                paths
                    .iter()
                    .filter_map(Value::as_str)
                    .find(|p| !p.trim().is_empty())
            })
        else {
            self.error = Some("文件对话框没有返回可用路径".to_string());
            self.notice = None;
            return None;
        };
        if picking_video {
            if self.video_input != path {
                self.video_input = path.to_string();
                self.auto_video = None;
                self.manual_video = true;
                self.invalidate_result();
            }
        } else if self.subtitle_input != path {
            self.subtitle_input = path.to_string();
            self.auto_subtitle = None;
            self.manual_subtitle = true;
            self.invalidate_result();
        }
        self.error = None;
        self.notice = None;
        None
    }

    fn handle_start_response(&mut self, response: &Response) {
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.status = Status::Failed;
            self.task_id = None;
            self.error = Some(message);
            self.notice = None;
            return;
        }
        let Some(result) = response.result.as_ref().and_then(Value::as_object) else {
            self.status = Status::Failed;
            self.task_id = None;
            self.error = Some("导出请求已完成，但后台没有返回结果".to_string());
            self.notice = None;
            return;
        };
        let cancelled = result
            .get("cancelled")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        if cancelled {
            self.status = Status::Cancelled;
            self.task_id = None;
            self.percent = 0;
            self.result_path = None;
            self.error = None;
            self.notice = Some("已取消导出，现有文件未修改".to_string());
            return;
        }
        let skipped = result
            .get("skipped")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let started = result
            .get("started")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        if let Some(path) = result
            .get("output_path")
            .and_then(Value::as_str)
            .filter(|path| !path.trim().is_empty())
        {
            self.result_path = Some(path.to_string());
        }
        self.error = None;
        if skipped {
            self.status = Status::SubtitleReady;
            self.task_id = None;
            self.percent = 0;
            self.last_need_video = false;
            self.notice = Some("已保留字幕文件；本次未生成视频。".to_string());
        } else if started {
            self.status = Status::Running;
            self.percent = self.percent.max(1);
            if let Some(task_id) = result.get("task_id").and_then(Value::as_str) {
                self.task_id = Some(task_id.to_string());
            }
            self.notice = None;
        } else {
            self.status = Status::Failed;
            self.task_id = None;
            self.error = Some("后台没有启动导出任务".to_string());
        }
    }

    fn pick_action(&mut self, subtitle: bool) -> Action {
        self.pending = Some(if subtitle {
            Pending::PickingSubtitle
        } else {
            Pending::PickingVideo
        });
        self.error = None;
        self.notice = None;
        Action::RawRequest {
            method: METHOD_PICK_FILE.to_string(),
            params: build_pick_file_params(
                if subtitle {
                    "选择字幕"
                } else {
                    "选择视频"
                },
                if subtitle {
                    SUBTITLE_FILTERS
                } else {
                    VIDEO_FILTERS
                },
                "",
                "",
                false,
                false,
            ),
        }
    }

    fn begin_start(&mut self, need_video: bool, _soft_subtitle: bool) -> Option<Action> {
        if self.is_busy() {
            return None;
        }
        let video = normalized_path(&self.video_input).to_string();
        let subtitle = normalized_path(&self.subtitle_input).to_string();
        if subtitle.is_empty() {
            self.error = Some("请先选择字幕文件。".to_string());
            self.notice = None;
            return None;
        }
        if need_video && video.is_empty() {
            self.error = Some("请先选择视频文件。".to_string());
            self.notice = None;
            return None;
        }

        let mut params = Map::new();
        if !video.is_empty() {
            params.insert("video_path".to_string(), Value::String(video));
        }
        params.insert("subtitle_path".to_string(), Value::String(subtitle));
        self.pending = Some(Pending::Starting);
        self.status = Status::Starting;
        self.task_id = None;
        self.percent = 0;
        self.error = None;
        self.notice = None;
        self.result_path = None;
        self.last_need_video = need_video;
        Some(Action::RawRequest {
            method: METHOD_START_SYNTHESIS.to_string(),
            params: Value::Object(params),
        })
    }

    fn accepts_task(&mut self, data: &Value) -> bool {
        if !self.is_busy() {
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
        if event_id.is_some() {
            self.task_id = event_id.map(str::to_string);
        }
        true
    }

    fn invalidate_result(&mut self) {
        if self.is_busy() {
            return;
        }
        self.status = Status::Idle;
        self.percent = 0;
        self.result_path = None;
        self.error = None;
        self.notice = None;
        self.task_id = None;
    }

    fn sync_auto_path(&mut self, incoming: Option<&str>, video: bool) {
        if if video {
            self.manual_video
        } else {
            self.manual_subtitle
        } {
            return;
        }
        let Some(path) = incoming
            .map(|value| normalized_path(value).to_string())
            .filter(|value| !value.is_empty())
        else {
            return;
        };
        let input = if video {
            &mut self.video_input
        } else {
            &mut self.subtitle_input
        };
        let auto = if video {
            &mut self.auto_video
        } else {
            &mut self.auto_subtitle
        };
        let current = normalized_path(input).to_string();
        if current.is_empty() || auto.as_deref() == Some(current.as_str()) {
            *input = path.clone();
            *auto = Some(path);
        }
    }

    fn sync_auto_paths(&mut self, state: &State) {
        self.sync_auto_path(state.video_path.as_deref(), true);
        self.sync_auto_path(state.subtitle_path.as_deref(), false);
    }

    fn output_preview(
        &self,
        app_state: Option<&AppState>,
        need_video: bool,
        soft_subtitle: bool,
        render_mode: &str,
    ) -> String {
        if let Some(path) = &self.result_path {
            return path.clone();
        }
        let video = normalized_path(&self.video_input);
        let subtitle = normalized_path(&self.subtitle_input);
        if subtitle.is_empty() || (need_video && video.is_empty()) {
            return String::new();
        }
        if !need_video {
            return subtitle.to_string();
        }
        let output_dir = config_string(app_state, "output_dir", "");
        if output_dir.is_empty() {
            return String::new();
        }
        let source = if !video.is_empty() { video } else { subtitle };
        let stem = output_source_name(source);
        let mode = if soft_subtitle {
            "软字幕"
        } else if render_mode == "圆角背景" {
            "压制字幕-圆角背景"
        } else {
            "压制字幕-ASS"
        };
        let path = std::path::Path::new(&output_dir)
            .join(&stem)
            .join(format!("{stem}_视频_{mode}.mp4"));
        path.to_string_lossy().into_owned()
    }
}

#[derive(Clone, Copy)]
struct ChoiceSpec {
    values: &'static [&'static str],
    labels: &'static [&'static str],
}

fn draw_bool_combo(
    ui: &mut UiKit,
    key: &str,
    spec: ChoiceSpec,
    current: bool,
    width: f32,
    actions: &mut Vec<Action>,
) {
    let current = if current { "true" } else { "false" };
    let (labels, values, mut selected) = build_choices(Some(current), "true", spec);
    let refs = labels.iter().map(String::as_str).collect::<Vec<_>>();
    if ui.combo(&mut selected, &refs, width) {
        actions.push(config_bool_action(key, values[selected] == "true"));
    }
}

fn build_choices(
    current: Option<&str>,
    default: &str,
    spec: ChoiceSpec,
) -> (Vec<String>, Vec<String>, usize) {
    let current = current
        .map(str::trim)
        .filter(|value| !value.is_empty())
        .unwrap_or(default);
    let mut values = spec
        .values
        .iter()
        .map(|value| (*value).to_string())
        .collect::<Vec<_>>();
    let mut labels = spec
        .labels
        .iter()
        .map(|label| (*label).to_string())
        .collect::<Vec<_>>();
    if let Some(selected) = values.iter().position(|value| value == current) {
        return (labels, values, selected);
    }
    values.push(current.to_string());
    labels.push(format!("{current}（当前设置）"));
    let selected = values.len() - 1;
    (labels, values, selected)
}

fn subtitle_mode_index(soft_subtitle: bool, render_mode: &str) -> usize {
    if soft_subtitle {
        0
    } else if render_mode == "圆角背景" {
        2
    } else {
        1
    }
}

fn subtitle_mode_action(index: usize) -> Action {
    let mut values = Map::new();
    values.insert("soft_subtitle".to_string(), Value::Bool(index == 0));
    values.insert("use_subtitle_style".to_string(), Value::Bool(index != 0));
    values.insert(
        "subtitle_render_mode".to_string(),
        Value::String(
            if index == 2 {
                "圆角背景"
            } else {
                "ASS 样式"
            }
            .to_string(),
        ),
    );
    Action::ConfigSet { values }
}

fn config_string(app_state: Option<&AppState>, key: &str, default: &str) -> String {
    app_state
        .and_then(|state| state.config.get(key))
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .unwrap_or(default)
        .to_string()
}

fn config_bool(app_state: Option<&AppState>, key: &str, default: bool) -> bool {
    app_state
        .and_then(|state| state.config.get(key))
        .and_then(Value::as_bool)
        .unwrap_or(default)
}

fn config_string_action(key: &str, value: &str) -> Action {
    config_action(key, Value::String(value.to_string()))
}

fn config_bool_action(key: &str, value: bool) -> Action {
    config_action(key, Value::Bool(value))
}

fn config_action(key: &str, value: Value) -> Action {
    let mut values = Map::new();
    values.insert(key.to_string(), value);
    Action::ConfigSet { values }
}

fn normalized_path(path: &str) -> &str {
    path.trim().trim_matches('"').trim()
}

fn output_source_name(source: &str) -> String {
    let stem = Path::new(source)
        .file_stem()
        .and_then(|name| name.to_str())
        .unwrap_or("未命名");
    let mut name = stem;
    for prefix in [
        "【原始字幕】",
        "【下载字幕】",
        "【样式字幕】",
        "【字幕】",
        "【智幕】",
    ] {
        while let Some(stripped) = name.strip_prefix(prefix) {
            name = stripped;
        }
    }
    if let Some(stripped) = name.strip_suffix("_转录原文") {
        name = stripped;
    }
    for marker in ["_字幕_", "_视频_"] {
        if let Some((head, _)) = name.split_once(marker) {
            name = head;
        }
    }
    if name.trim().is_empty() {
        "未命名".to_string()
    } else {
        name.to_string()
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

fn is_video_path(path: &str) -> bool {
    let lower = path.trim().to_ascii_lowercase();
    [
        ".mp4", ".mkv", ".mov", ".avi", ".flv", ".wmv", ".webm", ".m4v",
    ]
    .iter()
    .any(|extension| lower.ends_with(extension))
}

fn value_non_empty<'a>(data: &'a Value, key: &str) -> Option<&'a str> {
    data.get(key)
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|value| !value.is_empty())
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

    #[test]
    fn pickers_build_read_only_file_dialogs_and_fill_fields() {
        let mut page = ExportPage::default();
        let action = page.pick_action(false);
        assert_eq!(action.method(), METHOD_PICK_FILE);
        assert_eq!(action.params()["multiple"], false);
        assert_eq!(action.params()["save"], false);
        assert_eq!(action.params()["title"], "选择视频");
        page.pending = Some(Pending::PickingVideo);
        page.handle_response(
            METHOD_PICK_FILE,
            &success(json!({"paths": ["C:/tmp/demo.mp4"], "cancelled": false})),
        );
        assert_eq!(page.video_input, "C:/tmp/demo.mp4");
        assert_eq!(page.pending, None);

        page.pending = Some(Pending::PickingSubtitle);
        page.handle_response(
            METHOD_PICK_FILE,
            &success(json!({"paths": ["C:/tmp/demo.srt"], "cancelled": false})),
        );
        assert_eq!(page.subtitle_input, "C:/tmp/demo.srt");
    }

    #[test]
    fn picker_cancel_and_error_are_readable() {
        let mut page = ExportPage::default();
        page.pending = Some(Pending::PickingSubtitle);
        page.handle_response(
            METHOD_PICK_FILE,
            &success(json!({"paths": [], "cancelled": true})),
        );
        assert!(page.notice.as_deref().unwrap().contains("取消"));

        page.pending = Some(Pending::PickingVideo);
        page.handle_response(
            METHOD_PICK_FILE,
            &failure("NO_PERMISSION", "无法打开对话框"),
        );
        assert!(page.error.unwrap().contains("NO_PERMISSION"));
    }

    #[test]
    fn subtitle_mode_maps_to_backend_config_combinations() {
        assert_eq!(subtitle_mode_index(true, "ASS 样式"), 0);
        assert_eq!(subtitle_mode_index(false, "ASS 样式"), 1);
        assert_eq!(subtitle_mode_index(false, "圆角背景"), 2);
        let action = subtitle_mode_action(2);
        assert_eq!(action.method(), "config.set");
        assert_eq!(
            action.params(),
            json!({"values": {
                "soft_subtitle": false,
                "use_subtitle_style": true,
                "subtitle_render_mode": "圆角背景"
            }})
        );
    }

    #[test]
    fn unknown_quality_value_is_preserved_in_choices() {
        let (labels, values, selected) =
            build_choices(Some("实验质量"), "中等质量", QUALITY_OPTIONS);
        assert_eq!(selected, values.len() - 1);
        assert_eq!(values[selected], "实验质量");
        assert!(labels[selected].contains("当前设置"));
    }

    #[test]
    fn start_validates_sources_and_builds_synthesis_params() {
        let mut page = ExportPage::default();
        assert!(page.begin_start(true, false).is_none());
        assert_eq!(page.status, Status::Idle);

        page.video_input = " C:/tmp/demo.mp4 ".to_string();
        page.subtitle_input = "\"C:/tmp/demo.srt\"".to_string();
        let action = page.begin_start(true, false).unwrap();
        assert_eq!(action.method(), METHOD_START_SYNTHESIS);
        assert_eq!(
            action.params(),
            json!({"video_path": "C:/tmp/demo.mp4", "subtitle_path": "C:/tmp/demo.srt"})
        );
        assert_eq!(page.status, Status::Starting);
        assert_eq!(page.pending, Some(Pending::Starting));
    }

    #[test]
    fn subtitle_only_export_does_not_require_video() {
        let mut page = ExportPage::default();
        page.subtitle_input = "C:/tmp/demo.srt".to_string();
        let action = page.begin_start(false, false).unwrap();
        assert_eq!(action.params(), json!({"subtitle_path": "C:/tmp/demo.srt"}));
    }

    #[test]
    fn start_response_handles_started_skipped_and_cancelled() {
        let mut page = ExportPage::default();
        page.video_input = "C:/tmp/a.mp4".to_string();
        page.subtitle_input = "C:/tmp/a.srt".to_string();
        page.begin_start(true, true).unwrap();
        page.handle_response(
            METHOD_START_SYNTHESIS,
            &success(json!({
                "started": true,
                "task_id": "task-1",
                "output_path": "C:/tmp/out.mp4"
            })),
        );
        assert_eq!(page.status, Status::Running);
        assert_eq!(page.task_id.as_deref(), Some("task-1"));
        assert_eq!(page.result_path.as_deref(), Some("C:/tmp/out.mp4"));

        let mut skipped = ExportPage::default();
        skipped.subtitle_input = "C:/tmp/a.srt".to_string();
        skipped.begin_start(false, false).unwrap();
        skipped.handle_response(
            METHOD_START_SYNTHESIS,
            &success(json!({
                "started": false,
                "skipped": true,
                "output_path": "C:/tmp/a.srt"
            })),
        );
        assert_eq!(skipped.status, Status::SubtitleReady);
        assert_eq!(skipped.result_path.as_deref(), Some("C:/tmp/a.srt"));

        let mut cancelled = ExportPage::default();
        cancelled.subtitle_input = "C:/tmp/a.srt".to_string();
        cancelled.begin_start(false, false).unwrap();
        cancelled.handle_response(
            METHOD_START_SYNTHESIS,
            &success(json!({"started": false, "cancelled": true})),
        );
        assert_eq!(cancelled.status, Status::Cancelled);
        assert!(cancelled.notice.unwrap().contains("未修改"));
    }

    #[test]
    fn progress_and_finish_events_only_accept_current_synthesis_task() {
        let mut page = ExportPage::default();
        page.subtitle_input = "C:/tmp/a.srt".to_string();
        page.begin_start(false, false).unwrap();
        page.handle_response(
            METHOD_START_SYNTHESIS,
            &success(json!({"started": true, "task_id": "task-1"})),
        );
        assert!(!page.handle_event(&Event::new(
            "task.progress",
            json!({"task_id": "other", "stage": "synthesis", "percent": 10, "message": "x"})
        )));
        assert!(!page.handle_event(&Event::new(
            "task.progress",
            json!({"task_id": "task-1", "stage": "subtitle", "percent": 10, "message": "x"})
        )));
        assert!(page.handle_event(&Event::new(
            "task.progress",
            json!({"task_id": "task-1", "stage": "synthesis", "percent": 62.6, "message": "编码中"})
        )));
        assert_eq!(page.status, Status::Running);
        assert_eq!(page.percent, 63);

        page.last_need_video = true;
        assert!(page.handle_event(&Event::new(
            "task.finished",
            json!({
                "task_id": "task-1",
                "stage": "synthesis",
                "outputs": [{"kind": "video", "path": "C:/tmp/result.mp4"}]
            })
        )));
        assert_eq!(page.status, Status::Completed);
        assert_eq!(page.result_path.as_deref(), Some("C:/tmp/result.mp4"));
    }

    #[test]
    fn early_events_and_errors_leave_page_in_clean_state() {
        let mut page = ExportPage::default();
        page.subtitle_input = "C:/tmp/a.srt".to_string();
        page.begin_start(false, false).unwrap();
        assert!(page.handle_event(&Event::new(
            "task.progress",
            json!({"task_id": "task-early", "stage": "synthesis", "percent": 8})
        )));
        assert_eq!(page.task_id.as_deref(), Some("task-early"));
        assert!(page.handle_event(&Event::new(
            "task.error",
            json!({"task_id": "task-early", "stage": "synthesis", "message": "磁盘已满"})
        )));
        assert_eq!(page.status, Status::Failed);
        assert_eq!(page.pending, None);
        assert!(page.error.unwrap().contains("磁盘已满"));
    }

    #[test]
    fn observe_state_auto_fills_but_does_not_overwrite_manual_choice() {
        let mut page = ExportPage::default();
        let mut state = State::default();
        state.video_path = Some("C:/tmp/auto.mp4".to_string());
        state.subtitle_path = Some("C:/tmp/auto.srt".to_string());
        page.observe_state(&state);
        assert_eq!(page.video_input, "C:/tmp/auto.mp4");
        assert_eq!(page.subtitle_input, "C:/tmp/auto.srt");

        page.video_input = "C:/tmp/manual.mp4".to_string();
        page.auto_video = None;
        page.manual_video = true;
        state.video_path = Some("C:/tmp/new-auto.mp4".to_string());
        page.observe_state(&state);
        assert_eq!(page.video_input, "C:/tmp/manual.mp4");

        page.video_input.clear();
        page.observe_state(&state);
        assert!(page.video_input.is_empty());
    }

    #[test]
    fn play_result_uses_video_open_after_completion() {
        let mut page = ExportPage::default();
        page.status = Status::Completed;
        page.result_path = Some("C:/tmp/result.mp4".to_string());
        page.pending = Some(Pending::Playing);
        page.handle_response(METHOD_VIDEO_OPEN, &success(json!({"window_id": "video-1"})));
        assert_eq!(page.pending, None);
        assert!(page.notice.unwrap().contains("视频窗口"));
    }
}

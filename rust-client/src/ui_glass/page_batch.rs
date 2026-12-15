use crate::app::{Action, AppState};
use crate::bridge::{Event, Response, State};
use crate::ui_glass::kit::UiKit;
use crate::ui_glass::store::build_pick_file_params;
use rust_glass::widgets::progress::ProgressBar;
use serde_json::{json, Value};

pub const METHOD_LIST: &str = "batch.list";
pub const METHOD_ADD: &str = "batch.add";
pub const METHOD_REMOVE: &str = "batch.remove";
pub const METHOD_CLEAR: &str = "batch.clear";
pub const METHOD_START: &str = "batch.start";
pub const METHOD_CANCEL: &str = "batch.cancel";
pub const METHOD_STOP_ALL: &str = "batch.stop_all";
pub const METHOD_PICK_FILE: &str = "dialog.pick_file";
pub const METHOD_REVEAL_PATH: &str = "shell.reveal_path";

const AUDIO_FILTER: &str = "音视频文件 (*.aac *.ac3 *.aiff *.amr *.ape *.au *.flac *.m4a *.mp2 *.mp3 *.mka *.oga *.ogg *.opus *.ra *.wav *.wma *.mp4 *.webm *.ogm *.mov *.mkv *.avi *.wmv *.flv *.m4v *.ts *.mpg *.mpeg *.vob *.asf *.rm *.rmvb *.m2ts *.mts *.dv *.gxf *.tod *.mxf *.f4v);;所有文件 (*.*)";
const SUBTITLE_FILTER: &str = "字幕文件 (*.srt *.ass *.vtt);;所有文件 (*.*)";

const TASK_TYPES: [TaskTypeSpec; 4] = [
    TaskTypeSpec {
        value: "transcribe",
        label: "批量转录",
        description: "仅进行语音识别，生成字幕文件",
        filter: AUDIO_FILTER,
    },
    TaskTypeSpec {
        value: "subtitle",
        label: "批量字幕",
        description: "对已有字幕进行分割、优化或翻译",
        filter: SUBTITLE_FILTER,
    },
    TaskTypeSpec {
        value: "trans_sub",
        label: "转录+字幕",
        description: "先转录再处理字幕，不合成视频",
        filter: AUDIO_FILTER,
    },
    TaskTypeSpec {
        value: "full_process",
        label: "全流程处理",
        description: "转录 → 字幕处理 → 合成视频",
        filter: AUDIO_FILTER,
    },
];

#[derive(Clone, Copy)]
struct TaskTypeSpec {
    value: &'static str,
    label: &'static str,
    description: &'static str,
    filter: &'static str,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BatchTask {
    pub file_path: String,
    pub task_type: String,
    pub status: String,
    pub progress: u8,
    pub message: Option<String>,
    pub outputs: Vec<String>,
    pub error: Option<String>,
}

impl BatchTask {
    fn from_value(value: &Value) -> Result<Self, String> {
        let obj = value
            .as_object()
            .ok_or_else(|| "批量任务不是对象".to_string())?;
        let file_path = obj
            .get("file_path")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|path| !path.is_empty())
            .ok_or_else(|| "批量任务缺少文件路径".to_string())?
            .to_string();
        let task_type = obj
            .get("task_type")
            .and_then(Value::as_str)
            .filter(|value| TASK_TYPES.iter().any(|spec| spec.value == *value))
            .unwrap_or("full_process")
            .to_string();
        let status = obj
            .get("status")
            .and_then(Value::as_str)
            .filter(|value| {
                matches!(
                    *value,
                    "waiting" | "running" | "completed" | "failed" | "cancelled"
                )
            })
            .unwrap_or("waiting")
            .to_string();
        let progress = obj
            .get("progress")
            .and_then(|value| {
                value
                    .as_u64()
                    .or_else(|| value.as_i64().and_then(|v| u64::try_from(v).ok()))
                    .or_else(|| value.as_f64().map(|v| v.round() as u64))
            })
            .unwrap_or(0)
            .min(100) as u8;
        let message = non_empty_string(obj.get("message"));
        let error = non_empty_string(obj.get("error"));
        let outputs = obj
            .get("outputs")
            .and_then(Value::as_array)
            .map(|items| {
                items
                    .iter()
                    .filter_map(|item| match item {
                        Value::String(path) => Some(path.trim().to_string()),
                        Value::Object(map) => map
                            .get("path")
                            .and_then(Value::as_str)
                            .map(|path| path.trim().to_string()),
                        _ => None,
                    })
                    .filter(|path| !path.is_empty())
                    .collect()
            })
            .unwrap_or_default();
        Ok(Self {
            file_path,
            task_type,
            status,
            progress,
            message,
            outputs,
            error,
        })
    }

    pub fn is_active(&self) -> bool {
        matches!(self.status.as_str(), "waiting" | "running")
    }

    fn status_label(&self) -> &'static str {
        match self.status.as_str() {
            "waiting" => "等待中",
            "running" => "处理中",
            "completed" => "已完成",
            "failed" => "失败",
            "cancelled" => "已取消",
            _ => "等待中",
        }
    }

    fn type_label(&self) -> &'static str {
        TASK_TYPES
            .iter()
            .find(|spec| spec.value == self.task_type)
            .map(|spec| spec.label)
            .unwrap_or("全流程处理")
    }

    fn output_label(&self) -> String {
        self.outputs
            .first()
            .map(|path| basename(path))
            .unwrap_or_else(|| "尚未生成文件".to_string())
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Pending {
    Listing,
    Picking,
    Adding,
    Removing,
    Clearing,
    Starting,
    Cancelling,
    Stopping,
}

pub struct BatchPage {
    pub tasks: Vec<BatchTask>,
    pub task_type_index: usize,
    pub selected_path: Option<String>,
    pub error: Option<String>,
    pub notice: Option<String>,
    pending: Option<Pending>,
    action_path: Option<String>,
    loaded_once: bool,
    refresh_needed: bool,
    previous_batch_active: Option<bool>,
}

impl Default for BatchPage {
    fn default() -> Self {
        Self {
            tasks: Vec::new(),
            task_type_index: 3,
            selected_path: None,
            error: None,
            notice: None,
            pending: None,
            action_path: None,
            loaded_once: false,
            refresh_needed: false,
            previous_batch_active: None,
        }
    }
}

impl BatchPage {
    pub fn observe_state(&mut self, state: &State) {
        if self.previous_batch_active == Some(true) && !state.batch_active {
            self.refresh_needed = true;
        }
        self.previous_batch_active = Some(state.batch_active);
    }

    pub fn mark_dispatch_failed(&mut self, message: impl Into<String>) {
        let Some(pending) = self.pending.take() else {
            return;
        };
        if pending == Pending::Listing {
            self.loaded_once = false;
        }
        self.action_path = None;
        self.error = Some(message.into());
        self.notice = None;
    }

    pub fn handle_response(&mut self, method: &str, response: &Response) -> Option<Action> {
        let expected = match method {
            METHOD_LIST => Pending::Listing,
            METHOD_PICK_FILE => Pending::Picking,
            METHOD_ADD => Pending::Adding,
            METHOD_REMOVE => Pending::Removing,
            METHOD_CLEAR => Pending::Clearing,
            METHOD_START => Pending::Starting,
            METHOD_CANCEL => Pending::Cancelling,
            METHOD_STOP_ALL => Pending::Stopping,
            _ => return None,
        };
        if self.pending != Some(expected) {
            return None;
        }
        self.pending = None;

        if let Some(message) = response_error(response) {
            self.action_path = None;
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let result = response
            .result
            .as_ref()
            .and_then(Value::as_object)
            .cloned()
            .unwrap_or_default();

        match expected {
            Pending::Listing => {
                let Some(tasks) = result.get("tasks") else {
                    self.error = Some("后台没有返回批量队列".to_string());
                    self.notice = None;
                    return None;
                };
                match parse_tasks(tasks) {
                    Ok(tasks) => {
                        self.replace_tasks(tasks);
                        self.error = None;
                    }
                    Err(message) => {
                        self.error = Some(message);
                        self.notice = None;
                    }
                }
                None
            }
            Pending::Picking => {
                if result
                    .get("cancelled")
                    .and_then(Value::as_bool)
                    .unwrap_or(false)
                {
                    self.notice = Some("已取消选择文件".to_string());
                    self.error = None;
                    return None;
                }
                let paths = string_list(result.get("paths"));
                if paths.is_empty() {
                    self.error = Some("文件对话框没有返回可用路径".to_string());
                    self.notice = None;
                    return None;
                }
                self.pending = Some(Pending::Adding);
                self.error = None;
                self.notice = Some("正在添加到批量队列...".to_string());
                Some(raw_request(
                    METHOD_ADD,
                    json!({
                        "paths": paths,
                        "task_type": current_task_type(self.task_type_index)
                    }),
                ))
            }
            Pending::Adding => {
                let added = string_list(result.get("added"));
                let skipped = result
                    .get("skipped")
                    .and_then(Value::as_array)
                    .map_or(0, Vec::len);
                if let Some(tasks) = result.get("tasks") {
                    match parse_tasks(tasks) {
                        Ok(tasks) => {
                            self.replace_tasks(tasks);
                            if self.selected_path.is_none() {
                                self.selected_path = added.last().cloned();
                            }
                        }
                        Err(message) => {
                            self.error = Some(message);
                            self.notice = None;
                            return None;
                        }
                    }
                } else if !added.is_empty() {
                    self.refresh_needed = true;
                }
                self.error = None;
                self.notice = Some(if skipped > 0 {
                    format!("已添加 {} 个任务，跳过 {skipped} 项", added.len())
                } else if added.is_empty() {
                    "没有添加新任务".to_string()
                } else {
                    format!("已添加 {} 个任务", added.len())
                });
                None
            }
            Pending::Removing | Pending::Cancelling => {
                let path = self.action_path.take();
                let accepted = if expected == Pending::Removing {
                    result
                        .get("removed")
                        .and_then(Value::as_bool)
                        .unwrap_or(false)
                } else {
                    result
                        .get("cancelled")
                        .and_then(Value::as_bool)
                        .unwrap_or(false)
                };
                if accepted {
                    if let Some(path) = path.as_deref() {
                        self.remove_local_task(path);
                    }
                    self.error = None;
                    self.notice = Some(if expected == Pending::Removing {
                        "已从队列移除任务".to_string()
                    } else {
                        "已取消排队任务".to_string()
                    });
                } else {
                    self.error = None;
                    self.notice = Some(if expected == Pending::Cancelling {
                        "运行中的任务暂时无法立即取消，请等待当前文件处理结束".to_string()
                    } else {
                        "活动任务无法移除，请先取消或等待完成".to_string()
                    });
                }
                None
            }
            Pending::Clearing => {
                if result
                    .get("cleared")
                    .and_then(Value::as_bool)
                    .unwrap_or(false)
                {
                    self.replace_tasks(Vec::new());
                    self.notice = Some("已清空批量队列".to_string());
                    self.error = None;
                } else {
                    self.notice = Some("队列未能清空".to_string());
                }
                None
            }
            Pending::Starting => {
                let cancelled = result
                    .get("cancelled")
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                let started = string_list(result.get("started"));
                if cancelled {
                    self.notice = Some("已取消开始处理，现有输出文件未修改".to_string());
                } else if started.is_empty() {
                    self.notice = Some("没有可开始处理的等待任务".to_string());
                } else {
                    for path in &started {
                        if let Some(task) = self.task_mut(path) {
                            task.status = "waiting".to_string();
                            task.progress = 0;
                            task.error = None;
                            task.message = Some("已加入批量队列".to_string());
                        }
                    }
                    self.notice = Some(format!("已开始处理 {} 个任务", started.len()));
                }
                self.error = None;
                None
            }
            Pending::Stopping => {
                self.action_path = None;
                let active: Vec<String> = self
                    .tasks
                    .iter()
                    .filter(|task| task.is_active())
                    .map(|task| task.file_path.clone())
                    .collect();
                for path in active {
                    self.remove_local_task(&path);
                }
                self.error = None;
                self.notice = Some("已停止批量处理并移除未完成任务".to_string());
                None
            }
        }
    }

    pub fn handle_event(&mut self, event: &Event) -> bool {
        if event.data.get("stage").and_then(Value::as_str) != Some("batch") {
            return false;
        }
        let Some(path) = event
            .data
            .get("file_path")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|path| !path.is_empty())
        else {
            return false;
        };

        match event.event.as_str() {
            "task.progress" => {
                let percent = parse_percent(event.data.get("percent"));
                let message = non_empty_string(event.data.get("message"));
                if let Some(task) = self.task_mut(path) {
                    task.status = "running".to_string();
                    task.progress = percent;
                    task.message = message;
                    task.error = None;
                } else {
                    self.refresh_needed = true;
                }
                true
            }
            "task.finished" => {
                let outputs = event
                    .data
                    .get("outputs")
                    .map(parse_outputs)
                    .unwrap_or_default();
                if let Some(task) = self.task_mut(path) {
                    task.status = "completed".to_string();
                    task.progress = 100;
                    task.message = non_empty_string(event.data.get("summary"));
                    task.error = None;
                    if !outputs.is_empty() {
                        task.outputs = outputs;
                    }
                } else {
                    self.refresh_needed = true;
                }
                self.notice = Some(format!("已完成：{}", basename(path)));
                self.error = None;
                true
            }
            "task.error" => {
                let message = non_empty_string(event.data.get("message"))
                    .unwrap_or_else(|| "处理失败，后台没有提供详细原因".to_string());
                if let Some(task) = self.task_mut(path) {
                    task.status = "failed".to_string();
                    task.error = Some(message.clone());
                    task.message = None;
                } else {
                    self.refresh_needed = true;
                }
                self.notice = None;
                self.error = Some(format!("{}：{}", basename(path), message));
                true
            }
            "task.cancelled" => {
                if self.task_mut(path).is_some() {
                    self.remove_local_task(path);
                } else {
                    self.refresh_needed = true;
                }
                self.error = None;
                self.notice = Some(format!("已取消：{}", basename(path)));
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
        let ready = app_state.is_some_and(|state| state.is_ready());
        if ready && self.pending.is_none() && (!self.loaded_once || self.refresh_needed) {
            self.loaded_once = true;
            self.refresh_needed = false;
            self.pending = Some(Pending::Listing);
            self.error = None;
            actions.push(raw_request(METHOD_LIST, json!({})));
        }

        let state_active = app_state.is_some_and(|state| state.state.batch_active);
        let active = state_active || self.tasks.iter().any(BatchTask::is_active);
        let locked = active || self.pending.is_some();
        let waiting = self
            .tasks
            .iter()
            .filter(|task| task.status == "waiting")
            .count();
        let output_dir = config_string(app_state, "output_dir", "输出目录");

        ui.secondary("将多个媒体文件加入队列，统一安排转录、字幕处理或完整流程。");
        ui.space(4.0);

        let old_type_index = self.task_type_index;
        let mut next_type_index = old_type_index;
        let mut pick_clicked = false;
        let mut clear_clicked = false;
        let mut refresh_clicked = false;
        let mut start_clicked = false;
        let mut stop_clicked = false;
        let type_labels = TASK_TYPES.map(|spec| spec.label);
        let type_description = TASK_TYPES
            .get(next_type_index)
            .map(|spec| spec.description)
            .unwrap_or("");

        ui.card(|ui| {
            ui.horizontal(|ui| {
                ui.combo(&mut next_type_index, &type_labels, 150.0);
                pick_clicked = ui.button("添加文件").clicked();
                clear_clicked = ui.button("清空列表").clicked();
                refresh_clicked = ui.button("刷新").clicked();
                if waiting > 0 {
                    start_clicked = ui
                        .prominent_button(&format!("开始处理 ({waiting})"))
                        .clicked();
                }
                if active {
                    stop_clicked = ui.button("停止全部").clicked();
                }
            });
            ui.caption(type_description);
            if let Some(pending) = self.pending {
                let text = match pending {
                    Pending::Listing => "正在刷新批量队列...",
                    Pending::Picking => "请在文件对话框中选择要加入队列的文件...",
                    Pending::Adding => "正在添加文件到批量队列...",
                    Pending::Removing => "正在移除任务...",
                    Pending::Clearing => "正在清空队列...",
                    Pending::Starting => "正在启动批量处理...",
                    Pending::Cancelling => "正在取消任务...",
                    Pending::Stopping => "正在停止批量处理...",
                };
                ui.caption(text);
            } else if active {
                ui.caption("批量任务运行中；队列、任务类型和清空操作暂时锁定。");
            }
        });

        if next_type_index != old_type_index {
            if locked {
                self.task_type_index = old_type_index;
                self.notice = Some("批处理运行中，暂时无法切换任务类型".to_string());
            } else {
                self.task_type_index = next_type_index;
                self.error = None;
                self.notice = None;
            }
        }
        if self.pending.is_none() {
            if pick_clicked {
                if locked {
                    self.notice = Some("批处理运行中，暂时不能添加文件".to_string());
                } else {
                    let filter = TASK_TYPES[self.task_type_index].filter;
                    self.pending = Some(Pending::Picking);
                    self.error = None;
                    self.notice = None;
                    actions.push(raw_request(
                        METHOD_PICK_FILE,
                        build_pick_file_params("选择批量处理文件", filter, "", "", true, false),
                    ));
                }
            } else if clear_clicked {
                if locked {
                    self.notice = Some("请先停止或等待当前批量任务结束".to_string());
                } else if !self.tasks.is_empty() {
                    self.pending = Some(Pending::Clearing);
                    self.error = None;
                    self.notice = None;
                    actions.push(raw_request(METHOD_CLEAR, json!({})));
                }
            } else if refresh_clicked {
                self.pending = Some(Pending::Listing);
                self.loaded_once = true;
                self.refresh_needed = false;
                self.error = None;
                self.notice = None;
                actions.push(raw_request(METHOD_LIST, json!({})));
            } else if start_clicked && waiting > 0 {
                self.pending = Some(Pending::Starting);
                self.error = None;
                self.notice = None;
                actions.push(raw_request(METHOD_START, json!({})));
            } else if stop_clicked && active {
                self.pending = Some(Pending::Stopping);
                self.error = None;
                self.notice = None;
                actions.push(raw_request(METHOD_STOP_ALL, json!({})));
            }
        }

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

        ui.space(4.0);
        let selected = self.selected_task().cloned();
        let mut reveal_path: Option<String> = None;
        let mut selected_action: Option<String> = None;
        ui.card(|ui| {
            ui.subheading("输出位置");
            if let Some(task) = &selected {
                ui.label(&basename(&task.file_path));
                ui.monospace(&task.file_path);
                ui.space(2.0);
                ui.label("输出文件");
                if task.outputs.is_empty() {
                    ui.secondary("尚未生成文件");
                } else {
                    for output in task.outputs.iter().take(4) {
                        ui.monospace(output);
                    }
                    if task.outputs.len() > 4 {
                        ui.caption(&format!("另有 {} 个输出文件", task.outputs.len() - 4));
                    }
                }
                ui.space(2.0);
                ui.horizontal(|ui| {
                    if ui.button("打开所在位置").clicked() {
                        reveal_path = Some(
                            task.outputs
                                .first()
                                .cloned()
                                .unwrap_or_else(|| task.file_path.clone()),
                        );
                    }
                    if task.status == "waiting" && ui.button("取消排队").clicked() {
                        selected_action = Some(task.file_path.clone());
                    } else if !task.is_active() && ui.button("移除任务").clicked() {
                        selected_action = Some(task.file_path.clone());
                    }
                });
            } else {
                ui.secondary(&format!(
                    "结果目录：{output_dir}。选择队列中的文件可查看完整输入与输出路径。"
                ));
            }
        });
        if let Some(path) = reveal_path {
            actions.push(raw_request(METHOD_REVEAL_PATH, json!({ "path": path })));
        }
        if let Some(path) = selected_action {
            self.begin_remove_or_cancel(&path, actions);
        }

        ui.space(4.0);
        let tasks = self.tasks.clone();
        let mut select_path: Option<String> = None;
        let mut row_action: Option<String> = None;
        ui.card(|ui| {
            ui.horizontal(|ui| {
                ui.subheading(&format!("处理队列 · {} 项", tasks.len()));
                ui.secondary(if tasks.is_empty() {
                    "等待添加文件"
                } else {
                    "点击文件名选择任务，可查看完整输入与输出路径"
                });
            });
            ui.space(2.0);
            ui.grid(4, 8.0, |ui, column| {
                ui.strong(["文件名", "进度", "状态", "输出文件"][column]);
            });
            ui.space(1.0);
            ui.separator();
            ui.space(1.0);
            if tasks.is_empty() {
                ui.space(12.0);
                ui.horizontal_centered(|ui| {
                    ui.subheading("处理队列为空");
                });
                ui.horizontal_centered(|ui| {
                    ui.secondary("添加多个文件，或选择文件后开始批量处理。");
                });
                ui.space(12.0);
                return;
            }
            ui.scroll("batch_task_table", 360.0, |ui| {
                for task in &tasks {
                    let selected = self.selected_path.as_deref() == Some(task.file_path.as_str());
                    let mut clicked_select = false;
                    let mut clicked_action = false;
                    ui.grid(4, 8.0, |ui, column| match column {
                        0 => {
                            let name = truncate(&basename(&task.file_path), 30);
                            let label = if selected {
                                format!("● {name}")
                            } else {
                                name
                            };
                            if ui.button(&label).clicked() {
                                clicked_select = true;
                            }
                            ui.caption(task.type_label());
                        }
                        1 => {
                            ui.add(ProgressBar::new(task.progress as f32 / 100.0).height(8.0));
                            ui.caption(&format!("{}%", task.progress));
                        }
                        2 => {
                            ui.label(task.status_label());
                            if let Some(error) = task.error.as_deref() {
                                ui.caption(&truncate(error, 38));
                            } else if let Some(message) = task.message.as_deref() {
                                ui.caption(&truncate(message, 38));
                            }
                            match task.status.as_str() {
                                "waiting" => {
                                    if ui.button("取消排队").clicked() {
                                        clicked_action = true;
                                    }
                                }
                                "running" => {
                                    ui.caption("等待当前文件结束");
                                }
                                _ => {
                                    if ui.button("移除").clicked() {
                                        clicked_action = true;
                                    }
                                }
                            }
                        }
                        _ => {
                            ui.label(&truncate(&task.output_label(), 28));
                            if task.outputs.len() > 1 {
                                ui.caption(&format!("另有 {} 个输出", task.outputs.len() - 1));
                            }
                        }
                    });
                    ui.space(2.0);
                    ui.separator();
                    ui.space(2.0);
                    if clicked_select {
                        select_path = Some(task.file_path.clone());
                    }
                    if clicked_action {
                        row_action = Some(task.file_path.clone());
                    }
                }
            });
        });
        if let Some(path) = select_path {
            self.selected_path = Some(path);
        }
        if let Some(path) = row_action {
            self.begin_remove_or_cancel(&path, actions);
        }
    }

    fn selected_task(&self) -> Option<&BatchTask> {
        let selected = self.selected_path.as_deref()?;
        self.tasks
            .iter()
            .find(|task| same_path(&task.file_path, selected))
    }

    fn task_mut(&mut self, path: &str) -> Option<&mut BatchTask> {
        self.tasks
            .iter_mut()
            .find(|task| same_path(&task.file_path, path))
    }

    fn replace_tasks(&mut self, tasks: Vec<BatchTask>) {
        self.tasks = tasks;
        if let Some(first) = self.tasks.first() {
            if let Some(index) = TASK_TYPES
                .iter()
                .position(|spec| spec.value == first.task_type)
            {
                self.task_type_index = index;
            }
        }
        if let Some(selected) = self.selected_path.as_deref() {
            if !self
                .tasks
                .iter()
                .any(|task| same_path(&task.file_path, selected))
            {
                self.selected_path = None;
            }
        }
    }

    fn remove_local_task(&mut self, path: &str) {
        self.tasks.retain(|task| !same_path(&task.file_path, path));
        if self
            .selected_path
            .as_deref()
            .is_some_and(|selected| same_path(selected, path))
        {
            self.selected_path = None;
        }
    }

    fn begin_remove_or_cancel(&mut self, path: &str, actions: &mut Vec<Action>) {
        if self.pending.is_some() {
            return;
        }
        let Some(task) = self.task_mut(path).cloned() else {
            return;
        };
        if task.status == "waiting" {
            self.pending = Some(Pending::Cancelling);
            self.action_path = Some(task.file_path.clone());
            self.error = None;
            self.notice = None;
            actions.push(raw_request(
                METHOD_CANCEL,
                json!({ "file_path": task.file_path }),
            ));
        } else if !task.is_active() {
            self.pending = Some(Pending::Removing);
            self.action_path = Some(task.file_path.clone());
            self.error = None;
            self.notice = None;
            actions.push(raw_request(
                METHOD_REMOVE,
                json!({ "file_path": task.file_path }),
            ));
        } else {
            self.notice = Some("运行中的任务暂时无法立即取消".to_string());
        }
    }
}

fn current_task_type(index: usize) -> &'static str {
    TASK_TYPES
        .get(index)
        .map(|spec| spec.value)
        .unwrap_or("full_process")
}

fn parse_tasks(value: &Value) -> Result<Vec<BatchTask>, String> {
    let items = value
        .as_array()
        .ok_or_else(|| "批量任务列表格式不正确".to_string())?;
    items.iter().map(BatchTask::from_value).collect()
}

fn parse_outputs(value: &Value) -> Vec<String> {
    value
        .as_array()
        .map(|items| {
            items
                .iter()
                .filter_map(|item| match item {
                    Value::String(path) => Some(path.trim().to_string()),
                    Value::Object(map) => map
                        .get("path")
                        .and_then(Value::as_str)
                        .map(|path| path.trim().to_string()),
                    _ => None,
                })
                .filter(|path| !path.is_empty())
                .collect()
        })
        .unwrap_or_default()
}

fn string_list(value: Option<&Value>) -> Vec<String> {
    value
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(Value::as_str)
                .map(str::trim)
                .filter(|item| !item.is_empty())
                .map(ToString::to_string)
                .collect()
        })
        .unwrap_or_default()
}

fn parse_percent(value: Option<&Value>) -> u8 {
    value
        .and_then(|value| {
            value
                .as_u64()
                .or_else(|| value.as_i64().and_then(|v| u64::try_from(v).ok()))
                .or_else(|| value.as_f64().map(|v| v.round() as u64))
        })
        .unwrap_or(0)
        .min(100) as u8
}

fn non_empty_string(value: Option<&Value>) -> Option<String> {
    value
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|text| !text.is_empty())
        .map(ToString::to_string)
}

fn response_error(response: &Response) -> Option<String> {
    if response.ok {
        return None;
    }
    Some(
        response
            .error
            .as_ref()
            .map(|error| error.message.clone())
            .filter(|message| !message.trim().is_empty())
            .unwrap_or_else(|| "批量处理请求失败，后台没有提供详细原因".to_string()),
    )
}

fn raw_request(method: &str, params: Value) -> Action {
    Action::RawRequest {
        method: method.to_string(),
        params,
    }
}

fn config_string(app_state: Option<&AppState>, key: &str, default: &str) -> String {
    app_state
        .and_then(|state| state.config.get(key))
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .unwrap_or(default)
        .to_string()
}

fn basename(path: &str) -> String {
    path.trim_matches('"')
        .rsplit(['\\', '/'])
        .find(|part| !part.is_empty())
        .unwrap_or(path)
        .to_string()
}

fn truncate(text: &str, max_chars: usize) -> String {
    let mut chars = text.chars();
    let prefix: String = chars.by_ref().take(max_chars).collect();
    if chars.next().is_some() {
        format!("{prefix}…")
    } else {
        prefix
    }
}

fn same_path(left: &str, right: &str) -> bool {
    left.trim()
        .trim_matches('"')
        .replace('/', "\\")
        .eq_ignore_ascii_case(right.trim().trim_matches('"').replace('/', "\\").as_str())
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

    fn task(path: &str, status: &str, progress: u64) -> Value {
        json!({
            "file_path": path,
            "task_type": "full_process",
            "status": status,
            "progress": progress,
            "outputs": [{"kind": "subtitle", "path": "C:\\out\\demo.srt"}]
        })
    }

    #[test]
    fn list_parses_tasks_and_selects_existing_path() {
        let mut page = BatchPage::default();
        page.selected_path = Some("C:\\media\\a.mp4".to_string());
        page.pending = Some(Pending::Listing);
        page.handle_response(
            METHOD_LIST,
            &success(json!({
                "tasks": [
                    task("C:\\media\\a.mp4", "running", 40),
                    task("C:\\media\\b.mp4", "waiting", 0)
                ]
            })),
        );
        assert_eq!(page.tasks.len(), 2);
        assert_eq!(page.tasks[0].progress, 40);
        assert_eq!(page.tasks[0].outputs, vec!["C:\\out\\demo.srt"]);
        assert_eq!(page.selected_path.as_deref(), Some("C:\\media\\a.mp4"));
    }

    #[test]
    fn picker_response_builds_batch_add_with_selected_task_type() {
        let mut page = BatchPage::default();
        page.task_type_index = 1;
        page.pending = Some(Pending::Picking);
        let action = page
            .handle_response(
                METHOD_PICK_FILE,
                &success(json!({
                    "paths": ["C:\\media\\a.srt", "C:\\media\\b.srt"],
                    "cancelled": false
                })),
            )
            .expect("batch.add action");
        assert_eq!(action.method(), METHOD_ADD);
        assert_eq!(
            action.params(),
            json!({
                "paths": ["C:\\media\\a.srt", "C:\\media\\b.srt"],
                "task_type": "subtitle"
            })
        );
        assert_eq!(page.pending, Some(Pending::Adding));
    }

    #[test]
    fn add_response_updates_queue_and_reports_skipped() {
        let mut page = BatchPage::default();
        page.pending = Some(Pending::Adding);
        page.handle_response(
            METHOD_ADD,
            &success(json!({
                "added": ["C:\\media\\a.mp4"],
                "skipped": [{"path": "x", "reason": "任务已存在"}],
                "tasks": [task("C:\\media\\a.mp4", "waiting", 0)]
            })),
        );
        assert_eq!(page.tasks.len(), 1);
        assert_eq!(page.selected_path.as_deref(), Some("C:\\media\\a.mp4"));
        assert!(page.notice.as_deref().unwrap().contains("跳过 1"));
    }

    #[test]
    fn remove_clear_start_cancel_and_stop_use_expected_protocol() {
        let mut page = BatchPage::default();
        page.tasks = vec![BatchTask {
            file_path: "C:\\media\\a.mp4".into(),
            task_type: "full_process".into(),
            status: "waiting".into(),
            progress: 0,
            message: None,
            outputs: vec![],
            error: None,
        }];
        let mut actions = Vec::new();
        page.begin_remove_or_cancel("C:\\media\\a.mp4", &mut actions);
        assert_eq!(actions[0].method(), METHOD_CANCEL);
        assert_eq!(page.pending, Some(Pending::Cancelling));
        page.handle_response(METHOD_CANCEL, &success(json!({"cancelled": true})));
        assert!(page.tasks.is_empty());

        page.pending = Some(Pending::Clearing);
        page.handle_response(METHOD_CLEAR, &success(json!({"cleared": true})));
        assert!(page.tasks.is_empty());

        page.tasks = vec![BatchTask::from_value(&task("C:\\a.mp4", "waiting", 0)).unwrap()];
        page.pending = Some(Pending::Starting);
        page.handle_response(
            METHOD_START,
            &success(json!({"started": ["C:\\a.mp4"], "cancelled": false})),
        );
        assert!(page.notice.as_deref().unwrap().contains("已开始处理"));

        page.tasks[0].status = "running".into();
        page.pending = Some(Pending::Stopping);
        page.handle_response(METHOD_STOP_ALL, &success(json!({"stopped": true})));
        assert!(page.tasks.is_empty());
    }

    #[test]
    fn progress_finished_error_and_cancelled_events_update_queue() {
        let mut page = BatchPage::default();
        page.tasks = vec![
            BatchTask::from_value(&task("C:\\a.mp4", "waiting", 0)).unwrap(),
            BatchTask::from_value(&task("C:\\b.mp4", "waiting", 0)).unwrap(),
        ];
        assert!(page.handle_event(&Event::new(
            "task.progress",
            json!({
                "stage": "batch",
                "file_path": "C:\\a.mp4",
                "percent": 65,
                "message": "正在识别"
            })
        )));
        assert_eq!(page.tasks[0].status, "running");
        assert_eq!(page.tasks[0].progress, 65);

        assert!(page.handle_event(&Event::new(
            "task.finished",
            json!({
                "stage": "batch",
                "file_path": "C:\\a.mp4",
                "outputs": [{"path": "C:\\out\\done.mp4"}],
                "summary": "处理完成"
            })
        )));
        assert_eq!(page.tasks[0].status, "completed");
        assert_eq!(page.tasks[0].progress, 100);
        assert_eq!(page.tasks[0].outputs, vec!["C:\\out\\done.mp4"]);

        assert!(page.handle_event(&Event::new(
            "task.error",
            json!({
                "stage": "batch",
                "file_path": "C:\\b.mp4",
                "message": "模型不可用"
            })
        )));
        assert_eq!(page.tasks[1].status, "failed");
        assert_eq!(page.tasks[1].error.as_deref(), Some("模型不可用"));
        assert!(page.error.as_deref().unwrap().contains("模型不可用"));

        assert!(page.handle_event(&Event::new(
            "task.cancelled",
            json!({"stage": "batch", "file_path": "C:\\b.mp4"})
        )));
        assert_eq!(page.tasks.len(), 1);
    }

    #[test]
    fn active_state_locks_mutations_and_tracks_completion_refresh() {
        let mut page = BatchPage::default();
        page.observe_state(&State {
            batch_active: true,
            ..State::default()
        });
        assert_eq!(page.previous_batch_active, Some(true));
        page.observe_state(&State::default());
        assert!(page.refresh_needed);
    }

    #[test]
    fn backend_error_and_dispatch_failure_are_readable_and_clear_pending() {
        let mut page = BatchPage::default();
        page.pending = Some(Pending::Adding);
        page.handle_response(METHOD_ADD, &failure("BUSY", "批处理运行中"));
        assert_eq!(page.pending, None);
        assert_eq!(page.error.as_deref(), Some("批处理运行中"));

        page.loaded_once = true;
        page.pending = Some(Pending::Listing);
        page.mark_dispatch_failed("桥接不可用");
        assert!(!page.loaded_once);
        assert_eq!(page.pending, None);
        assert_eq!(page.error.as_deref(), Some("桥接不可用"));
    }
}

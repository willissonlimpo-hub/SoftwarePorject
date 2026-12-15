use crate::app::{Action, AppState};
use crate::bridge::Response;
use crate::ui_glass::kit::UiKit;
use crate::ui_glass::page_workflow::{
    build_pick_file_params, build_prepare_params, format_duration, output_kind_label, PreparedInfo,
    METHOD_PICK_FILE, METHOD_PREPARE,
};
use serde_json::{Map, Value};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Pending {
    PickingFile,
    Preparing,
}

pub struct ImportPage {
    pub source: String,
    pub prepared: Option<PreparedInfo>,
    pub error: Option<String>,
    pub notice: Option<String>,
    pending: Option<Pending>,
    preparing_source: Option<String>,
    prepared_source: Option<String>,
}

impl Default for ImportPage {
    fn default() -> Self {
        Self {
            source: String::new(),
            prepared: None,
            error: None,
            notice: None,
            pending: None,
            preparing_source: None,
            prepared_source: None,
        }
    }
}

impl ImportPage {
    pub fn prepared_ready(&self) -> bool {
        self.prepared.as_ref().is_some_and(|info| info.ready)
            && self.prepared_source.as_deref() == Some(normalized_source(&self.source))
    }

    pub fn is_pending(&self) -> bool {
        self.pending.is_some()
    }

    pub fn mark_dispatch_failed(&mut self, message: impl Into<String>) {
        if let Some(pending) = self.pending.take() {
            if pending == Pending::Preparing {
                self.preparing_source = None;
            }
            self.error = Some(message.into());
            self.notice = None;
        }
    }

    pub fn handle_response(&mut self, method: &str, response: &Response) -> Option<Action> {
        match (method, self.pending) {
            (METHOD_PICK_FILE, Some(Pending::PickingFile)) => {
                self.pending = None;
                if let Some(message) = response_error(response) {
                    self.error = Some(message);
                    self.notice = None;
                    return None;
                }
                let result = response.result.as_ref()?.as_object();
                let cancelled = result
                    .and_then(|item| item.get("cancelled"))
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                if cancelled {
                    self.error = None;
                    self.notice = Some("已取消选择素材".to_string());
                    return None;
                }
                let selected = result
                    .and_then(|item| item.get("paths"))
                    .and_then(Value::as_array)
                    .and_then(|items| {
                        items
                            .iter()
                            .filter_map(Value::as_str)
                            .find(|path| !path.is_empty())
                    });
                let Some(selected) = selected else {
                    self.error = Some("文件对话框没有返回可用路径".to_string());
                    self.notice = None;
                    return None;
                };
                self.source = selected.to_string();
                self.begin_prepare()
            }
            (METHOD_PREPARE, Some(Pending::Preparing)) => {
                self.pending = None;
                let requested_source = self.preparing_source.take();
                if let Some(message) = response_error(response) {
                    self.prepared = None;
                    self.prepared_source = None;
                    self.error = Some(message);
                    self.notice = None;
                    return None;
                }
                let Some(result) = response.result.as_ref() else {
                    self.prepared = None;
                    self.prepared_source = None;
                    self.error = Some("素材分析成功，但后台没有返回结果".to_string());
                    self.notice = None;
                    return None;
                };
                match PreparedInfo::from_value(result) {
                    Ok(info)
                        if requested_source.as_deref() == Some(normalized_source(&self.source)) =>
                    {
                        self.prepared = Some(info);
                        self.prepared_source = requested_source;
                        self.error = None;
                        self.notice = Some("素材检查完成，尚未启动处理任务".to_string());
                    }
                    Ok(_) => {
                        self.prepared = None;
                        self.prepared_source = None;
                        self.error = None;
                        self.notice = Some("素材路径已修改，请重新准备素材".to_string());
                    }
                    Err(message) => {
                        self.prepared = None;
                        self.prepared_source = None;
                        self.error = Some(format!("无法读取素材信息: {message}"));
                        self.notice = None;
                    }
                }
                None
            }
            _ => None,
        }
    }

    fn pick_action(&mut self) -> Action {
        self.pending = Some(Pending::PickingFile);
        self.preparing_source = None;
        self.error = None;
        self.notice = None;
        Action::RawRequest {
            method: METHOD_PICK_FILE.to_string(),
            params: build_pick_file_params(),
        }
    }

    fn begin_prepare(&mut self) -> Option<Action> {
        match build_prepare_params(&self.source) {
            Ok(params) => {
                self.pending = Some(Pending::Preparing);
                self.preparing_source = Some(normalized_source(&self.source).to_string());
                self.prepared = None;
                self.prepared_source = None;
                self.error = None;
                self.notice = None;
                Some(Action::RawRequest {
                    method: METHOD_PREPARE.to_string(),
                    params,
                })
            }
            Err(message) => {
                self.pending = None;
                self.preparing_source = None;
                self.error = Some(message);
                self.notice = None;
                None
            }
        }
    }

    pub fn draw(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
    ) -> Option<String> {
        let config_ready =
            app_state.is_some_and(|state| state.is_ready() && !state.config.is_empty());
        let pending = self.pending;
        let busy = app_state.is_some_and(|state| state.state.busy);
        let workflow_mode = config_string(app_state, "workflow_mode", "review");
        let mut start_source = None;
        let ready_source = if self.prepared_ready() && pending.is_none() && !busy {
            self.prepared.as_ref().map(|info| info.source.clone())
        } else {
            None
        };

        ui.heading("导入素材");
        ui.space(4.0);

        ui.card(|ui| {
            ui.subheading(if self.prepared_ready() {
                "已选择素材"
            } else {
                "选择文件"
            });
            if ui
                .text_edit(&mut self.source, "例如 C:\\Videos\\demo.mp4 或 https://...")
                .changed
            {
                self.prepared = None;
                self.prepared_source = None;
                self.notice = None;
            }
            ui.space(2.0);
            let (pick_clicked, prepare_clicked, start_clicked) = ui.horizontal(|ui| {
                let pick = ui.button(match pending {
                    Some(Pending::PickingFile) => "正在选择...",
                    _ => "选择文件",
                });
                let prepare = ui.button(match pending {
                    Some(Pending::Preparing) => "正在检查...",
                    _ => "准备素材",
                });
                let start = ui.enabled_button(
                    start_button_label(&workflow_mode),
                    ready_source.is_some(),
                    true,
                );
                (pick.clicked(), prepare.clicked(), start.clicked())
            });
            if pending.is_none() && pick_clicked {
                actions.push(self.pick_action());
            } else if pending.is_none() && prepare_clicked {
                if let Some(action) = self.begin_prepare() {
                    actions.push(action);
                }
            } else if start_clicked {
                start_source = ready_source.clone();
            }
        });

        if let Some(pending) = self.pending {
            ui.space(3.0);
            ui.card(|ui| match pending {
                Pending::PickingFile => {
                    ui.subheading("正在选择素材");
                    ui.secondary("请在文件对话框中选择一个音视频文件，取消后会返回当前页面。");
                }
                Pending::Preparing => {
                    ui.subheading("正在检查素材");
                    ui.secondary("正在读取媒体信息并计算预计输出，不会开始转录或合成。");
                }
            });
        }

        if let Some(notice) = &self.notice {
            ui.space(2.0);
            ui.secondary(notice);
        }
        if let Some(error) = &self.error {
            ui.space(3.0);
            ui.card(|ui| {
                ui.subheading("需要处理");
                ui.label(error);
            });
        }

        ui.space(4.0);
        draw_options_card(ui, app_state, self.prepared.as_ref(), config_ready, actions);

        if let Some(info) = &self.prepared {
            ui.space(4.0);
            draw_prepared(ui, info);
        }

        start_source
    }
}

fn start_button_label(workflow_mode: &str) -> &'static str {
    if workflow_mode == "auto" {
        "开始处理"
    } else {
        "开始转录"
    }
}

fn normalized_source(source: &str) -> &str {
    source.trim().trim_matches('"').trim()
}

#[derive(Clone, Copy)]
struct ChoiceSpec {
    values: &'static [&'static str],
    labels: &'static [&'static str],
}

const WORKFLOW_MODE: ChoiceSpec = ChoiceSpec {
    values: &["review", "auto"],
    labels: &["逐步确认", "自动完成"],
};

const OUTPUT_MODE: ChoiceSpec = ChoiceSpec {
    values: &["true", "false"],
    labels: &["字幕视频", "仅字幕文件"],
};

const TRANSCRIBE_MODEL: ChoiceSpec = ChoiceSpec {
    values: &[
        "B 接口",
        "J 接口",
        "Whisper [API] ✨",
        "FasterWhisper ✨",
        "WhisperCpp",
    ],
    labels: &[
        "Bcut 接口",
        "CapCut 接口",
        "Whisper API",
        "FasterWhisper",
        "WhisperCpp",
    ],
};

const TARGET_LANGUAGE: ChoiceSpec = ChoiceSpec {
    values: &[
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
        "印尼语",
        "马来语",
        "菲律宾语",
        "法语",
        "德语",
        "西班牙语",
        "俄语",
        "葡萄牙语",
        "意大利语",
    ],
    labels: &[
        "简体中文",
        "繁体中文",
        "英语",
        "英语（美国）",
        "英语（英国）",
        "日本語",
        "韩语",
        "粤语",
        "泰语",
        "越南语",
        "印尼语",
        "马来语",
        "菲律宾语",
        "法语",
        "德语",
        "西班牙语",
        "俄语",
        "葡萄牙语",
        "意大利语",
    ],
};

fn draw_options_card(
    ui: &mut UiKit,
    app_state: Option<&AppState>,
    prepared: Option<&PreparedInfo>,
    config_ready: bool,
    actions: &mut Vec<Action>,
) {
    let workflow_mode = config_string(app_state, "workflow_mode", "review");
    let need_video = config_bool(app_state, "need_video", true);
    let transcribe_model = config_string(app_state, "transcribe_model", "B 接口");
    let need_optimize = config_bool(app_state, "need_optimize", false);
    let need_split = config_bool(app_state, "need_split", false);
    let need_translate = config_bool(app_state, "need_translate", false);
    let target_language = config_string(app_state, "target_language", "简体中文");
    let audio_only = prepared.is_some_and(|info| info.is_audio);

    ui.card(|ui| {
        ui.subheading("处理选项");
        if !config_ready {
            ui.caption("配置读取中；连接完成后这里会显示当前设置。");
        }
        ui.horizontal(|ui| {
            ui.label("处理方式");
            draw_string_combo(
                ui,
                "workflow_mode",
                WORKFLOW_MODE,
                &workflow_mode,
                "review",
                180.0,
                config_ready,
                actions,
            );
            ui.label("最终输出");
            if audio_only {
                ui.secondary("仅字幕文件");
            } else {
                draw_bool_combo(
                    ui,
                    "need_video",
                    OUTPUT_MODE,
                    need_video,
                    170.0,
                    config_ready,
                    actions,
                );
            }
        });
        ui.horizontal(|ui| {
            ui.label("识别引擎");
            draw_string_combo(
                ui,
                "transcribe_model",
                TRANSCRIBE_MODEL,
                &transcribe_model,
                "B 接口",
                210.0,
                config_ready,
                actions,
            );
        });
        if audio_only {
            ui.caption("音频素材仅生成字幕文件，不合成视频。");
        }

        ui.space(2.0);
        ui.separator();
        ui.space(2.0);
        ui.label("字幕处理");
        ui.horizontal(|ui| {
            draw_bool_toggle(
                ui,
                "need_optimize",
                need_optimize,
                "校正",
                config_ready,
                actions,
            );
            draw_bool_toggle(
                ui,
                "need_split",
                need_split,
                "自动断句",
                config_ready,
                actions,
            );
            draw_bool_toggle(
                ui,
                "need_translate",
                need_translate,
                "翻译",
                config_ready,
                actions,
            );
        });
        ui.horizontal(|ui| {
            ui.label("译文语言");
            if need_translate {
                draw_string_combo(
                    ui,
                    "target_language",
                    TARGET_LANGUAGE,
                    &target_language,
                    "简体中文",
                    190.0,
                    config_ready,
                    actions,
                );
            } else {
                ui.secondary(&format!("{target_language}（开启翻译后可修改）"));
            }
        });
    });
}

fn draw_string_combo(
    ui: &mut UiKit,
    key: &str,
    spec: ChoiceSpec,
    current: &str,
    default: &str,
    width: f32,
    enabled: bool,
    actions: &mut Vec<Action>,
) {
    let (labels, values, mut selected) = build_choices(Some(current), default, spec);
    let refs = labels.iter().map(String::as_str).collect::<Vec<_>>();
    if ui.combo(&mut selected, &refs, width) && enabled {
        actions.push(config_string_action(key, &values[selected]));
    }
}

fn draw_bool_combo(
    ui: &mut UiKit,
    key: &str,
    spec: ChoiceSpec,
    current: bool,
    width: f32,
    enabled: bool,
    actions: &mut Vec<Action>,
) {
    let current = if current { "true" } else { "false" };
    let (labels, values, mut selected) = build_choices(Some(current), "true", spec);
    let refs = labels.iter().map(String::as_str).collect::<Vec<_>>();
    if ui.combo(&mut selected, &refs, width) && enabled {
        actions.push(config_bool_action(key, values[selected] == "true"));
    }
}

fn draw_bool_toggle(
    ui: &mut UiKit,
    key: &str,
    current: bool,
    label: &str,
    enabled: bool,
    actions: &mut Vec<Action>,
) {
    let mut value = current;
    if ui.toggle(&mut value, label).changed && enabled {
        actions.push(config_bool_action(key, value));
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
    let selected = values.iter().position(|value| value == current);
    if let Some(selected) = selected {
        return (labels, values, selected);
    }
    values.push(current.to_string());
    labels.push(format!("{current}（当前设置）"));
    let selected = values.len() - 1;
    (labels, values, selected)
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

fn draw_prepared(ui: &mut UiKit, info: &PreparedInfo) {
    ui.card(|ui| {
        let title = if info.ready {
            format!("素材已就绪 · {}", display_name(&info.source))
        } else {
            format!("尚未就绪 · {}", display_name(&info.source))
        };
        ui.subheading(&title);
        let kind = match info.kind.as_str() {
            "url" => "来源：在线视频链接",
            "file" if info.is_audio => "来源：本地音频",
            "file" => "来源：本地视频",
            _ => "来源：其他素材",
        };
        ui.secondary(kind);
        if info.kind == "file" {
            ui.secondary(if info.exists {
                "文件检查：已找到"
            } else {
                "文件检查：未找到"
            });
        }
        if let Some(reason) = &info.reason {
            ui.secondary(reason);
        }
        ui.monospace(&info.source);

        if let Some(media) = &info.media {
            ui.space(3.0);
            ui.separator();
            ui.subheading("媒体信息");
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
        } else if info.kind == "file" {
            ui.space(2.0);
            ui.secondary("未读取到媒体信息；预计输出仍由文件类型和当前配置计算。");
        }
    });

    ui.space(3.0);
    ui.card(|ui| {
        ui.subheading(&format!("结果与预计输出（{}）", info.outputs.len()));
        if info.outputs.is_empty() {
            ui.secondary(if info.kind == "url" {
                "视频下载并确定本地文件名后，会计算具体输出位置。"
            } else {
                "当前没有预计输出。"
            });
        } else {
            for output in &info.outputs {
                ui.horizontal(|ui| {
                    ui.label(&format!("{} ", output_kind_label(&output.kind)));
                    ui.monospace(&output.path);
                });
            }
        }
    });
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
    use crate::bridge::RequestId;
    use serde_json::json;

    #[test]
    fn choices_keep_unknown_current_value() {
        let (labels, values, selected) =
            build_choices(Some("custom-engine"), "review", TRANSCRIBE_MODEL);
        assert_eq!(values[selected], "custom-engine");
        assert_eq!(labels[selected], "custom-engine（当前设置）");
        assert_eq!(values.len(), TRANSCRIBE_MODEL.values.len() + 1);
    }

    #[test]
    fn known_and_empty_choices_select_expected_item() {
        let (_, values, selected) = build_choices(Some("auto"), "review", WORKFLOW_MODE);
        assert_eq!(values[selected], "auto");

        let (_, values, selected) = build_choices(Some(" "), "false", OUTPUT_MODE);
        assert_eq!(values[selected], "false");
    }

    #[test]
    fn config_actions_keep_value_types() {
        match config_bool_action("need_video", false) {
            Action::ConfigSet { values } => assert_eq!(values["need_video"], json!(false)),
            other => panic!("unexpected action: {other:?}"),
        }
        match config_string_action("workflow_mode", "auto") {
            Action::ConfigSet { values } => assert_eq!(values["workflow_mode"], json!("auto")),
            other => panic!("unexpected action: {other:?}"),
        }
    }

    #[test]
    fn start_button_label_matches_workflow_mode() {
        assert_eq!(start_button_label("review"), "开始转录");
        assert_eq!(start_button_label("auto"), "开始处理");
        assert_eq!(start_button_label("unknown"), "开始转录");
    }

    #[test]
    fn selected_file_automatically_starts_prepare() {
        let mut page = ImportPage::default();
        page.pending = Some(Pending::PickingFile);
        let response = Response::success(
            RequestId::new("1"),
            json!({"paths": ["C:\\media\\demo.mp4"], "cancelled": false}),
        );
        let follow_up = page.handle_response(METHOD_PICK_FILE, &response);
        assert_eq!(page.source, "C:\\media\\demo.mp4");
        match follow_up {
            Some(Action::RawRequest { method, params }) => {
                assert_eq!(method, METHOD_PREPARE);
                assert_eq!(params["source"], "C:\\media\\demo.mp4");
            }
            other => panic!("unexpected follow-up: {other:?}"),
        }
    }

    #[test]
    fn prepare_response_marks_ready_and_errors_are_readable() {
        let mut page = ImportPage::default();
        page.source = "C:\\media\\demo.mp4".to_string();
        page.pending = Some(Pending::Preparing);
        page.preparing_source = Some(page.source.clone());
        let response = Response::success(
            RequestId::new("2"),
            json!({
                "source": "C:\\media\\demo.mp4",
                "kind": "file",
                "exists": true,
                "outputs": [],
                "ready": true
            }),
        );
        page.handle_response(METHOD_PREPARE, &response);
        assert!(page.prepared_ready());
        assert!(page.error.is_none());

        page.pending = Some(Pending::Preparing);
        page.preparing_source = Some(page.source.clone());
        let response = Response::failure(
            Some(RequestId::new("3")),
            crate::bridge::BridgeError::new("FILE_NOT_FOUND", "文件不存在"),
        );
        page.handle_response(METHOD_PREPARE, &response);
        assert!(page.prepared.is_none());
        assert!(page.error.as_deref().unwrap().contains("FILE_NOT_FOUND"));
    }

    #[test]
    fn editing_source_after_prepare_disables_start_until_reprepared() {
        let mut page = ImportPage::default();
        page.source = "C:\\media\\old.mp4".to_string();
        let _ = page.begin_prepare();
        page.handle_response(
            METHOD_PREPARE,
            &Response::success(
                RequestId::new("4"),
                json!({
                    "source": "C:\\media\\old.mp4",
                    "kind": "file",
                    "exists": true,
                    "outputs": [],
                    "ready": true
                }),
            ),
        );
        assert!(page.prepared_ready());
        page.source = "C:\\media\\new.mp4".to_string();
        assert!(!page.prepared_ready());
    }

    #[test]
    fn late_prepare_response_does_not_restore_changed_source() {
        let mut page = ImportPage::default();
        page.source = "C:\\media\\old.mp4".to_string();
        let _ = page.begin_prepare();
        page.source = "C:\\media\\new.mp4".to_string();
        page.handle_response(
            METHOD_PREPARE,
            &Response::success(
                RequestId::new("5"),
                json!({
                    "source": "C:\\media\\old.mp4",
                    "kind": "file",
                    "exists": true,
                    "outputs": [],
                    "ready": true
                }),
            ),
        );
        assert!(page.prepared.is_none());
        assert!(!page.prepared_ready());
        assert!(page.notice.unwrap().contains("重新准备"));
    }
}

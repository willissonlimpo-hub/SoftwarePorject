use crate::app::Action;
use crate::bridge::Response;
use crate::ui_glass::kit::UiKit;
use serde_json::{json, Map, Value};

pub const METHOD_PICK_FILE: &str = "dialog.pick_file";
pub const METHOD_PREPARE: &str = "workflow.prepare";
const MEDIA_FILTERS: &str =
    "媒体文件 (*.mp4 *.mkv *.mov *.avi *.flv *.mp3 *.wav *.m4a *.flac);;所有文件 (*.*)";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Pending {
    PickingFile,
    Preparing,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AudioTrack {
    pub index: u32,
    pub title: Option<String>,
    pub language: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MediaInfo {
    pub duration_ms: Option<u64>,
    pub width: Option<u32>,
    pub height: Option<u32>,
    pub audio_tracks: Vec<AudioTrack>,
    pub thumbnail_path: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlannedOutput {
    pub kind: String,
    pub path: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PreparedInfo {
    pub source: String,
    pub kind: String,
    pub exists: bool,
    pub is_audio: bool,
    pub media: Option<MediaInfo>,
    pub outputs: Vec<PlannedOutput>,
    pub ready: bool,
    pub reason: Option<String>,
}

pub struct WorkflowPage {
    pub source: String,
    pub prepared: Option<PreparedInfo>,
    pub error: Option<String>,
    pub notice: Option<String>,
    pending: Option<Pending>,
}

impl Default for WorkflowPage {
    fn default() -> Self {
        Self {
            source: String::new(),
            prepared: None,
            error: None,
            notice: None,
            pending: None,
        }
    }
}

pub fn build_pick_file_params() -> Value {
    json!({
        "title": "选择媒体素材",
        "filters": MEDIA_FILTERS,
        "multiple": false,
        "save": false
    })
}

pub fn build_prepare_params(source: &str) -> Result<Value, String> {
    let source = source.trim();
    if source.is_empty() {
        return Err("请先选择素材，或输入本地文件路径 / 视频链接".to_string());
    }
    Ok(json!({ "source": source }))
}

pub fn format_duration(duration_ms: u64) -> String {
    let total_seconds = duration_ms / 1_000;
    let hours = total_seconds / 3_600;
    let minutes = (total_seconds % 3_600) / 60;
    let seconds = total_seconds % 60;
    if hours > 0 {
        format!("{hours:02}:{minutes:02}:{seconds:02}")
    } else {
        format!("{minutes:02}:{seconds:02}")
    }
}

pub fn output_kind_label(kind: &str) -> &'static str {
    match kind {
        "video" => "视频",
        "subtitle" => "字幕",
        "transcript" => "转写文本",
        _ => "其他文件",
    }
}

impl PreparedInfo {
    pub fn from_value(value: &Value) -> Result<Self, String> {
        let obj = value
            .as_object()
            .ok_or_else(|| "workflow.prepare 返回值不是对象".to_string())?;
        let source = required_string(obj, "source")?;
        let kind = required_string(obj, "kind")?;
        let outputs = obj
            .get("outputs")
            .and_then(Value::as_array)
            .map(|items| {
                items
                    .iter()
                    .filter_map(Value::as_object)
                    .filter_map(|item| {
                        let kind = item.get("kind")?.as_str()?.trim();
                        let path = item.get("path")?.as_str()?.trim();
                        if kind.is_empty() || path.is_empty() {
                            return None;
                        }
                        Some(PlannedOutput {
                            kind: kind.to_string(),
                            path: path.to_string(),
                        })
                    })
                    .collect()
            })
            .unwrap_or_default();
        let reason = obj
            .get("reason")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|text| !text.is_empty())
            .map(str::to_string);

        Ok(Self {
            source,
            kind,
            exists: obj.get("exists").and_then(Value::as_bool).unwrap_or(false),
            is_audio: obj
                .get("is_audio")
                .and_then(Value::as_bool)
                .unwrap_or(false),
            media: obj
                .get("media")
                .and_then(Value::as_object)
                .map(parse_media_info),
            outputs,
            ready: obj.get("ready").and_then(Value::as_bool).unwrap_or(false),
            reason,
        })
    }
}

impl WorkflowPage {
    pub fn is_picking(&self) -> bool {
        self.pending == Some(Pending::PickingFile)
    }

    pub fn is_preparing(&self) -> bool {
        self.pending == Some(Pending::Preparing)
    }

    pub fn is_pending(&self) -> bool {
        self.pending.is_some()
    }

    /// Marks a locally failed dispatch, for example when the bridge is already closed.
    pub fn mark_dispatch_failed(&mut self, message: impl Into<String>) {
        if self.pending.is_some() {
            self.pending = None;
            self.error = Some(message.into());
            self.notice = None;
        }
    }

    /// Consumes a response only when this page is waiting for that response.
    ///
    /// A successful file selection returns a follow-up `workflow.prepare` action.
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
                            .find(|p| !p.is_empty())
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
                if let Some(message) = response_error(response) {
                    self.prepared = None;
                    self.error = Some(message);
                    self.notice = None;
                    return None;
                }
                let Some(result) = response.result.as_ref() else {
                    self.prepared = None;
                    self.error = Some("workflow.prepare 成功响应缺少 result".to_string());
                    self.notice = None;
                    return None;
                };
                match PreparedInfo::from_value(result) {
                    Ok(info) => {
                        self.prepared = Some(info);
                        self.error = None;
                        self.notice = Some("素材分析完成，尚未启动任何处理任务".to_string());
                    }
                    Err(message) => {
                        self.prepared = None;
                        self.error = Some(format!("无法读取准备结果: {message}"));
                        self.notice = None;
                    }
                }
                None
            }
            _ => None,
        }
    }

    fn begin_prepare(&mut self) -> Option<Action> {
        match build_prepare_params(&self.source) {
            Ok(params) => {
                self.pending = Some(Pending::Preparing);
                self.prepared = None;
                self.error = None;
                self.notice = None;
                Some(Action::RawRequest {
                    method: METHOD_PREPARE.to_string(),
                    params,
                })
            }
            Err(message) => {
                self.pending = None;
                self.error = Some(message);
                self.notice = None;
                None
            }
        }
    }

    pub fn draw(&mut self, ui: &mut UiKit, actions: &mut Vec<Action>) {
        ui.heading("准备素材");
        ui.secondary(
            "选择本地媒体或填写视频链接，先确认文件信息与预计输出位置。这里只做准备，不会开始转录、翻译或合成。",
        );
        ui.space(4.0);

        let pending = self.is_pending();
        ui.card(|ui| {
            ui.subheading("素材来源");
            ui.label("本地文件路径或 http(s) 视频链接");
            ui.text_edit(&mut self.source, "C:\\media\\demo.mp4 或 https://...");
            ui.space(2.0);
            let (pick_clicked, prepare_clicked) = ui.horizontal(|ui| {
                let pick = ui.button(if self.is_picking() {
                    "正在选择..."
                } else {
                    "选择本地素材"
                });
                let prepare = ui.prominent_button(if self.is_preparing() {
                    "正在分析..."
                } else {
                    "准备素材"
                });
                (pick.clicked(), prepare.clicked())
            });

            if !pending && pick_clicked {
                self.pending = Some(Pending::PickingFile);
                self.error = None;
                self.notice = None;
                actions.push(Action::RawRequest {
                    method: METHOD_PICK_FILE.to_string(),
                    params: build_pick_file_params(),
                });
            } else if !pending && prepare_clicked {
                if let Some(action) = self.begin_prepare() {
                    actions.push(action);
                }
            }
        });

        if let Some(pending) = self.pending {
            ui.space(4.0);
            ui.card(|ui| match pending {
                Pending::PickingFile => {
                    ui.subheading("正在选择素材");
                    ui.secondary("请在 Qt 文件对话框中选择一个媒体文件；取消后会回到这里。");
                }
                Pending::Preparing => {
                    ui.subheading("正在分析素材");
                    ui.secondary("正在检查文件并计算预计输出，不会启动转录或合成。");
                }
            });
        }

        if let Some(notice) = &self.notice {
            ui.space(2.0);
            ui.secondary(notice);
        }
        if let Some(error) = &self.error {
            ui.space(2.0);
            ui.card(|ui| {
                ui.subheading("需要处理");
                ui.label(error);
            });
        }

        if let Some(info) = &self.prepared {
            ui.space(4.0);
            draw_prepared(ui, info);
        } else if !pending && self.error.is_none() {
            ui.space(4.0);
            ui.card(|ui| {
                ui.subheading("等待准备素材");
                ui.secondary("选择本地媒体，或粘贴路径 / 链接后点击“准备素材”。");
            });
        }

        ui.space(4.0);
        ui.card(|ui| {
            ui.subheading("当前范围");
            ui.secondary("本页只完成“选择素材 → 检查信息 → 查看预计输出”。开始转录、字幕编辑与合成导出会在后续页面接入。");
        });
    }
}

fn draw_prepared(ui: &mut UiKit, info: &PreparedInfo) {
    ui.card(|ui| {
        let title = if info.ready {
            format!("已准备好 · {}", display_name(&info.source))
        } else {
            format!("尚未就绪 · {}", display_name(&info.source))
        };
        ui.subheading(&title);

        let mut facts = Vec::new();
        facts.push(match info.kind.as_str() {
            "url" => "来源: 在线视频链接",
            "file" if info.is_audio => "来源: 本地音频",
            "file" => "来源: 本地视频",
            _ => "来源: 其他素材",
        });
        if info.kind == "file" {
            facts.push(if info.exists {
                "文件检查: 已找到"
            } else {
                "文件检查: 未找到"
            });
        }
        if let Some(reason) = &info.reason {
            facts.push(reason.as_str());
        }
        for fact in facts {
            ui.secondary(fact);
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
            ui.label(&format!("时长: {duration}"));
            let resolution = match (media.width, media.height) {
                (Some(width), Some(height)) if width > 0 && height > 0 => {
                    format!("{width} × {height}")
                }
                _ => "未知或纯音频".to_string(),
            };
            ui.label(&format!("分辨率: {resolution}"));
            ui.label(&format!("音频轨道: {} 条", media.audio_tracks.len()));
            for track in &media.audio_tracks {
                let mut details = vec![format!("#{}", track.index)];
                if let Some(title) = &track.title {
                    details.push(title.clone());
                }
                if let Some(language) = &track.language {
                    details.push(language.clone());
                }
                ui.secondary(&format!("轨道 {}", details.join(" · ")));
            }
        } else if info.kind == "file" {
            ui.space(3.0);
            ui.secondary("未读取到媒体信息；预计输出仍由文件类型和当前配置计算。");
        }
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading(&format!("预计输出（{}）", info.outputs.len()));
        if info.outputs.is_empty() {
            ui.secondary(if info.kind == "url" {
                "在线链接会在下载并确定本地文件后计算输出路径。"
            } else {
                "当前没有预计输出。"
            });
        } else {
            for (index, output) in info.outputs.iter().enumerate() {
                if index > 0 {
                    ui.space(2.0);
                }
                ui.label(&format!(
                    "{} · {}",
                    output_kind_label(&output.kind),
                    output.kind
                ));
                ui.monospace(&output.path);
            }
        }
    });
}

fn parse_media_info(obj: &Map<String, Value>) -> MediaInfo {
    let audio_tracks = obj
        .get("audio_tracks")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(Value::as_object)
                .map(|track| AudioTrack {
                    index: track
                        .get("index")
                        .and_then(Value::as_u64)
                        .and_then(|index| u32::try_from(index).ok())
                        .unwrap_or(0),
                    title: non_empty_string(track, "title"),
                    language: non_empty_string(track, "language"),
                })
                .collect()
        })
        .unwrap_or_default();
    MediaInfo {
        duration_ms: obj.get("duration_ms").and_then(Value::as_u64),
        width: obj
            .get("width")
            .and_then(Value::as_u64)
            .and_then(|value| u32::try_from(value).ok()),
        height: obj
            .get("height")
            .and_then(Value::as_u64)
            .and_then(|value| u32::try_from(value).ok()),
        audio_tracks,
        thumbnail_path: non_empty_string(obj, "thumbnail_path"),
    }
}

fn required_string(obj: &Map<String, Value>, key: &str) -> Result<String, String> {
    non_empty_string(obj, key).ok_or_else(|| format!("缺少字符串字段 `{key}`"))
}

fn non_empty_string(obj: &Map<String, Value>, key: &str) -> Option<String> {
    obj.get(key)
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|value| !value.is_empty())
        .map(str::to_string)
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

    fn success(result: Value) -> Response {
        Response::success(RequestId::new("test"), result)
    }

    fn failure(code: &str, message: &str) -> Response {
        Response::failure(
            Some(RequestId::new("test")),
            crate::bridge::BridgeError::new(code, message),
        )
    }

    #[test]
    fn prepare_params_trim_and_require_source() {
        let error = build_prepare_params("  ").unwrap_err();
        assert!(error.contains("选择素材"));
        assert_eq!(
            build_prepare_params("  C:\\media\\demo.mp4  ").unwrap(),
            json!({"source": "C:\\media\\demo.mp4"})
        );
    }

    #[test]
    fn formats_duration_for_short_and_long_media() {
        assert_eq!(format_duration(0), "00:00");
        assert_eq!(format_duration(124_999), "02:04");
        assert_eq!(format_duration(3_723_000), "01:02:03");
    }

    #[test]
    fn parses_complete_file_result() {
        let result = json!({
            "source": "C:\\media\\demo.mp4",
            "kind": "file",
            "exists": true,
            "is_audio": false,
            "media": {
                "duration_ms": 124000,
                "width": 1920,
                "height": 1080,
                "audio_tracks": [
                    {"index": 0, "title": "默认", "language": "zh"}
                ],
                "thumbnail_path": "C:\\cache\\thumb.jpg"
            },
            "outputs": [
                {"kind": "subtitle", "path": "C:\\out\\demo.ass"},
                {"kind": "transcript", "path": "C:\\out\\demo.srt"}
            ],
            "ready": true
        });

        let info = PreparedInfo::from_value(&result).unwrap();
        assert_eq!(info.kind, "file");
        assert!(info.exists);
        assert!(info.ready);
        let media = info.media.unwrap();
        assert_eq!(media.duration_ms, Some(124_000));
        assert_eq!((media.width, media.height), (Some(1920), Some(1080)));
        assert_eq!(media.audio_tracks[0].title.as_deref(), Some("默认"));
        assert_eq!(info.outputs.len(), 2);
    }

    #[test]
    fn parses_url_without_media_or_outputs() {
        let info = PreparedInfo::from_value(&json!({
            "source": "https://example.test/video",
            "kind": "url",
            "exists": false,
            "outputs": [],
            "ready": true
        }))
        .unwrap();
        assert_eq!(info.kind, "url");
        assert!(info.media.is_none());
        assert!(info.outputs.is_empty());
        assert!(info.ready);
    }

    #[test]
    fn tolerates_missing_optional_fields_but_rejects_bad_required_fields() {
        let info = PreparedInfo::from_value(&json!({
            "source": "C:\\media\\audio.wav",
            "kind": "file",
            "is_audio": true
        }))
        .unwrap();
        assert!(info.is_audio);
        assert!(!info.ready);
        assert!(info.media.is_none());
        assert!(info.outputs.is_empty());

        assert!(PreparedInfo::from_value(&json!({"kind": "file"})).is_err());
        assert!(PreparedInfo::from_value(&json!({"source": "x"})).is_err());
        assert!(PreparedInfo::from_value(&json!([])).is_err());
    }

    #[test]
    fn picker_selection_automatically_prepares_and_cancel_is_benign() {
        let mut page = WorkflowPage::default();
        page.pending = Some(Pending::PickingFile);
        let follow_up = page.handle_response(
            METHOD_PICK_FILE,
            &success(json!({
                "paths": [" C:\\media\\demo.mp4 "],
                "cancelled": false
            })),
        );
        assert_eq!(page.source, " C:\\media\\demo.mp4 ");
        assert!(page.is_preparing());
        match follow_up {
            Some(Action::RawRequest { method, params }) => {
                assert_eq!(method, METHOD_PREPARE);
                assert_eq!(params["source"], "C:\\media\\demo.mp4");
            }
            other => panic!("unexpected follow-up: {other:?}"),
        }

        let mut cancelled = WorkflowPage::default();
        cancelled.pending = Some(Pending::PickingFile);
        assert!(cancelled
            .handle_response(
                METHOD_PICK_FILE,
                &success(json!({"paths": [], "cancelled": true})),
            )
            .is_none());
        assert!(!cancelled.is_pending());
        assert!(cancelled.error.is_none());
        assert!(cancelled.notice.as_deref().unwrap().contains("取消"));
    }

    #[test]
    fn prepare_response_updates_state_and_errors_are_readable() {
        let mut page = WorkflowPage::default();
        page.pending = Some(Pending::Preparing);
        page.handle_response(
            METHOD_PREPARE,
            &success(json!({
                "source": "C:\\media\\demo.mp4",
                "kind": "file",
                "exists": true,
                "outputs": [],
                "ready": true
            })),
        );
        assert!(!page.is_pending());
        assert_eq!(
            page.prepared.as_ref().unwrap().source,
            "C:\\media\\demo.mp4"
        );
        assert!(page.error.is_none());

        page.pending = Some(Pending::Preparing);
        page.handle_response(METHOD_PREPARE, &failure("FILE_NOT_FOUND", "文件不存在"));
        assert!(page.prepared.is_none());
        assert!(page.error.as_deref().unwrap().contains("FILE_NOT_FOUND"));
    }

    #[test]
    fn responses_for_other_pages_do_not_change_state() {
        let mut page = WorkflowPage::default();
        assert!(page
            .handle_response(
                METHOD_PREPARE,
                &success(json!({"source": "unexpected", "kind": "file"}))
            )
            .is_none());
        assert!(page.prepared.is_none());
        assert!(!page.is_pending());
    }

    #[test]
    fn extracts_windows_and_url_display_names() {
        assert_eq!(display_name("C:\\media\\demo.mp4"), "demo.mp4");
        assert_eq!(
            display_name("https://example.test/a/b/video.mp4"),
            "video.mp4"
        );
        assert_eq!(display_name("C:\\"), "C:");
    }
}

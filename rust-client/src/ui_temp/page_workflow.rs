use crate::app::Action;
use crate::ui_temp::kit::{self, UiKit};
use crate::ui_temp::state::{dispatch_params, insert_trimmed, LogEntry};
use serde_json::{json, Map, Value};

pub struct WorkflowView {
    pub source: String,
    pub path: String,
    pub video_path: String,
    pub subtitle_path: String,
    pub audio_track_index: String,
    pub task_id: String,
    pub last_sent: Option<String>,
    pub last_error: Option<String>,
}

impl Default for WorkflowView {
    fn default() -> Self {
        Self {
            source: String::new(),
            path: String::new(),
            video_path: String::new(),
            subtitle_path: String::new(),
            audio_track_index: String::new(),
            task_id: String::new(),
            last_sent: None,
            last_error: None,
        }
    }
}

pub fn build_prepare_params(source: &str) -> Result<Value, String> {
    let source = source.trim();
    if source.is_empty() {
        return Err("source 不能为空".to_string());
    }
    Ok(json!({ "source": source }))
}

pub fn build_start_params(source: &str, audio_track_index: &str) -> Result<Value, String> {
    let mut params = Map::new();
    insert_trimmed(&mut params, "source", source);
    let index_text = audio_track_index.trim();
    if !index_text.is_empty() {
        let index: i64 = index_text
            .parse()
            .map_err(|_| format!("audio_track_index 必须是整数: {index_text}"))?;
        params.insert("audio_track_index".to_string(), json!(index));
    }
    Ok(Value::Object(params))
}

pub fn build_start_subtitle_params(path: &str, video_path: &str) -> Value {
    let mut params = Map::new();
    insert_trimmed(&mut params, "path", path);
    insert_trimmed(&mut params, "video_path", video_path);
    Value::Object(params)
}

pub fn build_start_synthesis_params(video_path: &str, subtitle_path: &str) -> Value {
    let mut params = Map::new();
    insert_trimmed(&mut params, "video_path", video_path);
    insert_trimmed(&mut params, "subtitle_path", subtitle_path);
    Value::Object(params)
}

pub fn build_cancel_params(task_id: &str) -> Value {
    let mut params = Map::new();
    insert_trimmed(&mut params, "task_id", task_id);
    Value::Object(params)
}

pub fn draw(
    ui: &mut UiKit,
    view: &mut WorkflowView,
    logs: &[LogEntry],
    last_response: Option<&LogEntry>,
    last_event: Option<&LogEntry>,
    actions: &mut Vec<Action>,
) {
    ui.scroll("workflow_page_scroll", 620.0, |ui| {
        ui.heading("主工作流");
        ui.secondary(
            "快速发送 workflow.* 命令；参数为空的可选项会被省略，结果在下方最近响应/事件与日志中查看。",
        );

        ui.label("source（本地绝对路径或 http(s) URL）");
        ui.text_edit(&mut view.source, "C:\\media\\demo.mp4");
        ui.label("path（字幕路径，start_subtitle 可选）");
        ui.text_edit(&mut view.path, "C:\\media\\subtitle.srt");
        ui.label("video_path（start_subtitle / start_synthesis 可选）");
        ui.text_edit(&mut view.video_path, "C:\\media\\demo.mp4");
        ui.label("subtitle_path（start_synthesis 可选）");
        ui.text_edit(&mut view.subtitle_path, "C:\\media\\subtitle.srt");
        ui.label("audio_track_index（start 可选整数）");
        ui.text_edit(&mut view.audio_track_index, "0");
        ui.label("task_id（cancel 可选）");
        ui.text_edit(&mut view.task_id, "留空取消当前任务");

        let mut requests: Vec<(&str, Result<Value, String>)> = Vec::new();
        ui.horizontal(|ui| {
            if ui.prominent_button("prepare").clicked() {
                requests.push(("workflow.prepare", build_prepare_params(&view.source)));
            }
            if ui.button("start").clicked() {
                requests.push((
                    "workflow.start",
                    build_start_params(&view.source, &view.audio_track_index),
                ));
            }
        });
        ui.horizontal(|ui| {
            if ui.button("start_subtitle").clicked() {
                requests.push((
                    "workflow.start_subtitle",
                    Ok(build_start_subtitle_params(&view.path, &view.video_path)),
                ));
            }
            if ui.button("start_synthesis").clicked() {
                requests.push((
                    "workflow.start_synthesis",
                    Ok(build_start_synthesis_params(
                        &view.video_path,
                        &view.subtitle_path,
                    )),
                ));
            }
            if ui.button("cancel").clicked() {
                requests.push(("workflow.cancel", Ok(build_cancel_params(&view.task_id))));
            }
        });
        for (method, params) in requests {
            dispatch_params(
                method,
                params,
                actions,
                &mut view.last_sent,
                &mut view.last_error,
            );
        }

        if let Some(sent) = &view.last_sent {
            ui.label(&format!("最近发送: {sent}"));
        }
        if let Some(err) = &view.last_error {
            ui.label(&format!("本地错误: {err}"));
        }

        ui.separator();
        ui.heading("最近响应 / 事件");
        match last_response {
            Some(entry) => {
                ui.secondary(&format!("响应: {}", entry.label));
                ui.monospace(&entry.json);
            }
            None => ui.secondary("尚未收到响应"),
        }
        match last_event {
            Some(entry) => {
                ui.secondary(&format!("事件: {}", entry.label));
                ui.monospace(&entry.json);
            }
            None => ui.secondary("尚未收到事件"),
        }

        kit::draw_log_tail(ui, logs, "workflow_log_scroll", 220.0, 12);
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn prepare_requires_source() {
        assert!(build_prepare_params("  ").unwrap_err().contains("source"));
        assert_eq!(
            build_prepare_params(" C:\\media\\a.mp4 ").unwrap(),
            json!({"source": "C:\\media\\a.mp4"})
        );
    }

    #[test]
    fn start_params_include_optional_track_index() {
        assert_eq!(build_start_params("", "").unwrap(), json!({}));
        assert_eq!(
            build_start_params("C:\\media\\a.mp4", " 2 ").unwrap(),
            json!({"source": "C:\\media\\a.mp4", "audio_track_index": 2})
        );
        assert!(build_start_params("", "abc").unwrap_err().contains("整数"));
    }

    #[test]
    fn workflow_params_omit_empty_optionals() {
        assert_eq!(build_start_subtitle_params("", " "), json!({}));
        assert_eq!(
            build_start_subtitle_params(" C:\\sub.srt ", "C:\\v.mp4"),
            json!({"path": "C:\\sub.srt", "video_path": "C:\\v.mp4"})
        );
        assert_eq!(
            build_start_synthesis_params("C:\\v.mp4", ""),
            json!({"video_path": "C:\\v.mp4"})
        );
        assert_eq!(build_cancel_params(""), json!({}));
        assert_eq!(build_cancel_params(" t1 "), json!({"task_id": "t1"}));
    }
}

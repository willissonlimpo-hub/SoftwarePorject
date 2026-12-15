use crate::app::Action;
use crate::ui_temp::kit::{self, UiKit};
use crate::ui_temp::state::{dispatch_params, insert_trimmed, parse_params_json, LogEntry};
use serde_json::{Map, Value};

pub struct SubtitleVideoView {
    pub load_path: String,
    pub save_path: String,
    pub save_format: String,
    pub update_params: String,
    pub merge_params: String,
    pub delete_params: String,
    pub retranslate_params: String,
    pub video_open_params: String,
    pub play_segment_params: String,
    pub video_control_params: String,
    pub video_close_params: String,
    pub last_sent: Option<String>,
    pub last_error: Option<String>,
}

impl Default for SubtitleVideoView {
    fn default() -> Self {
        Self {
            load_path: String::new(),
            save_path: String::new(),
            save_format: String::new(),
            update_params: r#"{"segments":[{"id":"1","translated":"示例译文"}]}"#.to_string(),
            merge_params: r#"{"ids":["1","2"]}"#.to_string(),
            delete_params: r#"{"ids":["1"]}"#.to_string(),
            retranslate_params: r#"{"ids":["1"]}"#.to_string(),
            video_open_params: r#"{"autoplay":true}"#.to_string(),
            play_segment_params: r#"{"start_ms":0,"end_ms":2000}"#.to_string(),
            video_control_params: r#"{"action":"play"}"#.to_string(),
            video_close_params: "{}".to_string(),
            last_sent: None,
            last_error: None,
        }
    }
}

pub fn build_subtitle_load_params(path: &str) -> Result<Value, String> {
    let path = path.trim();
    if path.is_empty() {
        return Err("path 不能为空".to_string());
    }
    Ok(serde_json::json!({ "path": path }))
}

pub fn build_subtitle_save_params(path: &str, format: &str) -> Result<Value, String> {
    let path = path.trim();
    if path.is_empty() {
        return Err("path 不能为空".to_string());
    }
    let mut params = Map::new();
    params.insert("path".to_string(), serde_json::json!(path));
    insert_trimmed(&mut params, "format", format);
    Ok(Value::Object(params))
}

pub fn draw(
    ui: &mut UiKit,
    view: &mut SubtitleVideoView,
    logs: &[LogEntry],
    actions: &mut Vec<Action>,
) {
    ui.scroll("subtitle_video_page_scroll", 620.0, |ui| {
        ui.heading("字幕与视频");
        ui.secondary("字幕编辑/处理与 Qt 视频窗口命令；复杂参数直接编辑预填 JSON 对象。");

        ui.heading("字幕");
        ui.label("path（subtitle.load 必填）");
        ui.text_edit(&mut view.load_path, "C:\\media\\demo.srt");

        let mut requests: Vec<(&str, Result<Value, String>)> = Vec::new();
        ui.horizontal(|ui| {
            if ui.prominent_button("subtitle.load").clicked() {
                requests.push(("subtitle.load", build_subtitle_load_params(&view.load_path)));
            }
            if ui.button("subtitle.get").clicked() {
                requests.push(("subtitle.get", Ok(serde_json::json!({}))));
            }
            if ui.button("subtitle.process").clicked() {
                requests.push(("subtitle.process", Ok(serde_json::json!({}))));
            }
            if ui.button("subtitle.cancel").clicked() {
                requests.push(("subtitle.cancel", Ok(serde_json::json!({}))));
            }
        });

        ui.label("subtitle.update params (JSON)");
        ui.text_edit_multiline(&mut view.update_params, "{}", 3);
        if ui.button("发送 subtitle.update").clicked() {
            requests.push(("subtitle.update", parse_params_json(&view.update_params)));
        }

        ui.label("subtitle.merge params (JSON)");
        ui.text_edit_multiline(&mut view.merge_params, "{}", 2);
        if ui.button("发送 subtitle.merge").clicked() {
            requests.push(("subtitle.merge", parse_params_json(&view.merge_params)));
        }

        ui.label("subtitle.delete params (JSON)");
        ui.text_edit_multiline(&mut view.delete_params, "{}", 2);
        if ui.button("发送 subtitle.delete").clicked() {
            requests.push(("subtitle.delete", parse_params_json(&view.delete_params)));
        }

        ui.label("subtitle.retranslate params (JSON)");
        ui.text_edit_multiline(&mut view.retranslate_params, "{}", 2);
        if ui.button("发送 subtitle.retranslate").clicked() {
            requests.push((
                "subtitle.retranslate",
                parse_params_json(&view.retranslate_params),
            ));
        }

        ui.label("subtitle.save path / format（format 省略按扩展名推断）");
        ui.text_edit(&mut view.save_path, "C:\\media\\out.srt");
        ui.text_edit(&mut view.save_format, "可留空或 srt/ass/vtt/json/txt");
        if ui.button("发送 subtitle.save").clicked() {
            requests.push((
                "subtitle.save",
                build_subtitle_save_params(&view.save_path, &view.save_format),
            ));
        }

        ui.separator();
        ui.heading("视频窗口（Qt）");
        ui.label("video.open params (JSON)");
        ui.text_edit_multiline(&mut view.video_open_params, "{}", 2);
        if ui.button("发送 video.open").clicked() {
            requests.push(("video.open", parse_params_json(&view.video_open_params)));
        }

        ui.label("video.play_segment params (JSON)");
        ui.text_edit_multiline(&mut view.play_segment_params, "{}", 2);
        if ui.button("发送 video.play_segment").clicked() {
            requests.push((
                "video.play_segment",
                parse_params_json(&view.play_segment_params),
            ));
        }

        ui.label("video.control params (JSON)");
        ui.text_edit_multiline(&mut view.video_control_params, "{}", 2);
        if ui.button("发送 video.control").clicked() {
            requests.push((
                "video.control",
                parse_params_json(&view.video_control_params),
            ));
        }

        ui.label("video.close params (JSON)");
        ui.text_edit_multiline(&mut view.video_close_params, "{}", 2);
        if ui.button("发送 video.close").clicked() {
            requests.push(("video.close", parse_params_json(&view.video_close_params)));
        }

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

        kit::draw_log_tail(ui, logs, "subtitle_video_log_scroll", 220.0, 12);
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn subtitle_load_and_save_params() {
        assert!(build_subtitle_load_params("  ")
            .unwrap_err()
            .contains("path"));
        assert_eq!(
            build_subtitle_load_params(" C:\\sub.srt ").unwrap(),
            json!({"path": "C:\\sub.srt"})
        );
        assert_eq!(
            build_subtitle_save_params("C:\\out.ass", "").unwrap(),
            json!({"path": "C:\\out.ass"})
        );
        assert_eq!(
            build_subtitle_save_params("C:\\out.ass", " ass ").unwrap(),
            json!({"path": "C:\\out.ass", "format": "ass"})
        );
        assert!(build_subtitle_save_params("", "srt")
            .unwrap_err()
            .contains("path"));
    }
}

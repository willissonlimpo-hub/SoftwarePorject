use crate::app::Action;
use crate::ui_temp::kit::{self, UiKit};
use crate::ui_temp::state::{dispatch_params, parse_params_json, LogEntry};
use serde_json::{json, Value};

pub struct BatchLogsView {
    pub batch_add_params: String,
    pub batch_start_params: String,
    pub file_path: String,
    pub llm_query_params: String,
    pub detail_id: String,
    pub last_sent: Option<String>,
    pub last_error: Option<String>,
}

impl Default for BatchLogsView {
    fn default() -> Self {
        Self {
            batch_add_params: r#"{"paths":["C:\\media\\a.mp4"],"task_type":"transcribe"}"#
                .to_string(),
            batch_start_params: "{}".to_string(),
            file_path: String::new(),
            llm_query_params: r#"{"mode":"operations","page":1,"page_size":20}"#.to_string(),
            detail_id: String::new(),
            last_sent: None,
            last_error: None,
        }
    }
}

pub fn build_file_path_params(key: &str, value: &str) -> Result<Value, String> {
    let value = value.trim();
    if value.is_empty() {
        return Err(format!("{key} 不能为空"));
    }
    let mut params = serde_json::Map::new();
    params.insert(key.to_string(), json!(value));
    Ok(Value::Object(params))
}

pub fn draw(
    ui: &mut UiKit,
    view: &mut BatchLogsView,
    logs: &[LogEntry],
    actions: &mut Vec<Action>,
) {
    ui.scroll("batch_logs_page_scroll", 620.0, |ui| {
        ui.heading("批量与日志");
        ui.secondary(
            "batch.* / llm_logs.* / log.open_window 命令；复杂 params 直接编辑预填 JSON。",
        );

        ui.heading("批量处理");
        ui.label("batch.add params (JSON)");
        ui.text_edit_multiline(&mut view.batch_add_params, "{}", 3);
        let mut requests: Vec<(&str, Result<Value, String>)> = Vec::new();
        if ui.prominent_button("发送 batch.add").clicked() {
            requests.push(("batch.add", parse_params_json(&view.batch_add_params)));
        }

        ui.horizontal(|ui| {
            if ui.button("batch.list").clicked() {
                requests.push(("batch.list", Ok(json!({}))));
            }
            if ui.button("batch.clear").clicked() {
                requests.push(("batch.clear", Ok(json!({}))));
            }
            if ui.button("batch.stop_all").clicked() {
                requests.push(("batch.stop_all", Ok(json!({}))));
            }
        });

        ui.label("file_path（batch.remove / batch.cancel 必填）");
        ui.text_edit(&mut view.file_path, "C:\\media\\a.mp4");
        ui.horizontal(|ui| {
            if ui.button("batch.remove").clicked() {
                requests.push((
                    "batch.remove",
                    build_file_path_params("file_path", &view.file_path),
                ));
            }
            if ui.button("batch.cancel").clicked() {
                requests.push((
                    "batch.cancel",
                    build_file_path_params("file_path", &view.file_path),
                ));
            }
        });

        ui.label("batch.start params (JSON，省略 paths 启动全部等待项)");
        ui.text_edit_multiline(&mut view.batch_start_params, "{}", 2);
        if ui.button("发送 batch.start").clicked() {
            requests.push(("batch.start", parse_params_json(&view.batch_start_params)));
        }

        ui.separator();
        ui.heading("LLM 日志与日志窗口");
        ui.label("llm_logs.query params (JSON)");
        ui.text_edit_multiline(&mut view.llm_query_params, "{}", 3);
        if ui.prominent_button("发送 llm_logs.query").clicked() {
            requests.push(("llm_logs.query", parse_params_json(&view.llm_query_params)));
        }

        ui.label("id（llm_logs.open_detail 必填）");
        ui.text_edit(&mut view.detail_id, "日志条目 id");
        ui.horizontal(|ui| {
            if ui.button("llm_logs.open_detail").clicked() {
                requests.push((
                    "llm_logs.open_detail",
                    build_file_path_params("id", &view.detail_id),
                ));
            }
            if ui.button("llm_logs.clear").clicked() {
                requests.push(("llm_logs.clear", Ok(json!({}))));
            }
            if ui.button("log.open_window").clicked() {
                requests.push(("log.open_window", Ok(json!({}))));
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

        kit::draw_log_tail(ui, logs, "batch_logs_log_scroll", 220.0, 12);
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn file_path_params_require_value() {
        assert!(build_file_path_params("file_path", "  ")
            .unwrap_err()
            .contains("file_path"));
        assert_eq!(
            build_file_path_params("file_path", " C:\\a.mp4 ").unwrap(),
            json!({"file_path": "C:\\a.mp4"})
        );
        assert_eq!(
            build_file_path_params("id", "log-1").unwrap(),
            json!({"id": "log-1"})
        );
    }
}

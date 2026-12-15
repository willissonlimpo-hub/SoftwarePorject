use crate::app::Action;
use crate::ui_temp::kit::UiKit;
use crate::ui_temp::state::{parse_json_object, LogEntry};
use serde_json::Value;

pub struct DebugView {
    pub method: String,
    pub params: String,
    pub error: Option<String>,
}

impl Default for DebugView {
    fn default() -> Self {
        Self {
            method: "state.get".to_string(),
            params: "{}".to_string(),
            error: None,
        }
    }
}

pub fn draw(
    ui: &mut UiKit,
    view: &mut DebugView,
    logs: &mut Vec<LogEntry>,
    actions: &mut Vec<Action>,
) {
    ui.heading("调试请求");
    ui.secondary("通用 JSON 请求；params 必须是 JSON 对象，非法 JSON 不会发送。");

    ui.label("method");
    ui.text_edit(&mut view.method, "例如 state.get / config.get");

    ui.label("params (JSON)");
    ui.text_edit_multiline(&mut view.params, "{}", 5);

    let mut clear_logs = false;
    ui.horizontal(|ui| {
        if ui.prominent_button("发送").clicked() {
            let method = view.method.trim().to_string();
            if method.is_empty() {
                view.error = Some("method 不能为空".to_string());
            } else {
                match parse_json_object(&view.params) {
                    Ok(map) => {
                        view.error = None;
                        actions.push(Action::RawRequest {
                            method,
                            params: Value::Object(map),
                        });
                    }
                    Err(err) => view.error = Some(err),
                }
            }
        }
        if ui.button("清空日志").clicked() {
            clear_logs = true;
        }
    });
    if clear_logs {
        logs.clear();
    }
    if let Some(err) = &view.error {
        ui.label(&format!("本地错误: {err}"));
    }

    ui.separator();
    ui.heading(&format!("响应/事件日志（{} 条）", logs.len()));
    ui.scroll("debug_log_scroll", 360.0, |ui| {
        if logs.is_empty() {
            ui.secondary("暂无消息");
            return;
        }
        for entry in logs.iter() {
            ui.secondary(&entry.label);
            ui.monospace(&entry.json);
        }
    });
}

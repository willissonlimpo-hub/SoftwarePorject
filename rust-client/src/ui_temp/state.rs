use crate::app::{Action, AppState, Controller};
use crate::bridge::{BridgeConfig, BridgeEvent, ExitInfo, Notifier, Request, RequestId};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LogEntry {
    pub label: String,
    pub json: String,
}

pub struct TempStore {
    controller: Option<Controller>,
    pub spawn_error: Option<String>,
    pub logs: Vec<LogEntry>,
    pub last_response: Option<LogEntry>,
    pub last_event: Option<LogEntry>,
    pub last_preview_path: Option<String>,
    pending_methods: HashMap<String, String>,
    closing: bool,
    shutdown_done: bool,
}

pub fn repo_root() -> PathBuf {
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    manifest_dir
        .parent()
        .map(PathBuf::from)
        .unwrap_or(manifest_dir)
}

pub fn default_bridge_config() -> BridgeConfig {
    let root = repo_root();
    let python = root.join(".venv").join("Scripts").join("python.exe");
    let mut config = BridgeConfig::new(python.to_string_lossy().to_string());
    config.args = vec!["-m".to_string(), "videocaptioner.ui.bridge".to_string()];
    config.cwd = Some(root);
    config.env.push(("PYTHONUTF8".to_string(), "1".to_string()));
    config
}

pub fn parse_json_object(input: &str) -> Result<Map<String, Value>, String> {
    let trimmed = input.trim();
    if trimmed.is_empty() {
        return Err("JSON 不能为空".to_string());
    }
    let value: Value =
        serde_json::from_str(trimmed).map_err(|err| format!("JSON 解析失败: {err}"))?;
    match value {
        Value::Object(map) => Ok(map),
        _ => Err("必须是 JSON 对象（{...}）".to_string()),
    }
}

pub fn parse_params_json(input: &str) -> Result<Value, String> {
    parse_json_object(input).map(Value::Object)
}

pub fn insert_trimmed(map: &mut Map<String, Value>, key: &str, value: &str) {
    let trimmed = value.trim();
    if !trimmed.is_empty() {
        map.insert(key.to_string(), json!(trimmed));
    }
}

pub fn dispatch_params(
    method: &str,
    params: Result<Value, String>,
    actions: &mut Vec<Action>,
    last_sent: &mut Option<String>,
    last_error: &mut Option<String>,
) {
    match params {
        Ok(params) => {
            *last_error = None;
            *last_sent = Some(format!("已发送 {method}"));
            actions.push(Action::RawRequest {
                method: method.to_string(),
                params,
            });
        }
        Err(err) => {
            *last_sent = None;
            *last_error = Some(format!("{method}: {err}"));
        }
    }
}

pub fn dispatch_no_params(
    method: &str,
    actions: &mut Vec<Action>,
    last_sent: &mut Option<String>,
    last_error: &mut Option<String>,
) {
    dispatch_params(method, Ok(json!({})), actions, last_sent, last_error);
}

impl TempStore {
    pub fn spawn(notifier: Arc<dyn Notifier>) -> Self {
        let mut store = Self {
            controller: None,
            spawn_error: None,
            logs: Vec::new(),
            last_response: None,
            last_event: None,
            last_preview_path: None,
            pending_methods: HashMap::new(),
            closing: false,
            shutdown_done: false,
        };
        match Controller::spawn(default_bridge_config(), notifier) {
            Ok(controller) => {
                store.controller = Some(controller);
                store.dispatch(Action::Hello {
                    client: Some("temp-egui/0.1".to_string()),
                });
            }
            Err(err) => {
                store.spawn_error = Some(format!("启动 Qt 桥接子进程失败: {err}"));
            }
        }
        store
    }

    pub fn app_state(&self) -> Option<&AppState> {
        self.controller.as_ref().map(Controller::state)
    }

    pub fn is_closing(&self) -> bool {
        self.closing
    }

    pub fn is_shutdown_done(&self) -> bool {
        self.shutdown_done
    }

    pub fn pending_method(&self, id: &RequestId) -> Option<&str> {
        self.pending_methods.get(&id.0).map(String::as_str)
    }

    pub fn dispatch(&mut self, action: Action) {
        if self.closing {
            return;
        }
        let method = action.method().to_string();
        let params = action.params();
        let Some(controller) = self.controller.as_mut() else {
            self.push_log("send", format!("无法发送 {method}: 子进程未启动"));
            return;
        };
        match controller.dispatch(action) {
            Ok(id) => {
                self.pending_methods.insert(id.0.clone(), method.clone());
                let request = Request::new(id.clone(), method, params);
                if let Ok(json) = serde_json::to_string(&request) {
                    self.logs.push(LogEntry {
                        label: format!("req #{id} {}", request.method),
                        json,
                    });
                }
            }
            Err(err) => {
                self.push_log(
                    "send-error",
                    format!("发送 {method} 失败: {} {}", err.code, err.message),
                );
            }
        }
    }

    pub fn poll(&mut self) -> Vec<BridgeEvent> {
        let events = match self.controller.as_mut() {
            Some(controller) => controller.poll(),
            None => Vec::new(),
        };
        for event in &events {
            self.log_event(event);
        }
        events
    }

    pub fn shutdown(&mut self, timeout: Duration) -> Option<ExitInfo> {
        self.closing = true;
        if self.shutdown_done {
            return None;
        }
        self.shutdown_done = true;
        let info = self
            .controller
            .as_mut()
            .map(|controller| controller.shutdown(timeout));
        if let Some(info) = &info {
            let code = info
                .code
                .map(|code| code.to_string())
                .unwrap_or_else(|| "未知".to_string());
            self.push_log(
                "shutdown",
                format!(
                    "退出码={code} killed={} error={:?} stderr={:?}",
                    info.killed, info.error, info.stderr_tail
                ),
            );
        }
        let events = self.poll();
        let _ = events;
        info
    }

    fn log_event(&mut self, event: &BridgeEvent) {
        match event {
            BridgeEvent::Response(response) => {
                let label = match &response.id {
                    Some(id) => {
                        let method = self
                            .pending_methods
                            .get(&id.0)
                            .cloned()
                            .unwrap_or_else(|| "?".to_string());
                        format!("res #{id} {method}")
                    }
                    None => "res #null".to_string(),
                };
                let json = serde_json::to_string(response)
                    .unwrap_or_else(|_| "<无法序列化响应>".to_string());
                let entry = LogEntry { label, json };
                self.logs.push(entry.clone());
                self.last_response = Some(entry);
            }
            BridgeEvent::Event(event) => {
                let json =
                    serde_json::to_string(event).unwrap_or_else(|_| "<无法序列化事件>".to_string());
                if event.event == "preview.ready" {
                    if let Some(path) = event.data.get("image_path").and_then(Value::as_str) {
                        self.last_preview_path = Some(path.to_string());
                    }
                }
                let entry = LogEntry {
                    label: format!("evt {}", event.event),
                    json,
                };
                self.logs.push(entry.clone());
                self.last_event = Some(entry);
            }
            BridgeEvent::ProtocolError(message) => {
                self.push_log("protocol-error", message.clone());
            }
            BridgeEvent::Eof => {
                self.push_log("eof", "后台服务已关闭 stdout (EOF)".to_string());
            }
            BridgeEvent::Exited(info) => {
                let code = info
                    .code
                    .map(|code| code.to_string())
                    .unwrap_or_else(|| "未知".to_string());
                let mut text = format!(
                    "退出码={code} killed={} error={:?}",
                    info.killed, info.error
                );
                if !info.stderr_tail.is_empty() {
                    text.push_str(&format!(" stderr={:?}", info.stderr_tail));
                }
                self.push_log("exited", text);
            }
        }
    }

    fn push_log(&mut self, label: &str, json: String) {
        self.logs.push(LogEntry {
            label: label.to_string(),
            json,
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn parses_json_object_only() {
        assert_eq!(
            parse_json_object(" {\"a\": 1} ").unwrap(),
            json!({"a": 1}).as_object().unwrap().clone()
        );
        assert!(parse_json_object("{}").unwrap().is_empty());
        assert!(parse_json_object("not json").unwrap_err().contains("JSON"));
        assert!(parse_json_object("[1,2]").unwrap_err().contains("对象"));
        assert!(parse_json_object("  ").unwrap_err().contains("不能为空"));
    }

    #[test]
    fn default_bridge_config_points_to_repo_venv() {
        let config = default_bridge_config();
        let root = repo_root();
        let expected_python = root.join(".venv").join("Scripts").join("python.exe");
        assert_eq!(PathBuf::from(&config.program), expected_python);
        assert_eq!(config.args, ["-m", "videocaptioner.ui.bridge"]);
        assert_eq!(config.cwd.as_deref(), Some(root.as_path()));
        assert!(config
            .env
            .iter()
            .any(|(k, v)| k == "PYTHONUTF8" && v == "1"));
    }

    #[test]
    fn dispatch_params_rejects_invalid_json_without_sending() {
        let mut actions = Vec::new();
        let mut last_sent = Some("旧请求".to_string());
        let mut last_error = None;
        let params = parse_params_json("{bad json");
        dispatch_params(
            "subtitle.update",
            params,
            &mut actions,
            &mut last_sent,
            &mut last_error,
        );
        assert!(actions.is_empty());
        assert!(last_sent.is_none());
        assert!(last_error.as_ref().unwrap().contains("subtitle.update"));

        let params = parse_params_json("{\"ids\":[\"1\"]}");
        dispatch_params(
            "subtitle.delete",
            params,
            &mut actions,
            &mut last_sent,
            &mut last_error,
        );
        assert_eq!(actions.len(), 1);
        assert_eq!(actions[0].method(), "subtitle.delete");
        assert_eq!(actions[0].params(), json!({"ids": ["1"]}));
        assert_eq!(last_sent.as_deref(), Some("已发送 subtitle.delete"));
        assert!(last_error.is_none());
    }

    #[test]
    fn insert_trimmed_skips_empty_and_trims_values() {
        let mut map = Map::new();
        insert_trimmed(&mut map, "a", "  ");
        insert_trimmed(&mut map, "b", "  值 ");
        assert_eq!(map.get("a"), None);
        assert_eq!(map.get("b"), Some(&json!("值")));
    }
}

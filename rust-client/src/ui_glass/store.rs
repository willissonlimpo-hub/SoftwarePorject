use crate::app::{Action, AppState, Controller};
use crate::bridge::{BridgeConfig, BridgeEvent, ExitInfo, Notifier, Request, RequestId};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

pub const HELLO_CLIENT: &str = "glass-b1/0.1";
const MAX_LOG_ENTRIES: usize = 300;
const REDACTED: &str = "<已隐藏>";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LogEntry {
    pub label: String,
    pub json: String,
}

pub struct GlassStore {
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

pub fn build_pick_file_params(
    title: &str,
    filters: &str,
    initial_dir: &str,
    default_path: &str,
    multiple: bool,
    save: bool,
) -> Value {
    let mut params = Map::new();
    let mut put = |key: &str, value: &str| {
        let trimmed = value.trim();
        if !trimmed.is_empty() {
            params.insert(key.to_string(), json!(trimmed));
        }
    };
    put("title", title);
    put("filters", filters);
    put("initial_dir", initial_dir);
    put("default_path", default_path);
    params.insert("multiple".to_string(), json!(multiple));
    params.insert("save".to_string(), json!(save));
    Value::Object(params)
}

impl GlassStore {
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
                let _ = store.dispatch(Action::Hello {
                    client: Some(HELLO_CLIENT.to_string()),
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

    pub fn pending_count(&self) -> usize {
        self.controller
            .as_ref()
            .map(Controller::pending_count)
            .unwrap_or(0)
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

    pub fn take_pending_method(&mut self, id: &RequestId) -> Option<String> {
        self.pending_methods.remove(&id.0)
    }

    pub fn dispatch(&mut self, action: Action) -> Result<RequestId, String> {
        if self.closing {
            return Err("正在关闭，无法发送请求".to_string());
        }
        let method = action.method().to_string();
        let params = action.params();
        let Some(controller) = self.controller.as_mut() else {
            let message = format!("无法发送 {method}: 子进程未启动");
            self.push_log("send", message.clone());
            return Err(message);
        };
        match controller.dispatch(action) {
            Ok(id) => {
                self.pending_methods.insert(id.0.clone(), method.clone());
                let request = Request::new(id.clone(), method, params);
                let logged_request = request_for_log(&request);
                if let Ok(json) = serde_json::to_string(&logged_request) {
                    self.push_log(&format!("req #{id} {}", logged_request.method), json);
                }
                Ok(id)
            }
            Err(err) => {
                let message = format!("发送 {method} 失败: {} {}", err.code, err.message);
                self.push_log("send-error", message.clone());
                Err(message)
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
        let _ = self.poll();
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
                let method = response
                    .id
                    .as_ref()
                    .and_then(|id| self.pending_methods.get(&id.0))
                    .map(String::as_str);
                let json =
                    log_value(method, response).unwrap_or_else(|_| "<无法序列化响应>".to_string());
                let entry = LogEntry { label, json };
                self.last_response = Some(entry.clone());
                self.push_entry(entry);
            }
            BridgeEvent::Event(event) => {
                let json =
                    log_value(None, event).unwrap_or_else(|_| "<无法序列化事件>".to_string());
                if event.event == "preview.ready" {
                    if let Some(path) = event.data.get("image_path").and_then(Value::as_str) {
                        self.last_preview_path = Some(path.to_string());
                    }
                }
                let entry = LogEntry {
                    label: format!("evt {}", event.event),
                    json,
                };
                self.last_event = Some(entry.clone());
                self.push_entry(entry);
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
        self.push_entry(LogEntry {
            label: label.to_string(),
            json,
        });
    }

    fn push_entry(&mut self, entry: LogEntry) {
        self.logs.push(entry);
        if self.logs.len() > MAX_LOG_ENTRIES {
            let overflow = self.logs.len() - MAX_LOG_ENTRIES;
            self.logs.drain(..overflow);
        }
    }
}

fn request_for_log(request: &Request) -> Request {
    let mut params = request.params.clone();
    if request.method == "config.set" {
        let values = params
            .get("values")
            .and_then(Value::as_object)
            .map(|values| {
                values
                    .keys()
                    .map(|key| (key.clone(), Value::String(REDACTED.to_string())))
                    .collect::<Map<String, Value>>()
            })
            .unwrap_or_default();
        params = json!({ "values": values });
    } else {
        redact_sensitive_fields(&mut params);
    }
    Request::new(request.id.clone(), request.method.clone(), params)
}

fn log_value<T: serde::Serialize>(
    method: Option<&str>,
    value: &T,
) -> Result<String, serde_json::Error> {
    let mut value = serde_json::to_value(value)?;
    if method == Some("config.set") {
        if let Some(values) = value
            .pointer_mut("/result/values")
            .and_then(Value::as_object_mut)
        {
            for value in values.values_mut() {
                *value = Value::String(REDACTED.to_string());
            }
        }
    }
    redact_sensitive_fields(&mut value);
    serde_json::to_string(&value)
}

fn redact_sensitive_fields(value: &mut Value) {
    match value {
        Value::Object(map) => {
            for (key, value) in map {
                if is_sensitive_key(key) {
                    *value = Value::String(REDACTED.to_string());
                } else {
                    redact_sensitive_fields(value);
                }
            }
        }
        Value::Array(items) => {
            for item in items {
                redact_sensitive_fields(item);
            }
        }
        _ => {}
    }
}

fn is_sensitive_key(key: &str) -> bool {
    let key = key.to_ascii_lowercase();
    ["api_key", "secret", "token", "password"]
        .iter()
        .any(|part| key.contains(part))
}

pub fn redacted_for_display(key: &str, value: &Value) -> Value {
    if is_sensitive_key(key) {
        return Value::String(REDACTED.to_string());
    }
    let mut value = value.clone();
    redact_sensitive_fields(&mut value);
    value
}

impl Drop for GlassStore {
    fn drop(&mut self) {
        if !self.shutdown_done {
            self.shutdown(Duration::from_secs(3));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::Response;

    fn empty_store() -> GlassStore {
        GlassStore {
            controller: None,
            spawn_error: None,
            logs: Vec::new(),
            last_response: None,
            last_event: None,
            last_preview_path: None,
            pending_methods: HashMap::new(),
            closing: false,
            shutdown_done: false,
        }
    }

    #[test]
    fn hello_client_is_glass_b1() {
        assert_eq!(HELLO_CLIENT, "glass-b1/0.1");
    }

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
    fn pick_file_params_omit_empty_strings() {
        let params = build_pick_file_params(" 选择文件 ", "媒体 (*.mp4)", "  ", "", true, false);
        assert_eq!(params["title"], json!("选择文件"));
        assert_eq!(params["filters"], json!("媒体 (*.mp4)"));
        assert!(params.get("initial_dir").is_none());
        assert!(params.get("default_path").is_none());
        assert_eq!(params["multiple"], json!(true));
        assert_eq!(params["save"], json!(false));
    }

    #[test]
    fn dispatch_without_controller_logs_and_shutdown_is_idempotent() {
        let mut store = empty_store();
        let err = store.dispatch(Action::Ping { nonce: None }).unwrap_err();
        assert!(err.contains("app.ping"));
        assert!(store.logs.iter().any(|entry| entry.label == "send"));

        assert!(store.shutdown(Duration::ZERO).is_none());
        assert!(store.is_closing());
        assert!(store.is_shutdown_done());
        assert!(store.shutdown(Duration::ZERO).is_none());
        assert!(store
            .dispatch(Action::ConfigGet { keys: None })
            .unwrap_err()
            .contains("关闭"));
    }

    #[test]
    fn config_set_request_log_contains_keys_but_no_values() {
        let request = Request::new(
            RequestId::new("7"),
            "config.set",
            json!({
                "values": {
                    "workflow_mode": "review",
                    "llm_api_key": "sk-do-not-log",
                }
            }),
        );
        let json = serde_json::to_string(&request_for_log(&request)).unwrap();
        assert!(json.contains("workflow_mode"));
        assert!(json.contains("llm_api_key"));
        assert!(json.contains(REDACTED));
        assert!(!json.contains("review"));
        assert!(!json.contains("sk-do-not-log"));
    }

    #[test]
    fn config_responses_redact_secret_values() {
        let response = Response::success(
            RequestId::new("8"),
            json!({
                "values": {
                    "workflow_mode": "review",
                    "whisper_api_key": "sk-response-secret",
                    "custom_token": "token-secret",
                },
                "revision": 3
            }),
        );
        let json = log_value(Some("config.get"), &response).unwrap();
        assert!(json.contains("\"workflow_mode\":\"review\""));
        assert!(!json.contains("sk-response-secret"));
        assert!(!json.contains("token-secret"));

        let set_response = Response::success(
            RequestId::new("9"),
            json!({"values":{"workflow_mode":"auto"},"changed":["workflow_mode"],"revision":4}),
        );
        let json = log_value(Some("config.set"), &set_response).unwrap();
        assert!(!json.contains("\"auto\""));
        assert!(json.contains(REDACTED));
    }

    #[test]
    fn log_buffer_drops_oldest_entries_at_capacity() {
        let mut store = empty_store();
        for index in 0..MAX_LOG_ENTRIES + 5 {
            store.push_log("test", index.to_string());
        }
        assert_eq!(store.logs.len(), MAX_LOG_ENTRIES);
        assert_eq!(store.logs.first().unwrap().json, "5");
        assert_eq!(
            store.logs.last().unwrap().json,
            (MAX_LOG_ENTRIES + 4).to_string()
        );
    }

    #[test]
    fn pending_method_can_be_consumed_once() {
        let mut store = empty_store();
        let id = RequestId::new("12");
        store
            .pending_methods
            .insert(id.0.clone(), "workflow.prepare".to_string());
        assert_eq!(
            store.take_pending_method(&id).as_deref(),
            Some("workflow.prepare")
        );
        assert!(store.pending_method(&id).is_none());
        assert!(store.take_pending_method(&id).is_none());
    }

    #[test]
    fn display_values_hide_sensitive_config_items() {
        assert_eq!(
            redacted_for_display("llm_api_key", &json!("sk-secret")),
            json!(REDACTED)
        );
        assert_eq!(
            redacted_for_display("extra", &json!({"nested_token": "secret", "ok": 1})),
            json!({"nested_token": REDACTED, "ok": 1})
        );
        assert_eq!(
            redacted_for_display("workflow_mode", &json!("review")),
            json!("review")
        );
    }
}

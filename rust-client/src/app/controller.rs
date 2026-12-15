use super::actions::Action;
use super::state::{AppState, ConnectionState};
use crate::bridge::{
    BridgeClient, BridgeConfig, BridgeError, BridgeEvent, Event, ExitInfo, Notifier, RequestId,
    Response, State, PROTOCOL_VERSION,
};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::io;
use std::sync::Arc;
use std::time::Duration;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PendingRequest {
    pub id: RequestId,
    pub method: String,
}

pub struct Controller {
    bridge: BridgeClient,
    state: AppState,
    pending: HashMap<RequestId, PendingRequest>,
    shutdown_requested: bool,
}

impl Controller {
    pub fn spawn(config: BridgeConfig, notifier: Arc<dyn Notifier>) -> io::Result<Self> {
        let bridge = BridgeClient::spawn(config, notifier)?;
        let mut state = AppState::new();
        state.connection = ConnectionState::Starting;
        Ok(Self {
            bridge,
            state,
            pending: HashMap::new(),
            shutdown_requested: false,
        })
    }

    pub fn state(&self) -> &AppState {
        &self.state
    }

    pub fn pending_count(&self) -> usize {
        self.pending.len()
    }

    pub fn dispatch(&mut self, action: Action) -> Result<RequestId, BridgeError> {
        let method = action.method().to_string();
        let params = action.params();
        let id = match self.bridge.request(&method, params) {
            Ok(id) => id,
            Err(err) => {
                let error =
                    BridgeError::new("CHILD_EXITED", format!("发送请求 {method} 失败: {err}"));
                self.state.last_error = Some(error.clone());
                return Err(error);
            }
        };

        if method == "app.hello" {
            self.state.connection = ConnectionState::Handshaking;
        }
        if method == "app.shutdown" {
            self.shutdown_requested = true;
        }
        self.pending.insert(
            id.clone(),
            PendingRequest {
                id: id.clone(),
                method,
            },
        );
        Ok(id)
    }

    pub fn poll(&mut self) -> Vec<BridgeEvent> {
        let mut events = Vec::new();
        while let Ok(event) = self.bridge.try_recv() {
            self.apply_bridge_event(&event);
            events.push(event);
        }
        events
    }

    pub fn shutdown(&mut self, timeout: Duration) -> ExitInfo {
        if self.bridge.exit_info().is_none() && !self.shutdown_requested {
            let _ = self.dispatch(Action::Shutdown);
        }
        let info = self.bridge.shutdown(timeout);
        self.poll();
        info
    }

    pub fn apply_bridge_event(&mut self, event: &BridgeEvent) {
        match event {
            BridgeEvent::Response(response) => self.apply_response(response),
            BridgeEvent::Event(event) => self.apply_qt_event(event),
            BridgeEvent::ProtocolError(message) => {
                self.state.last_error = Some(BridgeError::new("BAD_REQUEST", message.clone()));
            }
            BridgeEvent::Eof => {
                self.fail_pending("后台服务已关闭输出流 (EOF)");
                self.state.connection = ConnectionState::Exited;
            }
            BridgeEvent::Exited(info) => self.apply_exit(info),
        }
    }

    fn apply_response(&mut self, response: &Response) {
        let Some(id) = &response.id else {
            let error = response
                .error
                .clone()
                .unwrap_or_else(|| BridgeError::new("BAD_REQUEST", "收到 id 为 null 的响应"));
            self.state.last_error = Some(error);
            return;
        };

        let Some(pending) = self.pending.remove(id) else {
            return;
        };

        if !response.ok {
            let error = response
                .error
                .clone()
                .unwrap_or_else(|| BridgeError::new("INTERNAL", "响应失败但缺少 error"));
            if pending.method == "app.hello" {
                self.state.connection = ConnectionState::Failed;
            }
            self.state.last_error = Some(error);
            return;
        }

        let result = response.result.clone().unwrap_or_else(|| json!({}));
        match pending.method.as_str() {
            "app.hello" => self.apply_hello_result(&result),
            "config.get" | "config.set" => self.merge_config_result(&result),
            "app.shutdown" => {
                self.state.connection = ConnectionState::ShuttingDown;
            }
            _ => {}
        }
    }

    fn apply_hello_result(&mut self, result: &Value) {
        let version = result.get("protocol_version").and_then(Value::as_u64);
        if version != Some(PROTOCOL_VERSION as u64) {
            self.state.connection = ConnectionState::Failed;
            self.state.last_error = Some(BridgeError::new(
                "UNSUPPORTED_VERSION",
                format!("握手协议版本不兼容: {version:?}"),
            ));
            return;
        }

        match result.get("state").cloned() {
            Some(state_value) => match serde_json::from_value::<State>(state_value) {
                Ok(state) => {
                    self.state.state = state;
                    self.state.hello_result = Some(result.clone());
                    self.state.connection = ConnectionState::Ready;
                    self.state.last_error = None;
                }
                Err(err) => {
                    self.state.connection = ConnectionState::Failed;
                    self.state.last_error = Some(BridgeError::new(
                        "BAD_REQUEST",
                        format!("app.hello 响应中的 state 非法: {err}"),
                    ));
                }
            },
            None => {
                self.state.connection = ConnectionState::Failed;
                self.state.last_error =
                    Some(BridgeError::new("BAD_REQUEST", "app.hello 响应缺少 state"));
            }
        }
    }

    fn merge_config_result(&mut self, result: &Value) {
        if let Some(values) = result.get("values").and_then(Value::as_object) {
            merge_values(&mut self.state.config, values);
        }
        if let Some(revision) = result.get("revision").and_then(Value::as_i64) {
            self.state.config_revision = Some(revision);
        }
    }

    fn apply_qt_event(&mut self, event: &Event) {
        match event.event.as_str() {
            "state.changed" => match serde_json::from_value::<State>(event.data.clone()) {
                Ok(state) => self.state.state = state,
                Err(err) => {
                    self.state.last_error = Some(BridgeError::new(
                        "BAD_REQUEST",
                        format!("state.changed 数据非法: {err}"),
                    ));
                }
            },
            "config.changed" => {
                if let Some(values) = event.data.get("values").and_then(Value::as_object) {
                    merge_values(&mut self.state.config, values);
                }
                if let Some(revision) = event.data.get("revision").and_then(Value::as_i64) {
                    self.state.config_revision = Some(revision);
                }
            }
            "toast" => {
                self.state.last_toast = Some(event.data.clone());
            }
            _ => {}
        }
    }

    fn apply_exit(&mut self, info: &ExitInfo) {
        let code_text = info
            .code
            .map(|code| code.to_string())
            .unwrap_or_else(|| "未知".to_string());
        let message = if info.killed {
            format!("后台服务已被强制结束（退出码 {code_text}）")
        } else {
            format!("后台服务已退出（退出码 {code_text}）")
        };
        self.fail_pending(&message);
        self.state.last_exit = Some(info.clone());
        self.state.connection = ConnectionState::Exited;

        let expected = self.shutdown_requested;
        if !info.success() || !expected {
            let mut text = message;
            if let Some(err) = &info.error {
                text.push_str(&format!(": {err}"));
            }
            if let Some(last) = info.stderr_tail.last() {
                text.push_str(&format!("；最后日志: {last}"));
            }
            self.state.last_error = Some(BridgeError::new("CHILD_EXITED", text));
        }
    }

    fn fail_pending(&mut self, message: &str) {
        if self.pending.is_empty() {
            return;
        }
        self.pending.clear();
        self.state.last_error = Some(BridgeError::new("CHILD_EXITED", message));
    }
}

fn merge_values(target: &mut Map<String, Value>, values: &Map<String, Value>) {
    for (key, value) in values {
        target.insert(key.clone(), value.clone());
    }
}

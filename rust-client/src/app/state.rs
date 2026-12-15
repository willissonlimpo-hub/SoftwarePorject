use crate::bridge::{BridgeError, ExitInfo, State};
use serde_json::{Map, Value};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ConnectionState {
    NotStarted,
    Starting,
    Handshaking,
    Ready,
    ShuttingDown,
    Exited,
    Failed,
}

#[derive(Debug, Clone, PartialEq)]
pub struct AppState {
    pub connection: ConnectionState,
    pub hello_result: Option<Value>,
    pub state: State,
    pub config: Map<String, Value>,
    pub config_revision: Option<i64>,
    pub last_error: Option<BridgeError>,
    pub last_toast: Option<Value>,
    pub last_exit: Option<ExitInfo>,
}

impl AppState {
    pub fn new() -> Self {
        Self {
            connection: ConnectionState::NotStarted,
            hello_result: None,
            state: State::default(),
            config: Map::new(),
            config_revision: None,
            last_error: None,
            last_toast: None,
            last_exit: None,
        }
    }

    pub fn is_ready(&self) -> bool {
        self.connection == ConnectionState::Ready
    }
}

impl Default for AppState {
    fn default() -> Self {
        Self::new()
    }
}

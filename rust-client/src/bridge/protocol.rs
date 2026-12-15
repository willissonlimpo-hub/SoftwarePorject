use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::fmt;
use std::ops::Deref;

pub const PROTOCOL_VERSION: u8 = 1;

#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(transparent)]
pub struct RequestId(pub String);

impl RequestId {
    pub fn new(id: impl Into<String>) -> Self {
        Self(id.into())
    }
}

impl fmt::Display for RequestId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl Deref for RequestId {
    type Target = str;

    fn deref(&self) -> &Self::Target {
        &self.0
    }
}

impl From<String> for RequestId {
    fn from(value: String) -> Self {
        Self(value)
    }
}

impl From<&str> for RequestId {
    fn from(value: &str) -> Self {
        Self(value.to_string())
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BridgeError {
    pub code: String,
    pub message: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub details: Option<Value>,
}

impl BridgeError {
    pub fn new(code: impl Into<String>, message: impl Into<String>) -> Self {
        Self {
            code: code.into(),
            message: message.into(),
            details: None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Request {
    pub v: u8,
    #[serde(rename = "type")]
    pub kind: String,
    pub id: RequestId,
    pub method: String,
    pub params: Value,
}

impl Request {
    pub fn new(id: RequestId, method: impl Into<String>, params: Value) -> Self {
        Self {
            v: PROTOCOL_VERSION,
            kind: "req".to_string(),
            id,
            method: method.into(),
            params,
        }
    }

    pub fn to_json_line(&self) -> Result<String, serde_json::Error> {
        serde_json::to_string(self)
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Response {
    pub v: u8,
    #[serde(rename = "type")]
    pub kind: String,
    pub id: Option<RequestId>,
    pub ok: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub result: Option<Value>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub error: Option<BridgeError>,
}

impl Response {
    pub fn success(id: RequestId, result: Value) -> Self {
        Self {
            v: PROTOCOL_VERSION,
            kind: "res".to_string(),
            id: Some(id),
            ok: true,
            result: Some(result),
            error: None,
        }
    }

    pub fn failure(id: Option<RequestId>, error: BridgeError) -> Self {
        Self {
            v: PROTOCOL_VERSION,
            kind: "res".to_string(),
            id,
            ok: false,
            result: None,
            error: Some(error),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Event {
    pub v: u8,
    #[serde(rename = "type")]
    pub kind: String,
    pub event: String,
    pub data: Value,
}

impl Event {
    pub fn new(event: impl Into<String>, data: Value) -> Self {
        Self {
            v: PROTOCOL_VERSION,
            kind: "evt".to_string(),
            event: event.into(),
            data,
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum IncomingMessage {
    Response(Response),
    Event(Event),
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct State {
    pub busy: bool,
    pub stage: String,
    pub task_id: Option<String>,
    pub source: Option<String>,
    pub video_path: Option<String>,
    pub subtitle_path: Option<String>,
    pub subtitle_loaded: bool,
    pub subtitle_processing: bool,
    pub output_paths: Vec<String>,
    pub workflow_mode: String,
    pub batch_active: bool,
}

impl Default for State {
    fn default() -> Self {
        Self {
            busy: false,
            stage: "idle".to_string(),
            task_id: None,
            source: None,
            video_path: None,
            subtitle_path: None,
            subtitle_loaded: false,
            subtitle_processing: false,
            output_paths: Vec::new(),
            workflow_mode: "review".to_string(),
            batch_active: false,
        }
    }
}

pub fn parse_incoming(line: &str) -> Result<IncomingMessage, String> {
    let trimmed = line.trim();
    if trimmed.is_empty() {
        return Err("empty message".to_string());
    }

    let value: Value = serde_json::from_str(trimmed).map_err(|e| format!("invalid JSON: {e}"))?;
    let obj = value
        .as_object()
        .ok_or_else(|| "message is not a JSON object".to_string())?;

    let v = obj
        .get("v")
        .and_then(Value::as_u64)
        .ok_or_else(|| "missing integer field `v`".to_string())?;
    if v != PROTOCOL_VERSION as u64 {
        return Err(format!("unsupported protocol version {v}"));
    }

    let kind = obj
        .get("type")
        .and_then(Value::as_str)
        .ok_or_else(|| "missing string field `type`".to_string())?;

    match kind {
        "res" => parse_response(obj),
        "evt" => parse_event(obj),
        other => Err(format!("unknown message type `{other}`")),
    }
}

fn parse_response(obj: &serde_json::Map<String, Value>) -> Result<IncomingMessage, String> {
    let id_value = obj
        .get("id")
        .ok_or_else(|| "response missing field `id`".to_string())?;
    let id = match id_value {
        Value::Null => None,
        Value::String(s) => Some(RequestId::new(s.clone())),
        _ => return Err("response field `id` must be string or null".to_string()),
    };

    let ok = obj
        .get("ok")
        .and_then(Value::as_bool)
        .ok_or_else(|| "response missing boolean field `ok`".to_string())?;

    let (result, error) = if ok {
        let result = obj
            .get("result")
            .ok_or_else(|| "successful response missing field `result`".to_string())?;
        if !result.is_object() {
            return Err("response field `result` must be an object".to_string());
        }
        (Some(result.clone()), None)
    } else {
        let error_value = obj
            .get("error")
            .ok_or_else(|| "failed response missing field `error`".to_string())?;
        let error: BridgeError = serde_json::from_value(error_value.clone())
            .map_err(|e| format!("invalid response `error`: {e}"))?;
        (None, Some(error))
    };

    Ok(IncomingMessage::Response(Response {
        v: PROTOCOL_VERSION,
        kind: "res".to_string(),
        id,
        ok,
        result,
        error,
    }))
}

fn parse_event(obj: &serde_json::Map<String, Value>) -> Result<IncomingMessage, String> {
    let event = obj
        .get("event")
        .and_then(Value::as_str)
        .ok_or_else(|| "event missing string field `event`".to_string())?;
    let data = obj
        .get("data")
        .ok_or_else(|| "event missing field `data`".to_string())?;
    if !data.is_object() {
        return Err("event field `data` must be an object".to_string());
    }

    Ok(IncomingMessage::Event(Event {
        v: PROTOCOL_VERSION,
        kind: "evt".to_string(),
        event: event.to_string(),
        data: data.clone(),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn request_serializes_as_single_line_json() {
        let req = Request::new(
            RequestId::new("12"),
            "config.get",
            json!({"keys": ["need_translate"]}),
        );
        let line = req.to_json_line().unwrap();
        assert_eq!(
            line,
            r#"{"v":1,"type":"req","id":"12","method":"config.get","params":{"keys":["need_translate"]}}"#
        );
        assert!(!line.contains('\n'));
    }

    #[test]
    fn parses_success_and_failure_responses() {
        let ok = parse_incoming(
            r#"{"v":1,"type":"res","id":"12","ok":true,"result":{"values":{"need_translate":true},"revision":1}}"#,
        )
        .unwrap();
        match ok {
            IncomingMessage::Response(res) => {
                assert!(res.ok);
                assert_eq!(res.id, Some(RequestId::new("12")));
                assert_eq!(res.result.unwrap()["revision"], 1);
                assert!(res.error.is_none());
            }
            _ => panic!("expected response"),
        }

        let failed = parse_incoming(
            r#"{"v":1,"type":"res","id":"12","ok":false,"error":{"code":"INVALID_PARAMS","message":"bad","details":{}}}"#,
        )
        .unwrap();
        match failed {
            IncomingMessage::Response(res) => {
                assert!(!res.ok);
                assert!(res.result.is_none());
                assert_eq!(res.error.unwrap().code, "INVALID_PARAMS");
            }
            _ => panic!("expected response"),
        }
    }

    #[test]
    fn parses_null_id_error_response() {
        let msg = parse_incoming(
            r#"{"v":1,"type":"res","id":null,"ok":false,"error":{"code":"BAD_REQUEST","message":"bad json"}}"#,
        )
        .unwrap();
        match msg {
            IncomingMessage::Response(res) => {
                assert_eq!(res.id, None);
                assert!(!res.ok);
                assert_eq!(res.error.unwrap().code, "BAD_REQUEST");
            }
            _ => panic!("expected response"),
        }
    }

    #[test]
    fn parses_event_with_cr_and_surrounding_whitespace() {
        let msg = parse_incoming(
            " {\"v\":1,\"type\":\"evt\",\"event\":\"toast\",\"data\":{\"level\":\"info\"}}\r",
        )
        .unwrap();
        match msg {
            IncomingMessage::Event(ev) => {
                assert_eq!(ev.event, "toast");
                assert_eq!(ev.data["level"], "info");
            }
            _ => panic!("expected event"),
        }
    }

    #[test]
    fn rejects_bad_json_and_unknown_messages() {
        assert!(parse_incoming("not json")
            .unwrap_err()
            .contains("invalid JSON"));
        assert!(parse_incoming("[1,2,3]")
            .unwrap_err()
            .contains("not a JSON object"));
        assert!(parse_incoming(r#"{"v":1,"type":"weird"}"#)
            .unwrap_err()
            .contains("unknown message type"));
        assert!(
            parse_incoming(r#"{"v":2,"type":"evt","event":"x","data":{}}"#)
                .unwrap_err()
                .contains("unsupported protocol version")
        );
        assert!(parse_incoming(r#"{"v":1,"type":"res","id":"1","ok":true}"#)
            .unwrap_err()
            .contains("missing field `result`"));
        assert!(
            parse_incoming(r#"{"v":1,"type":"evt","event":"x","data":[]}"#)
                .unwrap_err()
                .contains("must be an object")
        );
    }

    #[test]
    fn state_defaults_and_roundtrip() {
        let state: State = serde_json::from_value(json!({})).unwrap();
        assert_eq!(state, State::default());
        assert_eq!(state.stage, "idle");
        assert_eq!(state.workflow_mode, "review");

        let value = json!({
            "busy": true,
            "stage": "transcribing",
            "task_id": "a1b2c3d4",
            "source": "C:\\media\\demo.mp4",
            "video_path": "C:\\media\\demo.mp4",
            "subtitle_path": null,
            "subtitle_loaded": false,
            "subtitle_processing": false,
            "output_paths": ["C:\\out.srt"],
            "workflow_mode": "auto",
            "batch_active": false
        });
        let parsed: State = serde_json::from_value(value).unwrap();
        assert!(parsed.busy);
        assert_eq!(parsed.task_id.as_deref(), Some("a1b2c3d4"));
        assert_eq!(parsed.output_paths.len(), 1);
    }
}

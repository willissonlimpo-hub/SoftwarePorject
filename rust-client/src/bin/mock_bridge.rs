use serde_json::{json, Value};
use std::io::{self, BufRead, Write};

fn send(out: &mut impl Write, value: Value) -> bool {
    match serde_json::to_string(&value) {
        Ok(line) => {
            if writeln!(out, "{line}").is_err() {
                return false;
            }
            out.flush().is_ok()
        }
        Err(_) => false,
    }
}

fn main() {
    let mode = std::env::args()
        .nth(1)
        .unwrap_or_else(|| "normal".to_string());
    eprintln!("mock bridge started (mode={mode})");
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = stdout.lock();

    for line in stdin.lock().lines() {
        let line = match line {
            Ok(line) => line,
            Err(_) => break,
        };
        if line.trim().is_empty() {
            continue;
        }
        let request: Value = match serde_json::from_str(&line) {
            Ok(value) => value,
            Err(_) => {
                let _ = send(
                    &mut out,
                    json!({
                        "v": 1,
                        "type": "res",
                        "id": null,
                        "ok": false,
                        "error": {"code": "BAD_REQUEST", "message": "invalid json"}
                    }),
                );
                continue;
            }
        };
        let id = request.get("id").cloned().unwrap_or(Value::Null);
        let method = request
            .get("method")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let params = request.get("params").cloned().unwrap_or_else(|| json!({}));

        if mode == "bad_lines" && method == "app.ping" {
            let _ = writeln!(out);
            let _ = writeln!(out, "not json");
            let _ = writeln!(out, r#"{{"v":1,"type":"weird","x":1}}"#);
            let _ = writeln!(out, r#"{{"v":2,"type":"evt","event":"x","data":{{}}}}"#);
            let _ = writeln!(
                out,
                r#"{{"v":1,"type":"res","id":null,"ok":false,"error":{{"code":"BAD_REQUEST","message":"bad line"}}}}"#
            );
            let _ = out.flush();
        }

        match method.as_str() {
            "app.hello" => {
                if mode == "exit_on_hello" {
                    eprintln!("mock stderr failure");
                    let _ = out.flush();
                    std::process::exit(3);
                }
                let response = json!({
                    "v": 1,
                    "type": "res",
                    "id": id,
                    "ok": true,
                    "result": {
                        "protocol_version": 1,
                        "app_version": "mock-0.1",
                        "platform": "win32",
                        "capabilities": ["config", "workflow"],
                        "state": {
                            "busy": false,
                            "stage": "idle",
                            "task_id": null,
                            "source": null,
                            "video_path": null,
                            "subtitle_path": null,
                            "subtitle_loaded": false,
                            "subtitle_processing": false,
                            "output_paths": [],
                            "workflow_mode": "review",
                            "batch_active": false
                        }
                    }
                });
                if !send(&mut out, response) {
                    break;
                }
                let _ = send(
                    &mut out,
                    json!({
                        "v": 1,
                        "type": "evt",
                        "event": "toast",
                        "data": {"level": "info", "title": "mock", "message": "hello"}
                    }),
                );
            }
            "app.ping" => {
                let nonce = params.get("nonce").cloned();
                let mut result = json!({"pong": true, "time_ms": 123});
                if let Some(nonce) = nonce {
                    result["nonce"] = nonce;
                }
                if !send(
                    &mut out,
                    json!({
                        "v": 1,
                        "type": "res",
                        "id": id,
                        "ok": true,
                        "result": result
                    }),
                ) {
                    break;
                }
            }
            "config.get" => {
                if !send(
                    &mut out,
                    json!({
                        "v": 1,
                        "type": "res",
                        "id": id,
                        "ok": true,
                        "result": {
                            "values": {"need_translate": true, "target_language": "简体中文"},
                            "revision": 1
                        }
                    }),
                ) {
                    break;
                }
            }
            "config.set" => {
                let values = params.get("values").cloned().unwrap_or_else(|| json!({}));
                let result_values = values.clone();
                if !send(
                    &mut out,
                    json!({
                        "v": 1,
                        "type": "res",
                        "id": id,
                        "ok": true,
                        "result": {
                            "values": result_values,
                            "changed": ["need_translate"],
                            "revision": 2,
                            "restart_required": false
                        }
                    }),
                ) {
                    break;
                }
                let _ = send(
                    &mut out,
                    json!({
                        "v": 1,
                        "type": "evt",
                        "event": "config.changed",
                        "data": {
                            "values": values,
                            "changed": ["need_translate"],
                            "source": "rust",
                            "revision": 2
                        }
                    }),
                );
            }
            "app.shutdown" => {
                if mode == "ignore_shutdown" {
                    eprintln!("mock ignoring shutdown");
                    continue;
                }
                let _ = send(
                    &mut out,
                    json!({
                        "v": 1,
                        "type": "res",
                        "id": id,
                        "ok": true,
                        "result": {"bye": true}
                    }),
                );
                break;
            }
            "state.get" => {
                if !send(
                    &mut out,
                    json!({
                        "v": 1,
                        "type": "res",
                        "id": id,
                        "ok": true,
                        "result": {
                            "state": {
                                "busy": false,
                                "stage": "idle",
                                "task_id": null,
                                "source": null,
                                "video_path": null,
                                "subtitle_path": null,
                                "subtitle_loaded": false,
                                "subtitle_processing": false,
                                "output_paths": [],
                                "workflow_mode": "review",
                                "batch_active": false
                            }
                        }
                    }),
                ) {
                    break;
                }
            }
            _ => {
                let _ = send(
                    &mut out,
                    json!({
                        "v": 1,
                        "type": "res",
                        "id": id,
                        "ok": false,
                        "error": {"code": "UNKNOWN_METHOD", "message": "unsupported method"}
                    }),
                );
            }
        }
    }
}

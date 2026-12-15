use crate::app::{Action, ConnectionState, Controller};
use crate::bridge::{BridgeEvent, NoopNotifier, RequestId, Response, PROTOCOL_VERSION};
use crate::ui_temp::state::default_bridge_config;
use serde_json::{json, Map, Value};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant};

const HELLO_TIMEOUT: Duration = Duration::from_secs(30);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(8);
const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(6);
const POLL_INTERVAL: Duration = Duration::from_millis(10);

pub fn run_smoke() -> Result<String, String> {
    let started = Instant::now();
    let notifier: Arc<dyn crate::bridge::Notifier> = Arc::new(NoopNotifier);
    let mut controller = Controller::spawn(default_bridge_config(), notifier)
        .map_err(|err| format!("启动 Python 桥接子进程失败: {err}"))?;
    eprintln!("[smoke] Qt 桥接子进程已启动");

    controller
        .dispatch(Action::Hello {
            client: Some("temp-egui-smoke/0.1".to_string()),
        })
        .map_err(|err| format!("发送 app.hello 失败: {} {}", err.code, err.message))?;
    wait_ready(&mut controller, HELLO_TIMEOUT)?;
    let hello = controller
        .state()
        .hello_result
        .clone()
        .ok_or_else(|| "app.hello 成功但缺少 hello_result".to_string())?;
    if hello.get("protocol_version").and_then(Value::as_u64) != Some(PROTOCOL_VERSION as u64) {
        return Err(format!(
            "app.hello protocol_version 不匹配: {:?}",
            hello.get("protocol_version")
        ));
    }
    let app_version = hello
        .get("app_version")
        .and_then(Value::as_str)
        .unwrap_or("?")
        .to_string();
    let platform = hello
        .get("platform")
        .and_then(Value::as_str)
        .unwrap_or("?")
        .to_string();
    let capabilities = hello.get("capabilities").cloned().unwrap_or(Value::Null);
    eprintln!(
        "[smoke] app.hello OK: app_version={app_version} platform={platform} capabilities={capabilities}"
    );

    let ping_result = send_and_wait(
        &mut controller,
        Action::Ping {
            nonce: Some("smoke-ping".to_string()),
        },
        "app.ping",
        REQUEST_TIMEOUT,
    )?;
    if ping_result.get("pong") != Some(&json!(true)) {
        return Err(format!("app.ping 未返回 pong: {ping_result}"));
    }
    if ping_result.get("nonce") != Some(&json!("smoke-ping")) {
        return Err(format!("app.ping 未回显 nonce: {ping_result}"));
    }
    eprintln!("[smoke] app.ping OK: {ping_result}");

    let get_result = send_and_wait(
        &mut controller,
        Action::ConfigGet {
            keys: Some(vec!["workflow_mode".to_string()]),
        },
        "config.get",
        REQUEST_TIMEOUT,
    )?;
    let original = get_result
        .get("values")
        .and_then(|values| values.get("workflow_mode"))
        .and_then(Value::as_str)
        .ok_or_else(|| format!("config.get 未返回 workflow_mode: {get_result}"))?
        .to_string();
    if original != "review" && original != "auto" {
        return Err(format!("workflow_mode 值异常: {original}"));
    }
    let revision1 = get_result
        .get("revision")
        .and_then(Value::as_i64)
        .ok_or_else(|| format!("config.get 缺少 revision: {get_result}"))?;
    eprintln!("[smoke] config.get OK: workflow_mode={original} revision={revision1}");

    let target = if original == "review" {
        "auto"
    } else {
        "review"
    };
    let set_id = controller
        .dispatch(Action::ConfigSet {
            values: map_with_workflow_mode(target),
        })
        .map_err(|err| format!("发送 config.set 失败: {} {}", err.code, err.message))?;
    let set_response = wait_for_response(&mut controller, &set_id, REQUEST_TIMEOUT)
        .map_err(|err| format!("等待 config.set 响应失败: {err}"))?;

    let change_check: Result<i64, String> = if set_response.ok {
        let result = set_response
            .result
            .as_ref()
            .ok_or_else(|| "config.set 成功响应缺少 result".to_string());
        result.and_then(|result| {
            let changed = result
                .get("changed")
                .and_then(Value::as_array)
                .map(|items| {
                    items
                        .iter()
                        .filter_map(Value::as_str)
                        .any(|item| item == "workflow_mode")
                })
                .unwrap_or(false);
            if !changed {
                return Err(format!(
                    "config.set 的 changed 未包含 workflow_mode: {result}"
                ));
            }
            let revision2 = result
                .get("revision")
                .and_then(Value::as_i64)
                .ok_or_else(|| format!("config.set 缺少 revision: {result}"))?;
            if revision2 <= revision1 {
                return Err(format!(
                    "config.set revision 未递增: {revision1} -> {revision2}"
                ));
            }
            if controller.state().config_revision != Some(revision2) {
                return Err(format!(
                    "Controller 配置 revision 未同步: expected {revision2}, got {:?}",
                    controller.state().config_revision
                ));
            }
            if controller.state().config.get("workflow_mode") != Some(&json!(target)) {
                return Err(format!(
                    "Controller 配置快照未更新为 {target}: {:?}",
                    controller.state().config.get("workflow_mode")
                ));
            }
            eprintln!(
                "[smoke] config.set OK: workflow_mode {original} -> {target} revision={revision2}"
            );
            Ok(revision2)
        })
    } else {
        Err(format!("config.set 返回错误: {:?}", set_response.error))
    };

    let mut restore_check: Result<Option<i64>, String> = Ok(None);
    if set_response.ok {
        restore_check = restore_original(&mut controller, &original);
    }

    change_check?;
    let revision3 = restore_check?.ok_or_else(|| "未执行配置恢复".to_string())?;
    eprintln!("[smoke] config.set 恢复 OK: workflow_mode -> {original} revision={revision3}");

    let exit = controller.shutdown(SHUTDOWN_TIMEOUT);
    if !exit.success() || exit.code != Some(0) || exit.killed {
        return Err(format!(
            "app.shutdown 后子进程未正常退出 (exit_code=0): {exit:?}"
        ));
    }
    if controller.pending_count() != 0 {
        return Err(format!(
            "关闭后仍有 {} 个未完成请求",
            controller.pending_count()
        ));
    }
    eprintln!("[smoke] app.shutdown OK: exit_code=0");

    Ok(format!(
        "PASS headless-smoke: app_version={app_version} platform={platform} workflow_mode={original}->{target}->{original} revisions={revision1}->{revision3} exit_code=0 elapsed={:.2}s",
        started.elapsed().as_secs_f64()
    ))
}

fn map_with_workflow_mode(mode: &str) -> Map<String, Value> {
    let mut values = Map::new();
    values.insert("workflow_mode".to_string(), json!(mode));
    values
}

fn restore_original(controller: &mut Controller, original: &str) -> Result<Option<i64>, String> {
    let restore_id = controller
        .dispatch(Action::ConfigSet {
            values: map_with_workflow_mode(original),
        })
        .map_err(|err| format!("发送恢复 config.set 失败: {} {}", err.code, err.message))?;
    let response = wait_for_response(controller, &restore_id, REQUEST_TIMEOUT)
        .map_err(|err| format!("等待恢复 config.set 响应失败: {err}"))?;
    if !response.ok {
        return Err(format!(
            "恢复 config.set 返回错误（请手动检查 workflow_mode）: {:?}",
            response.error
        ));
    }
    let result = response
        .result
        .as_ref()
        .ok_or_else(|| "恢复 config.set 响应缺少 result".to_string())?;
    let changed = result
        .get("changed")
        .and_then(Value::as_array)
        .map(|items| {
            items
                .iter()
                .filter_map(Value::as_str)
                .any(|item| item == "workflow_mode")
        })
        .unwrap_or(false);
    if !changed {
        return Err(format!(
            "恢复 config.set 的 changed 未包含 workflow_mode: {result}"
        ));
    }
    let revision = result
        .get("revision")
        .and_then(Value::as_i64)
        .ok_or_else(|| format!("恢复 config.set 缺少 revision: {result}"))?;
    let restored = result
        .get("values")
        .and_then(|values| values.get("workflow_mode"))
        .and_then(Value::as_str);
    if restored != Some(original) {
        return Err(format!("恢复后 workflow_mode 不是 {original}: {result}"));
    }
    if controller.state().config.get("workflow_mode") != Some(&json!(original)) {
        return Err(format!(
            "恢复后 Controller 配置快照不是 {original}: {:?}",
            controller.state().config.get("workflow_mode")
        ));
    }
    Ok(Some(revision))
}

fn wait_ready(controller: &mut Controller, timeout: Duration) -> Result<(), String> {
    let start = Instant::now();
    loop {
        controller.poll();
        let state = controller.state();
        match state.connection {
            ConnectionState::Ready => return Ok(()),
            ConnectionState::Failed | ConnectionState::Exited => {
                return Err(format!(
                    "app.hello 握手失败: last_error={:?} last_exit={:?}",
                    state.last_error, state.last_exit
                ));
            }
            _ => {}
        }
        if start.elapsed() > timeout {
            return Err(format!(
                "等待 app.hello 握手超时 ({}s): last_error={:?}",
                timeout.as_secs(),
                state.last_error
            ));
        }
        thread::sleep(POLL_INTERVAL);
    }
}

fn send_and_wait(
    controller: &mut Controller,
    action: Action,
    method: &str,
    timeout: Duration,
) -> Result<Value, String> {
    let id = controller
        .dispatch(action)
        .map_err(|err| format!("发送 {method} 失败: {} {}", err.code, err.message))?;
    let response = wait_for_response(controller, &id, timeout)
        .map_err(|err| format!("等待 {method} 响应失败: {err}"))?;
    if !response.ok {
        return Err(format!("{method} 返回错误: {:?}", response.error));
    }
    response
        .result
        .ok_or_else(|| format!("{method} 成功响应缺少 result"))
}

fn wait_for_response(
    controller: &mut Controller,
    target: &RequestId,
    timeout: Duration,
) -> Result<Response, String> {
    let start = Instant::now();
    loop {
        for event in controller.poll() {
            if let BridgeEvent::Response(response) = event {
                if response.id.as_ref() == Some(target) {
                    return Ok(response);
                }
            }
        }
        let state = controller.state();
        if state.connection == ConnectionState::Exited
            || state.connection == ConnectionState::Failed
        {
            return Err(format!(
                "子进程提前退出/失败: last_error={:?} last_exit={:?}",
                state.last_error, state.last_exit
            ));
        }
        if start.elapsed() > timeout {
            return Err(format!(
                "等待响应 #{target} 超时 ({}s): pending={} last_error={:?}",
                timeout.as_secs(),
                controller.pending_count(),
                state.last_error
            ));
        }
        thread::sleep(POLL_INTERVAL);
    }
}

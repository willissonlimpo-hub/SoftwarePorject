use super::page_workflow::PreparedInfo;
use super::store::GlassStore;
use crate::app::{Action, ConnectionState};
use crate::bridge::{BridgeEvent, NoopNotifier, Notifier, RequestId, Response, PROTOCOL_VERSION};
use serde_json::{json, Map, Value};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, Instant};

const HELLO_TIMEOUT: Duration = Duration::from_secs(30);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(8);
const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(6);
const POLL_INTERVAL: Duration = Duration::from_millis(10);

pub fn run_bridge_smoke() -> Result<String, String> {
    let started = Instant::now();
    let notifier: Arc<dyn Notifier> = Arc::new(NoopNotifier);
    let mut store = GlassStore::spawn(notifier);
    if let Some(err) = store.spawn_error.clone() {
        return Err(err);
    }

    let outcome = smoke_inner(&mut store);
    let exit = store.shutdown(SHUTDOWN_TIMEOUT);
    let summary = outcome?;
    let info = exit.ok_or_else(|| "app.shutdown 未返回退出信息".to_string())?;
    if !info.success() || info.code != Some(0) || info.killed {
        return Err(format!(
            "app.shutdown 后子进程未正常退出 (exit_code=0): {info:?}"
        ));
    }
    if store.pending_count() != 0 {
        return Err(format!("关闭后仍有 {} 个未完成请求", store.pending_count()));
    }
    Ok(format!(
        "{summary} exit_code=0 elapsed={:.2}s",
        started.elapsed().as_secs_f64()
    ))
}

fn smoke_inner(store: &mut GlassStore) -> Result<String, String> {
    wait_ready(store, HELLO_TIMEOUT)?;
    let hello = store
        .app_state()
        .and_then(|state| state.hello_result.clone())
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

    let ping_id = store
        .dispatch(Action::Ping {
            nonce: Some("glass-smoke-ping".to_string()),
        })
        .map_err(|err| format!("发送 app.ping 失败: {err}"))?;
    let ping = expect_ok(store, &ping_id, "app.ping")?;
    if ping.get("pong") != Some(&json!(true)) {
        return Err(format!("app.ping 未返回 pong: {ping}"));
    }
    if ping.get("nonce") != Some(&json!("glass-smoke-ping")) {
        return Err(format!("app.ping 未回显 nonce: {ping}"));
    }

    let prepare_id = store
        .dispatch(Action::RawRequest {
            method: "workflow.prepare".to_string(),
            params: json!({"source": "https://example.invalid/demo.mp4"}),
        })
        .map_err(|err| format!("发送 workflow.prepare 失败: {err}"))?;
    let prepared = expect_ok(store, &prepare_id, "workflow.prepare")?;
    let prepared_info = PreparedInfo::from_value(&prepared)
        .map_err(|err| format!("无法解析 workflow.prepare 结果: {err}"))?;
    if prepared_info.kind != "url" || !prepared_info.ready {
        return Err(format!("workflow.prepare 返回非预期结果: {prepared}"));
    }

    let get_id = store
        .dispatch(Action::ConfigGet {
            keys: Some(vec!["workflow_mode".to_string()]),
        })
        .map_err(|err| format!("发送 config.get 失败: {err}"))?;
    let get = expect_ok(store, &get_id, "config.get")?;
    let revision1 = get
        .get("revision")
        .and_then(Value::as_i64)
        .ok_or_else(|| format!("config.get 缺少 revision: {get}"))?;
    let original = get
        .get("values")
        .and_then(|values| values.get("workflow_mode"))
        .and_then(Value::as_str)
        .map(str::to_string);

    let Some(original) = original else {
        return Ok(format!(
            "PASS glass-bridge-smoke: app_version={app_version} platform={platform} capabilities={capabilities} ping=ok prepare=ok workflow_mode=缺失(只读检查,未写入) revision={revision1}"
        ));
    };
    let target = match original.as_str() {
        "review" => "auto",
        "auto" => "review",
        other => {
            return Ok(format!(
                "PASS glass-bridge-smoke: app_version={app_version} platform={platform} capabilities={capabilities} ping=ok prepare=ok workflow_mode={other}(未知值,只读检查,未写入) revision={revision1}"
            ));
        }
    };

    let set_id = store
        .dispatch(Action::ConfigSet {
            values: map_with_workflow_mode(target),
        })
        .map_err(|err| format!("发送 config.set 失败: {err}"))?;
    let set_response = wait_for_response(store, &set_id, REQUEST_TIMEOUT)
        .map_err(|err| format!("等待 config.set 响应失败: {err}"))?;
    if !set_response.ok {
        return Err(format!("config.set 返回错误: {:?}", set_response.error));
    }
    let change_check = validate_set(store, &set_response, target, Some(revision1));
    let restore_check = restore_original(store, &original);
    let revision2 = change_check?;
    let revision3 = restore_check?;

    Ok(format!(
        "PASS glass-bridge-smoke: app_version={app_version} platform={platform} capabilities={capabilities} ping=ok prepare=ok workflow_mode={original}->{target}->{original} revisions={revision1}->{revision2}->{revision3}"
    ))
}

fn map_with_workflow_mode(mode: &str) -> Map<String, Value> {
    let mut values = Map::new();
    values.insert("workflow_mode".to_string(), json!(mode));
    values
}

fn validate_set(
    store: &GlassStore,
    response: &Response,
    expected: &str,
    require_higher_than: Option<i64>,
) -> Result<i64, String> {
    let result = response
        .result
        .as_ref()
        .ok_or_else(|| "config.set 成功响应缺少 result".to_string())?;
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
    let revision = result
        .get("revision")
        .and_then(Value::as_i64)
        .ok_or_else(|| format!("config.set 缺少 revision: {result}"))?;
    if let Some(previous) = require_higher_than {
        if revision <= previous {
            return Err(format!(
                "config.set revision 未递增: {previous} -> {revision}"
            ));
        }
    }
    let state = store
        .app_state()
        .ok_or_else(|| "后台服务状态不可用".to_string())?;
    if state.config_revision != Some(revision) {
        return Err(format!(
            "Controller 配置 revision 未同步: expected {revision}, got {:?}",
            state.config_revision
        ));
    }
    if state.config.get("workflow_mode") != Some(&json!(expected)) {
        return Err(format!(
            "Controller 配置快照未更新为 {expected}: {:?}",
            state.config.get("workflow_mode")
        ));
    }
    Ok(revision)
}

fn restore_original(store: &mut GlassStore, original: &str) -> Result<i64, String> {
    let restore_id = store
        .dispatch(Action::ConfigSet {
            values: map_with_workflow_mode(original),
        })
        .map_err(|err| format!("发送恢复 config.set 失败: {err}"))?;
    let response = wait_for_response(store, &restore_id, REQUEST_TIMEOUT)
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
    let restored = result
        .get("values")
        .and_then(|values| values.get("workflow_mode"))
        .and_then(Value::as_str);
    if restored != Some(original) {
        return Err(format!("恢复后 workflow_mode 不是 {original}: {result}"));
    }
    let revision = validate_set(store, &response, original, None)?;
    let state = store
        .app_state()
        .ok_or_else(|| "后台服务状态不可用".to_string())?;
    if state.config.get("workflow_mode") != Some(&json!(original)) {
        return Err(format!(
            "恢复后 Controller 配置快照不是 {original}: {:?}",
            state.config.get("workflow_mode")
        ));
    }
    Ok(revision)
}

fn wait_ready(store: &mut GlassStore, timeout: Duration) -> Result<(), String> {
    let start = Instant::now();
    loop {
        store.poll();
        let state = store
            .app_state()
            .ok_or_else(|| "后台服务未启动".to_string())?;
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

fn expect_ok(store: &mut GlassStore, id: &RequestId, method: &str) -> Result<Value, String> {
    let response = wait_for_response(store, id, REQUEST_TIMEOUT)
        .map_err(|err| format!("等待 {method} 响应失败: {err}"))?;
    if !response.ok {
        return Err(format!("{method} 返回错误: {:?}", response.error));
    }
    response
        .result
        .ok_or_else(|| format!("{method} 成功响应缺少 result"))
}

fn wait_for_response(
    store: &mut GlassStore,
    target: &RequestId,
    timeout: Duration,
) -> Result<Response, String> {
    let start = Instant::now();
    loop {
        for event in store.poll() {
            if let BridgeEvent::Response(response) = event {
                if response.id.as_ref() == Some(target) {
                    return Ok(response);
                }
            }
        }
        let state = store
            .app_state()
            .ok_or_else(|| "后台服务未启动".to_string())?;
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
                store.pending_count(),
                state.last_error
            ));
        }
        thread::sleep(POLL_INTERVAL);
    }
}

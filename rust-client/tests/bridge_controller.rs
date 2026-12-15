use rust_client::{Action, BridgeConfig, BridgeEvent, ConnectionState, Controller, Notifier};
use serde_json::{json, Map, Value};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

struct CountingNotifier {
    count: AtomicUsize,
}

impl Notifier for CountingNotifier {
    fn notify(&self) {
        self.count.fetch_add(1, Ordering::SeqCst);
    }
}

fn config(mode: &str) -> BridgeConfig {
    let mut config = BridgeConfig::new(env!("CARGO_BIN_EXE_mock_bridge"));
    config.args.push(mode.to_string());
    config
}

fn wait_until<F: FnMut() -> bool>(timeout: Duration, mut check: F) -> bool {
    let start = Instant::now();
    loop {
        if check() {
            return true;
        }
        if start.elapsed() > timeout {
            return false;
        }
        std::thread::sleep(Duration::from_millis(10));
    }
}

#[test]
fn handshake_ping_config_event_and_shutdown() {
    let notifier = Arc::new(CountingNotifier {
        count: AtomicUsize::new(0),
    });
    let notifier_dyn: Arc<dyn Notifier> = notifier.clone();
    let mut controller = Controller::spawn(config("normal"), notifier_dyn).unwrap();
    assert_eq!(controller.state().connection, ConnectionState::Starting);

    let hello_id = controller
        .dispatch(Action::Hello {
            client: Some("rust-client-test/0.1".into()),
        })
        .unwrap();
    assert_eq!(hello_id.0, "1");
    assert_eq!(controller.pending_count(), 1);
    assert_eq!(controller.state().connection, ConnectionState::Handshaking);

    let ready = wait_until(Duration::from_secs(5), || {
        controller.poll();
        controller.state().connection == ConnectionState::Ready
            && controller.state().last_toast.is_some()
    });
    assert!(ready, "handshake did not complete");
    assert_eq!(controller.pending_count(), 0);
    assert_eq!(controller.state().state.stage, "idle");
    assert_eq!(
        controller.state().hello_result.as_ref().unwrap()["app_version"],
        "mock-0.1"
    );
    assert_eq!(
        controller.state().last_toast.as_ref().unwrap()["message"],
        "hello"
    );
    assert!(notifier.count.load(Ordering::SeqCst) >= 2);

    let ping_id = controller
        .dispatch(Action::Ping {
            nonce: Some("n1".into()),
        })
        .unwrap();
    let mut ping_result = None;
    let pinged = wait_until(Duration::from_secs(5), || {
        for event in controller.poll() {
            if let BridgeEvent::Response(response) = event {
                if response.id.as_ref() == Some(&ping_id) {
                    ping_result = response.result.clone();
                    return true;
                }
            }
        }
        false
    });
    assert!(pinged, "ping response not received");
    assert_eq!(ping_result.unwrap()["nonce"], "n1");
    assert_eq!(controller.pending_count(), 0);

    let _get_id = controller
        .dispatch(Action::ConfigGet { keys: None })
        .unwrap();
    let got = wait_until(Duration::from_secs(5), || {
        controller.poll();
        controller.pending_count() == 0
            && controller.state().config.get("need_translate") == Some(&Value::Bool(true))
    });
    assert!(got, "config.get did not update state");
    assert_eq!(controller.state().config_revision, Some(1));

    let mut values = Map::new();
    values.insert("need_translate".into(), Value::Bool(false));
    values.insert("target_language".into(), json!("English"));
    let _set_id = controller.dispatch(Action::ConfigSet { values }).unwrap();
    let set = wait_until(Duration::from_secs(5), || {
        controller.poll();
        controller.pending_count() == 0
            && controller.state().config_revision == Some(2)
            && controller.state().config.get("need_translate") == Some(&Value::Bool(false))
            && controller.state().config.get("target_language") == Some(&json!("English"))
    });
    assert!(set, "config.set response/event not applied");

    let ping2 = controller.dispatch(Action::Ping { nonce: None }).unwrap();
    assert_eq!(ping2.0, "5");

    let started = Instant::now();
    let exit = controller.shutdown(Duration::from_secs(5));
    assert!(exit.success(), "unexpected exit info: {exit:?}");
    assert_eq!(exit.code, Some(0));
    assert!(!exit.killed);
    assert!(started.elapsed() < Duration::from_secs(3));
    assert_eq!(controller.state().connection, ConnectionState::Exited);
    assert!(controller.state().last_exit.is_some());
    assert!(controller.state().last_error.is_none());
    assert_eq!(controller.pending_count(), 0);
}

#[test]
fn child_exit_fails_pending_with_child_exited() {
    let notifier = Arc::new(CountingNotifier {
        count: AtomicUsize::new(0),
    });
    let mut controller = Controller::spawn(config("exit_on_hello"), notifier.clone()).unwrap();
    controller.dispatch(Action::Hello { client: None }).unwrap();
    assert_eq!(controller.pending_count(), 1);

    let done = wait_until(Duration::from_secs(5), || {
        controller.poll();
        controller.state().last_exit.is_some()
    });
    assert!(done, "child exit not observed");
    assert_eq!(controller.pending_count(), 0);
    assert_eq!(controller.state().connection, ConnectionState::Exited);
    let exit = controller.state().last_exit.clone().unwrap();
    assert_eq!(exit.code, Some(3));
    assert!(exit
        .stderr_tail
        .iter()
        .any(|line| line.contains("mock stderr failure")));
    let error = controller.state().last_error.clone().unwrap();
    assert_eq!(error.code, "CHILD_EXITED");
    assert!(notifier.count.load(Ordering::SeqCst) >= 2);

    let err = controller
        .dispatch(Action::Ping { nonce: None })
        .unwrap_err();
    assert_eq!(err.code, "CHILD_EXITED");
}

#[test]
fn bad_lines_are_reported_without_panic() {
    let notifier = Arc::new(CountingNotifier {
        count: AtomicUsize::new(0),
    });
    let mut controller = Controller::spawn(config("bad_lines"), notifier).unwrap();
    controller.dispatch(Action::Hello { client: None }).unwrap();
    assert!(wait_until(Duration::from_secs(5), || {
        controller.poll();
        controller.state().connection == ConnectionState::Ready
    }));

    let _ping = controller.dispatch(Action::Ping { nonce: None }).unwrap();
    let mut protocol_errors = 0;
    let mut saw_null_id_response = false;
    let mut saw_ping_ok = false;
    let finished = wait_until(Duration::from_secs(5), || {
        for event in controller.poll() {
            match event {
                BridgeEvent::ProtocolError(_) => protocol_errors += 1,
                BridgeEvent::Response(response) if response.id.is_none() => {
                    saw_null_id_response = true;
                }
                BridgeEvent::Response(response) if response.ok => saw_ping_ok = true,
                _ => {}
            }
        }
        controller.pending_count() == 0 && saw_ping_ok
    });
    assert!(finished, "ping after bad lines did not complete");
    assert_eq!(protocol_errors, 3);
    assert!(saw_null_id_response);
    assert!(saw_ping_ok);
    let error = controller.state().last_error.clone().unwrap();
    assert_eq!(error.code, "BAD_REQUEST");

    let exit = controller.shutdown(Duration::from_secs(5));
    assert!(exit.success(), "shutdown after bad lines failed: {exit:?}");
}

#[test]
fn shutdown_kills_child_after_timeout() {
    let mut controller = Controller::spawn(
        config("ignore_shutdown"),
        Arc::new(CountingNotifier {
            count: AtomicUsize::new(0),
        }),
    )
    .unwrap();
    controller.dispatch(Action::Hello { client: None }).unwrap();
    assert!(wait_until(Duration::from_secs(5), || {
        controller.poll();
        controller.state().connection == ConnectionState::Ready
    }));

    let started = Instant::now();
    let exit = controller.shutdown(Duration::from_millis(150));
    let elapsed = started.elapsed();
    assert!(exit.killed);
    assert!(elapsed >= Duration::from_millis(140));
    assert!(elapsed < Duration::from_secs(3));
    assert!(controller.state().last_exit.is_some());
    assert_eq!(controller.state().connection, ConnectionState::Exited);
    assert!(controller.state().last_error.is_some());
}

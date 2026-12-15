use super::protocol::{parse_incoming, IncomingMessage, Request, RequestId};
use serde_json::Value;
use std::collections::VecDeque;
use std::fs::OpenOptions;
use std::io::{self, BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{self, Receiver, Sender, TryRecvError};
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::Duration;

const MAX_STDERR_LINES: usize = 50;
const IO_DRAIN_TIMEOUT: Duration = Duration::from_millis(500);
const EXIT_POLL_INTERVAL: Duration = Duration::from_millis(15);

pub trait Notifier: Send + Sync {
    fn notify(&self);
}

impl<F: Fn() + Send + Sync> Notifier for F {
    fn notify(&self) {
        self();
    }
}

#[derive(Debug, Default)]
pub struct NoopNotifier;

impl Notifier for NoopNotifier {
    fn notify(&self) {}
}

#[derive(Debug, Clone)]
pub struct BridgeConfig {
    pub program: String,
    pub args: Vec<String>,
    pub cwd: Option<PathBuf>,
    pub env: Vec<(String, String)>,
    pub stderr_log: Option<PathBuf>,
}

impl BridgeConfig {
    pub fn new(program: impl Into<String>) -> Self {
        Self {
            program: program.into(),
            args: Vec::new(),
            cwd: None,
            env: Vec::new(),
            stderr_log: None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ExitInfo {
    pub code: Option<i32>,
    pub stderr_tail: Vec<String>,
    pub killed: bool,
    pub error: Option<String>,
}

impl ExitInfo {
    pub fn success(&self) -> bool {
        self.code == Some(0) && self.error.is_none()
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum BridgeEvent {
    Response(super::protocol::Response),
    Event(super::protocol::Event),
    ProtocolError(String),
    Eof,
    Exited(ExitInfo),
}

type ExitSlot = Arc<(Mutex<Option<ExitInfo>>, Condvar)>;
type DoneFlag = Arc<(Mutex<bool>, Condvar)>;

pub struct BridgeClient {
    next_id: AtomicU64,
    stdin: Mutex<Option<ChildStdin>>,
    events: Receiver<BridgeEvent>,
    child: Arc<Mutex<Child>>,
    exit_state: ExitSlot,
    killed: Arc<AtomicBool>,
    shutdown_sent: AtomicBool,
    stderr_tail: Arc<Mutex<VecDeque<String>>>,
}

impl BridgeClient {
    pub fn spawn(config: BridgeConfig, notifier: Arc<dyn Notifier>) -> io::Result<Self> {
        let mut cmd = Command::new(&config.program);
        cmd.args(&config.args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        if let Some(cwd) = &config.cwd {
            cmd.current_dir(cwd);
        }
        for (key, value) in &config.env {
            cmd.env(key, value);
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        let mut child = cmd.spawn()?;
        let stdin = child
            .stdin
            .take()
            .ok_or_else(|| io::Error::new(io::ErrorKind::Other, "无法打开子进程 stdin"))?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| io::Error::new(io::ErrorKind::Other, "无法打开子进程 stdout"))?;
        let stderr = child
            .stderr
            .take()
            .ok_or_else(|| io::Error::new(io::ErrorKind::Other, "无法打开子进程 stderr"))?;

        let log_file = match &config.stderr_log {
            Some(path) => match OpenOptions::new().create(true).append(true).open(path) {
                Ok(file) => Some(file),
                Err(err) => {
                    eprintln!("[bridge] 无法打开 stderr 日志文件 {path:?}: {err}");
                    None
                }
            },
            None => None,
        };

        let (tx, rx) = mpsc::channel();
        let child = Arc::new(Mutex::new(child));
        let exit_state: ExitSlot = Arc::new((Mutex::new(None), Condvar::new()));
        let killed = Arc::new(AtomicBool::new(false));
        let stderr_tail = Arc::new(Mutex::new(VecDeque::new()));
        let stdout_done: DoneFlag = Arc::new((Mutex::new(false), Condvar::new()));
        let stderr_done: DoneFlag = Arc::new((Mutex::new(false), Condvar::new()));

        {
            let tx = tx.clone();
            let notifier = Arc::clone(&notifier);
            let stdout_done = Arc::clone(&stdout_done);
            thread::spawn(move || {
                read_stdout(stdout, &tx, &notifier);
                let _ = tx.send(BridgeEvent::Eof);
                notifier.notify();
                mark_done(&stdout_done);
            });
        }

        {
            let tail = Arc::clone(&stderr_tail);
            let stderr_done = Arc::clone(&stderr_done);
            thread::spawn(move || {
                drain_stderr(stderr, log_file, tail);
                mark_done(&stderr_done);
            });
        }

        {
            let child = Arc::clone(&child);
            let exit_state = Arc::clone(&exit_state);
            let killed = Arc::clone(&killed);
            let stderr_tail = Arc::clone(&stderr_tail);
            let stdout_done = Arc::clone(&stdout_done);
            let stderr_done = Arc::clone(&stderr_done);
            thread::spawn(move || {
                let (code, error) = loop {
                    let result = {
                        let mut guard = child.lock().unwrap_or_else(|e| e.into_inner());
                        guard.try_wait()
                    };
                    match result {
                        Ok(Some(status)) => break (status.code(), None),
                        Ok(None) => thread::sleep(EXIT_POLL_INTERVAL),
                        Err(err) => break (None, Some(format!("等待子进程失败: {err}"))),
                    }
                };
                wait_done(&stdout_done, IO_DRAIN_TIMEOUT);
                wait_done(&stderr_done, IO_DRAIN_TIMEOUT);
                let info = ExitInfo {
                    code,
                    stderr_tail: snapshot_tail(&stderr_tail),
                    killed: killed.load(Ordering::SeqCst),
                    error,
                };
                let _ = tx.send(BridgeEvent::Exited(info.clone()));
                notifier.notify();
                let (lock, cv) = &*exit_state;
                let mut slot = lock.lock().unwrap_or_else(|e| e.into_inner());
                *slot = Some(info);
                cv.notify_all();
            });
        }

        Ok(Self {
            next_id: AtomicU64::new(1),
            stdin: Mutex::new(Some(stdin)),
            events: rx,
            child,
            exit_state,
            killed,
            shutdown_sent: AtomicBool::new(false),
            stderr_tail,
        })
    }

    pub fn request(&self, method: &str, params: Value) -> io::Result<RequestId> {
        let number = self.next_id.fetch_add(1, Ordering::SeqCst);
        let id = RequestId::new(number.to_string());
        let request = Request::new(id.clone(), method, params);
        let line = serde_json::to_string(&request)
            .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;

        let write_result = {
            let mut guard = self.stdin.lock().unwrap_or_else(|e| e.into_inner());
            match guard.as_mut() {
                Some(stdin) => stdin
                    .write_all(line.as_bytes())
                    .and_then(|_| stdin.write_all(b"\n"))
                    .and_then(|_| stdin.flush()),
                None => Err(io::Error::new(
                    io::ErrorKind::NotConnected,
                    "bridge stdin 已关闭",
                )),
            }
        };

        if let Err(err) = write_result {
            let mut guard = self.stdin.lock().unwrap_or_else(|e| e.into_inner());
            *guard = None;
            return Err(err);
        }

        if method == "app.shutdown" {
            self.shutdown_sent.store(true, Ordering::SeqCst);
        }
        Ok(id)
    }

    pub fn try_recv(&self) -> Result<BridgeEvent, TryRecvError> {
        self.events.try_recv()
    }

    pub fn recv_timeout(&self, timeout: Duration) -> Result<BridgeEvent, mpsc::RecvTimeoutError> {
        self.events.recv_timeout(timeout)
    }

    pub fn exit_info(&self) -> Option<ExitInfo> {
        let (lock, _) = &*self.exit_state;
        lock.lock().unwrap_or_else(|e| e.into_inner()).clone()
    }

    pub fn stderr_tail(&self) -> Vec<String> {
        snapshot_tail(&self.stderr_tail)
    }

    pub fn shutdown(&self, timeout: Duration) -> ExitInfo {
        if self.exit_info().is_none() && !self.shutdown_sent.load(Ordering::SeqCst) {
            let _ = self.request("app.shutdown", serde_json::json!({}));
        }

        if let Some(info) = self.wait_for_exit(timeout) {
            self.close_stdin();
            return info;
        }

        self.killed.store(true, Ordering::SeqCst);
        {
            let mut child = self.child.lock().unwrap_or_else(|e| e.into_inner());
            let _ = child.kill();
        }
        let info = self
            .wait_for_exit(Duration::from_secs(2))
            .unwrap_or_else(|| ExitInfo {
                code: None,
                stderr_tail: self.stderr_tail(),
                killed: true,
                error: Some("等待子进程退出超时".to_string()),
            });
        self.close_stdin();
        info
    }

    fn wait_for_exit(&self, timeout: Duration) -> Option<ExitInfo> {
        let (lock, cv) = &*self.exit_state;
        let guard = lock.lock().unwrap_or_else(|e| e.into_inner());
        if guard.is_some() {
            return guard.clone();
        }
        let (guard, _) = cv
            .wait_timeout_while(guard, timeout, |slot| slot.is_none())
            .unwrap_or_else(|e| e.into_inner());
        guard.clone()
    }

    fn close_stdin(&self) {
        let mut guard = self.stdin.lock().unwrap_or_else(|e| e.into_inner());
        *guard = None;
    }
}

impl Drop for BridgeClient {
    fn drop(&mut self) {
        self.close_stdin();
        if self.exit_info().is_none() {
            let mut child = self.child.lock().unwrap_or_else(|e| e.into_inner());
            let _ = child.kill();
        }
    }
}

fn read_stdout(stdout: impl io::Read, tx: &Sender<BridgeEvent>, notifier: &Arc<dyn Notifier>) {
    let mut reader = BufReader::new(stdout);
    let mut buf = Vec::new();
    loop {
        buf.clear();
        match reader.read_until(b'\n', &mut buf) {
            Ok(0) => break,
            Ok(_) => {
                while matches!(buf.last(), Some(b'\n') | Some(b'\r')) {
                    buf.pop();
                }
                let text = match std::str::from_utf8(&buf) {
                    Ok(text) => text,
                    Err(err) => {
                        emit(
                            tx,
                            notifier,
                            BridgeEvent::ProtocolError(format!("协议行不是有效 UTF-8: {err}")),
                        );
                        continue;
                    }
                };
                if text.trim().is_empty() {
                    continue;
                }
                let event = match parse_incoming(text) {
                    Ok(IncomingMessage::Response(response)) => BridgeEvent::Response(response),
                    Ok(IncomingMessage::Event(event)) => BridgeEvent::Event(event),
                    Err(err) => BridgeEvent::ProtocolError(format!("解析协议消息失败: {err}")),
                };
                emit(tx, notifier, event);
            }
            Err(err) => {
                emit(
                    tx,
                    notifier,
                    BridgeEvent::ProtocolError(format!("读取子进程 stdout 失败: {err}")),
                );
                break;
            }
        }
    }
}

fn drain_stderr(
    stderr: impl io::Read,
    mut log_file: Option<std::fs::File>,
    tail: Arc<Mutex<VecDeque<String>>>,
) {
    let mut reader = BufReader::new(stderr);
    let mut buf = Vec::new();
    loop {
        buf.clear();
        match reader.read_until(b'\n', &mut buf) {
            Ok(0) => break,
            Ok(_) => {
                let text = String::from_utf8_lossy(&buf);
                let line = text.trim_end_matches(['\r', '\n']).to_string();
                {
                    let mut guard = tail.lock().unwrap_or_else(|e| e.into_inner());
                    if guard.len() >= MAX_STDERR_LINES {
                        guard.pop_front();
                    }
                    guard.push_back(line.clone());
                }
                if let Some(file) = log_file.as_mut() {
                    let _ = file.write_all(&buf);
                    let _ = file.flush();
                } else {
                    eprintln!("[bridge stderr] {line}");
                }
            }
            Err(err) => {
                eprintln!("[bridge] 读取子进程 stderr 失败: {err}");
                break;
            }
        }
    }
}

fn emit(tx: &Sender<BridgeEvent>, notifier: &Arc<dyn Notifier>, event: BridgeEvent) {
    let _ = tx.send(event);
    notifier.notify();
}

fn snapshot_tail(tail: &Arc<Mutex<VecDeque<String>>>) -> Vec<String> {
    tail.lock()
        .unwrap_or_else(|e| e.into_inner())
        .iter()
        .cloned()
        .collect()
}

fn mark_done(flag: &DoneFlag) {
    let (lock, cv) = &**flag;
    let mut done = lock.lock().unwrap_or_else(|e| e.into_inner());
    *done = true;
    cv.notify_all();
}

fn wait_done(flag: &DoneFlag, timeout: Duration) {
    let (lock, cv) = &**flag;
    let guard = lock.lock().unwrap_or_else(|e| e.into_inner());
    if *guard {
        return;
    }
    let _ = cv.wait_timeout_while(guard, timeout, |done| !*done);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::PROTOCOL_VERSION;

    #[test]
    fn exit_info_success_checks_code() {
        let info = ExitInfo {
            code: Some(0),
            stderr_tail: vec![],
            killed: false,
            error: None,
        };
        assert!(info.success());
        let info = ExitInfo {
            code: Some(1),
            ..info
        };
        assert!(!info.success());
    }

    #[test]
    fn notifier_is_called() {
        let count = Arc::new(AtomicU64::new(0));
        let n = Arc::clone(&count);
        let notifier: Arc<dyn Notifier> = Arc::new(move || {
            n.fetch_add(1, Ordering::SeqCst);
        });
        notifier.notify();
        assert_eq!(count.load(Ordering::SeqCst), 1);
    }

    #[test]
    fn protocol_version_constant() {
        assert_eq!(PROTOCOL_VERSION, 1);
    }
}

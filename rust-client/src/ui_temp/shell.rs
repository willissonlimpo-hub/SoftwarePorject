use crate::app::{Action, ConnectionState};
use crate::bridge::{BridgeEvent, Notifier};
use crate::ui_temp::kit::UiKit;
use crate::ui_temp::page_batch_logs::{self, BatchLogsView};
use crate::ui_temp::page_config::{self, ConfigView};
use crate::ui_temp::page_debug::{self, DebugView};
use crate::ui_temp::page_file::{self, FileView};
use crate::ui_temp::page_style::{self, StyleView};
use crate::ui_temp::page_subtitle_video::{self, SubtitleVideoView};
use crate::ui_temp::page_workflow::{self, WorkflowView};
use crate::ui_temp::state::TempStore;
use eframe::egui;
use serde_json::Value;
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

pub const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(3);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Page {
    Debug,
    Config,
    File,
    Workflow,
    SubtitleVideo,
    Style,
    BatchLogs,
}

pub struct TempApp {
    store: TempStore,
    debug_view: DebugView,
    config_view: ConfigView,
    file_view: FileView,
    workflow_view: WorkflowView,
    subtitle_video_view: SubtitleVideoView,
    style_view: StyleView,
    batch_logs_view: BatchLogsView,
    page: Page,
    auto_config_requested: bool,
}

impl TempApp {
    pub fn new(cc: &eframe::CreationContext<'_>) -> Self {
        install_chinese_font(&cc.egui_ctx);
        let ctx = cc.egui_ctx.clone();
        let notifier: Arc<dyn Notifier> = Arc::new(move || ctx.request_repaint());
        Self {
            store: TempStore::spawn(notifier),
            debug_view: DebugView::default(),
            config_view: ConfigView::default(),
            file_view: FileView::default(),
            workflow_view: WorkflowView::default(),
            subtitle_video_view: SubtitleVideoView::default(),
            style_view: StyleView::default(),
            batch_logs_view: BatchLogsView::default(),
            page: Page::Debug,
            auto_config_requested: false,
        }
    }

    fn poll_bridge(&mut self) {
        let events = self.store.poll();
        for event in events {
            if let BridgeEvent::Response(response) = event {
                let Some(id) = &response.id else {
                    continue;
                };
                if self.store.pending_method(id) != Some("config.set") {
                    continue;
                }
                if response.ok {
                    let result = response
                        .result
                        .clone()
                        .unwrap_or_else(|| Value::Object(Default::default()));
                    let changed = result.get("changed").cloned().unwrap_or(Value::Null);
                    let revision = result.get("revision").cloned().unwrap_or(Value::Null);
                    self.config_view.last_result = Some(format!(
                        "config.set 成功: changed={changed}, revision={revision}"
                    ));
                    self.config_view.last_error = None;
                } else {
                    let message = response
                        .error
                        .as_ref()
                        .map(|err| format!("{}: {}", err.code, err.message))
                        .unwrap_or_else(|| "未知错误".to_string());
                    self.config_view.last_error = Some(format!("config.set 失败: {message}"));
                }
            }
        }

        let ready = self
            .store
            .app_state()
            .map(|state| state.connection == ConnectionState::Ready)
            .unwrap_or(false);
        if ready && !self.auto_config_requested {
            self.auto_config_requested = true;
            self.store.dispatch(Action::ConfigGet { keys: None });
        }
    }

    fn draw_top(
        &mut self,
        ui: &mut egui::Ui,
        actions: &mut Vec<Action>,
        exit_requested: &mut bool,
    ) {
        let mut kit = UiKit::new(ui);
        let app_state = self.store.app_state().cloned();
        let spawn_error = self.store.spawn_error.clone();
        let closing = self.store.is_closing();

        kit.heading("VideoCaptioner Bridge 验证客户端（临时 egui）");
        if let Some(err) = &spawn_error {
            kit.label(&format!("启动错误: {err}"));
        }
        if let Some(state) = &app_state {
            kit.horizontal(|ui| {
                ui.label(&format!("连接状态: {}", connection_label(state.connection)));
                ui.secondary(&format!(
                    "配置 revision: {}",
                    state
                        .config_revision
                        .map(|revision| revision.to_string())
                        .unwrap_or_else(|| "未读取".to_string())
                ));
            });
            kit.secondary(&format!(
                "hello: {}",
                hello_summary(state.hello_result.as_ref())
            ));
            if let Some(err) = &state.last_error {
                kit.label(&format!("最近错误: {} - {}", err.code, err.message));
            }
            if let Some(toast) = &state.last_toast {
                kit.label(&format!(
                    "最近 toast: {}",
                    serde_json::to_string(toast).unwrap_or_default()
                ));
            }
        } else if spawn_error.is_none() {
            kit.label("连接状态: 未启动");
        }

        kit.horizontal(|ui| {
            if ui.button("Ping").clicked() && !closing {
                actions.push(Action::Ping {
                    nonce: Some(format!("ui-{}", now_millis())),
                });
            }
            if ui
                .prominent_button(if closing {
                    "正在关闭..."
                } else {
                    "关闭服务/退出"
                })
                .clicked()
                && !closing
            {
                *exit_requested = true;
            }
        });

        kit.separator();
        let current = self.page;
        let mut next_page = None;
        kit.horizontal(|ui| {
            if ui.selectable(current == Page::Debug, "调试").clicked() {
                next_page = Some(Page::Debug);
            }
            if ui.selectable(current == Page::Config, "配置").clicked() {
                next_page = Some(Page::Config);
            }
            if ui.selectable(current == Page::File, "文件").clicked() {
                next_page = Some(Page::File);
            }
            if ui.selectable(current == Page::Workflow, "工作流").clicked() {
                next_page = Some(Page::Workflow);
            }
            if ui
                .selectable(current == Page::SubtitleVideo, "字幕与视频")
                .clicked()
            {
                next_page = Some(Page::SubtitleVideo);
            }
            if ui.selectable(current == Page::Style, "字幕样式").clicked() {
                next_page = Some(Page::Style);
            }
            if ui
                .selectable(current == Page::BatchLogs, "批量/日志")
                .clicked()
            {
                next_page = Some(Page::BatchLogs);
            }
        });
        if let Some(page) = next_page {
            self.page = page;
        }
    }
}

impl eframe::App for TempApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        self.poll_bridge();

        if ctx.input(|i| i.viewport().close_requested()) && !self.store.is_shutdown_done() {
            self.store.shutdown(SHUTDOWN_TIMEOUT);
        }

        let mut actions = Vec::new();
        let mut exit_requested = false;
        egui::TopBottomPanel::top("temp_egui_top_panel").show(ctx, |ui| {
            self.draw_top(ui, &mut actions, &mut exit_requested);
        });

        let app_state = self.store.app_state().cloned();
        let page = self.page;
        let last_response = self.store.last_response.clone();
        let last_event = self.store.last_event.clone();
        let last_preview_path = self.store.last_preview_path.clone();
        egui::CentralPanel::default().show(ctx, |ui| {
            let mut kit = UiKit::new(ui);
            match page {
                Page::Debug => {
                    page_debug::draw(
                        &mut kit,
                        &mut self.debug_view,
                        &mut self.store.logs,
                        &mut actions,
                    );
                }
                Page::Config => {
                    page_config::draw(
                        &mut kit,
                        &mut self.config_view,
                        app_state.as_ref(),
                        &mut actions,
                    );
                }
                Page::File => {
                    page_file::draw(&mut kit, &mut self.file_view, &mut actions);
                }
                Page::Workflow => {
                    page_workflow::draw(
                        &mut kit,
                        &mut self.workflow_view,
                        &self.store.logs,
                        last_response.as_ref(),
                        last_event.as_ref(),
                        &mut actions,
                    );
                }
                Page::SubtitleVideo => {
                    page_subtitle_video::draw(
                        &mut kit,
                        &mut self.subtitle_video_view,
                        &self.store.logs,
                        &mut actions,
                    );
                }
                Page::Style => {
                    page_style::draw(
                        &mut kit,
                        &mut self.style_view,
                        &self.store.logs,
                        last_preview_path.as_deref(),
                        &mut actions,
                    );
                }
                Page::BatchLogs => {
                    page_batch_logs::draw(
                        &mut kit,
                        &mut self.batch_logs_view,
                        &self.store.logs,
                        &mut actions,
                    );
                }
            }
        });

        for action in actions {
            self.store.dispatch(action);
        }
        if exit_requested {
            self.store.shutdown(SHUTDOWN_TIMEOUT);
            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
        }
        self.poll_bridge();
    }
}

impl Drop for TempApp {
    fn drop(&mut self) {
        self.store.shutdown(SHUTDOWN_TIMEOUT);
    }
}

pub fn install_chinese_font(ctx: &egui::Context) {
    let candidates = [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"];
    for path in candidates {
        let Ok(bytes) = std::fs::read(path) else {
            continue;
        };
        let mut fonts = egui::FontDefinitions::default();
        fonts.font_data.insert(
            "cjk_font".to_string(),
            egui::FontData::from_owned(bytes).into(),
        );
        for family in [egui::FontFamily::Proportional, egui::FontFamily::Monospace] {
            fonts
                .families
                .entry(family)
                .or_default()
                .insert(0, "cjk_font".to_string());
        }
        ctx.set_fonts(fonts);
        return;
    }
}

fn connection_label(connection: ConnectionState) -> &'static str {
    match connection {
        ConnectionState::NotStarted => "未启动 (NotStarted)",
        ConnectionState::Starting => "启动中 (Starting)",
        ConnectionState::Handshaking => "握手中 (Handshaking)",
        ConnectionState::Ready => "已连接 (Ready)",
        ConnectionState::ShuttingDown => "正在关闭 (ShuttingDown)",
        ConnectionState::Exited => "已退出 (Exited)",
        ConnectionState::Failed => "失败 (Failed)",
    }
}

fn hello_summary(hello: Option<&Value>) -> String {
    let Some(hello) = hello else {
        return "等待 app.hello 响应...".to_string();
    };
    let app_version = hello
        .get("app_version")
        .and_then(Value::as_str)
        .unwrap_or("?");
    let platform = hello.get("platform").and_then(Value::as_str).unwrap_or("?");
    let capabilities = hello
        .get("capabilities")
        .and_then(Value::as_array)
        .map(|caps| {
            caps.iter()
                .filter_map(Value::as_str)
                .collect::<Vec<_>>()
                .join(", ")
        })
        .unwrap_or_default();
    format!("app_version={app_version}, platform={platform}, capabilities=[{capabilities}]")
}

fn now_millis() -> u128 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_millis())
        .unwrap_or(0)
}

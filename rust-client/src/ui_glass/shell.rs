use super::kit::UiKit;
use super::page_batch::BatchPage;
use super::page_edit::EditPage;
use super::page_export::ExportPage;
use super::page_import::ImportPage;
use super::page_logs::LogsPage;
use super::page_placeholders::draw_style_page;
use super::page_settings::SettingsPage;
use super::page_transcribe::{TranscribePage, WorkbenchAdvance};
use super::store::GlassStore;
use super::theme::ThemeMode;
use crate::app::{Action, ConnectionState};
use crate::bridge::{BridgeEvent, Notifier};
use rust_glass::paint::Feather;
use rust_glass::prelude::*;
use rust_glass::Waker;
use serde_json::Value;
use std::sync::Arc;
use std::time::Duration;

pub const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(3);
const HEADER_TOP: f32 = 14.0;
const HEADER_HEIGHT: f32 = 58.0;
const HEADER_MAX_BLUR: f32 = 16.0;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum TopPage {
    Workbench,
    Batch,
    Style,
    Logs,
    Settings,
}

impl TopPage {
    fn title(self) -> &'static str {
        match self {
            Self::Workbench => "工作台",
            Self::Batch => "批量处理",
            Self::Style => "字幕样式",
            Self::Logs => "运行记录",
            Self::Settings => "偏好设置",
        }
    }

    fn sidebar_index(self) -> usize {
        match self {
            Self::Workbench => 0,
            Self::Batch => 1,
            Self::Style => 2,
            Self::Logs => 3,
            Self::Settings => 4,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum WorkbenchStage {
    Import,
    Transcribe,
    Edit,
    Export,
}

pub struct GlassWaker {
    waker: Option<Waker>,
}

impl GlassWaker {
    pub fn new(waker: Option<Waker>) -> Self {
        Self { waker }
    }
}

impl Notifier for GlassWaker {
    fn notify(&self) {
        if let Some(waker) = &self.waker {
            waker.wake();
        }
    }
}

pub struct GlassApp {
    store: Option<GlassStore>,
    page: TopPage,
    stage: WorkbenchStage,
    batch_page: BatchPage,
    import_page: ImportPage,
    transcribe_page: TranscribePage,
    edit_page: EditPage,
    export_page: ExportPage,
    logs_page: LogsPage,
    settings_page: SettingsPage,
    theme_mode: ThemeMode,
    auto_config_requested: bool,
    pending_toast: Option<String>,
    exiting: bool,
}

impl GlassApp {
    pub fn new() -> Self {
        let theme_mode = ThemeMode::load();
        Self {
            store: None,
            page: TopPage::Workbench,
            stage: WorkbenchStage::Import,
            batch_page: BatchPage::default(),
            import_page: ImportPage::default(),
            transcribe_page: TranscribePage::default(),
            edit_page: EditPage::default(),
            export_page: ExportPage::default(),
            logs_page: LogsPage::default(),
            settings_page: SettingsPage::with_theme(theme_mode),
            theme_mode,
            auto_config_requested: false,
            pending_toast: None,
            exiting: false,
        }
    }

    fn shutdown(&mut self) {
        if let Some(store) = self.store.as_mut() {
            store.shutdown(SHUTDOWN_TIMEOUT);
        }
    }

    fn connection_text(&self) -> String {
        let Some(store) = &self.store else {
            return "等待服务启动".to_string();
        };
        if store.spawn_error.is_some() {
            return "后台服务不可用".to_string();
        }
        if store.is_closing() {
            return "正在关闭".to_string();
        }
        let label = store
            .app_state()
            .map(|state| match state.connection {
                ConnectionState::Ready => "服务已连接",
                ConnectionState::Starting | ConnectionState::Handshaking => "正在连接服务",
                ConnectionState::ShuttingDown => "正在关闭",
                ConnectionState::Failed => "服务连接失败",
                ConnectionState::Exited => "服务已退出",
                ConnectionState::NotStarted => "等待服务启动",
            })
            .unwrap_or("等待服务启动");
        label.to_string()
    }

    fn poll_bridge(&mut self) {
        let Self {
            store,
            batch_page,
            import_page,
            transcribe_page,
            edit_page,
            export_page,
            logs_page,
            settings_page,
            stage,
            auto_config_requested,
            pending_toast,
            ..
        } = self;
        let Some(store) = store.as_mut() else {
            return;
        };
        let mut advance = None;

        for event in store.poll() {
            match event {
                BridgeEvent::Response(response) => {
                    let Some(id) = &response.id else {
                        continue;
                    };
                    let method = store.take_pending_method(id).unwrap_or_default();
                    if method.is_empty() {
                        continue;
                    }
                    let follow_up = import_page
                        .handle_response(&method, &response)
                        .or_else(|| transcribe_page.handle_response(&method, &response))
                        .or_else(|| edit_page.handle_response(&method, &response))
                        .or_else(|| export_page.handle_response(&method, &response))
                        .or_else(|| batch_page.handle_response(&method, &response))
                        .or_else(|| logs_page.handle_response(&method, &response))
                        .or_else(|| settings_page.handle_response(&method, &response));
                    if let Some(follow_up) = follow_up {
                        if let Err(err) = store.dispatch(follow_up) {
                            import_page.mark_dispatch_failed(err.clone());
                            transcribe_page.mark_dispatch_failed(err.clone());
                            edit_page.mark_dispatch_failed(err.clone());
                            export_page.mark_dispatch_failed(err.clone());
                            batch_page.mark_dispatch_failed(err.clone());
                            logs_page.mark_dispatch_failed(err.clone());
                            settings_page.mark_dispatch_failed(err);
                        }
                    }
                }
                BridgeEvent::Event(event) if event.event == "toast" => {
                    *pending_toast = Some(toast_text(&event.data));
                }
                BridgeEvent::Event(event) => {
                    if let Some(next) = transcribe_page.handle_event(&event) {
                        advance = Some(next);
                    }
                    edit_page.handle_event(&event);
                    export_page.handle_event(&event);
                    batch_page.handle_event(&event);
                }
                _ => {}
            }
        }

        if let Some(state) = store.app_state() {
            edit_page.observe_state(&state.state);
            export_page.observe_state(&state.state);
            batch_page.observe_state(&state.state);
            settings_page.observe_state(&state.state);
            if let Some(next) = transcribe_page.observe_state(&state.state) {
                advance = Some(next);
            }
        }
        if let Some(next) = advance {
            *stage = match next {
                WorkbenchAdvance::Edit => WorkbenchStage::Edit,
                WorkbenchAdvance::Export => WorkbenchStage::Export,
            };
        }

        let ready = store.app_state().is_some_and(|state| state.is_ready());
        if ready && !*auto_config_requested {
            *auto_config_requested = true;
            let _ = store.dispatch(Action::ConfigGet { keys: None });
        }
    }

    fn draw_sidebar(&mut self, ctx: &mut Context, side_rect: Rect) {
        let conn_text = self.connection_text();
        let mut nav_index = self.page.sidebar_index();
        let previous_index = nav_index;

        Panel::new("glass_sidebar", side_rect)
            .padding(10.0)
            .show(ctx, |ui| {
                ui.heading("智幕");
                ui.caption("字幕创作工作台");
                ui.space(12.0);

                let items = [
                    (Icon::Home, "字幕工作台"),
                    (Icon::Grid, "批量处理"),
                    (Icon::Palette, "字幕样式"),
                    (Icon::Layers, "运行记录"),
                    (Icon::Gear, "偏好设置"),
                ];
                ui.spacing = 4.0;
                nav_list(ui, &mut nav_index, &items);

                let closing = self.store.as_ref().is_some_and(GlassStore::is_closing);
                // Account for the separator, the status line and the gaps that
                // `allocate` inserts after the spacer. Using the real line
                // height keeps the last line flush with the panel's inner
                // bottom edge instead of leaving a fixed empty strip.
                let body_size = ui.ctx.theme.body_size;
                let caption_size = ui.ctx.theme.caption_size;
                let status_height = ui
                    .layout_text(&conn_text, &TextStyle::new(body_size))
                    .size
                    .y;
                let closing_height = if closing {
                    4.0 + ui
                        .layout_text("正在关闭服务...", &TextStyle::new(caption_size))
                        .size
                        .y
                } else {
                    0.0
                };
                let footer_height = 9.0 + status_height + closing_height;
                ui.space((ui.available_height() - footer_height).max(0.0));
                ui.separator();
                ui.horizontal_centered(|ui| ui.secondary(&conn_text));
                if closing {
                    ui.horizontal_centered(|ui| ui.caption("正在关闭服务..."));
                }
            });

        if nav_index != previous_index {
            self.page = match nav_index {
                0 => TopPage::Workbench,
                1 => TopPage::Batch,
                2 => TopPage::Style,
                3 => TopPage::Logs,
                4 => TopPage::Settings,
                _ => TopPage::Workbench,
            };
        }
    }

    fn draw_workbench_tabs(&mut self, ui: &mut UiKit) {
        let mut selected = match self.stage {
            WorkbenchStage::Import => 0,
            WorkbenchStage::Transcribe => 1,
            WorkbenchStage::Edit => 2,
            WorkbenchStage::Export => 3,
        };
        ui.horizontal_centered(|ui| {
            ui.add(
                Segmented::new(&mut selected, &["导入", "转录", "编辑", "导出"])
                    .width(520.0)
                    .scale(1.15),
            );
        });
        self.stage = match selected {
            0 => WorkbenchStage::Import,
            1 => WorkbenchStage::Transcribe,
            2 => WorkbenchStage::Edit,
            _ => WorkbenchStage::Export,
        };
    }

    fn draw_workbench_body(&mut self, ui: &mut UiKit, actions: &mut Vec<Action>) {
        let app_state = self.store.as_ref().and_then(|s| s.app_state()).cloned();
        match self.stage {
            WorkbenchStage::Import => {
                if let Some(source) = self.import_page.draw(ui, app_state.as_ref(), actions) {
                    if let Some(action) = self.transcribe_page.begin_start(source) {
                        actions.push(action);
                        self.stage = WorkbenchStage::Transcribe;
                    }
                }
            }
            WorkbenchStage::Transcribe => {
                let prepared = self.import_page.prepared.as_ref();
                self.transcribe_page
                    .draw(ui, app_state.as_ref(), prepared, actions);
            }
            WorkbenchStage::Edit => self.edit_page.draw(ui, app_state.as_ref(), actions),
            WorkbenchStage::Export => {
                if self
                    .export_page
                    .draw(ui, app_state.as_ref(), actions)
                    .open_style
                {
                    self.page = TopPage::Style;
                }
            }
        }
    }

    fn draw_page(&mut self, ui: &mut UiKit, actions: &mut Vec<Action>) {
        let app_state = self
            .store
            .as_ref()
            .and_then(|store| store.app_state())
            .cloned();
        match self.page {
            TopPage::Workbench => self.draw_workbench_body(ui, actions),
            TopPage::Batch => self.batch_page.draw(ui, app_state.as_ref(), actions),
            TopPage::Style => draw_style_page(ui),
            TopPage::Logs => self.logs_page.draw(ui, app_state.as_ref(), actions),
            TopPage::Settings => {}
        }
    }
}

impl Default for GlassApp {
    fn default() -> Self {
        Self::new()
    }
}

impl App for GlassApp {
    fn setup(&mut self, ctx: &mut Context) {
        install_chinese_font(ctx);
        self.theme_mode.apply(ctx);
        let notifier: Arc<dyn Notifier> = Arc::new(GlassWaker::new(ctx.waker()));
        self.store = Some(GlassStore::spawn(notifier));
    }

    fn update(&mut self, ctx: &mut Context, _info: &FrameInfo) {
        if self.store.is_none() {
            self.setup(ctx);
        }
        self.poll_bridge();
        if let Some(message) = self.pending_toast.take() {
            ctx.toast(Some(Icon::Info), message);
        }

        let screen = ctx.screen;
        let scene = screen.expand(64.0);
        let dark_theme = ctx.theme.dark;
        {
            let mut bg = ctx.background();
            if dark_theme {
                bg.gradient(
                    scene,
                    0.0,
                    Color::hex(0x0B1220),
                    Color::hex(0x35235C),
                    vec2(0.85, 0.9),
                );
                bg.fill(
                    rect(40.0, 40.0, 480.0, 420.0),
                    220.0,
                    Color::hex(0x0EA5E9).fade(0.25),
                );
                bg.fill(
                    rect(screen.width() * 0.55, screen.height() * 0.16, 440.0, 380.0),
                    220.0,
                    Color::hex(0xF97316).fade(0.16),
                );
                bg.fill(
                    rect(screen.width() * 0.25, screen.height() * 0.55, 420.0, 340.0),
                    210.0,
                    Color::hex(0xA855F7).fade(0.18),
                );
            } else {
                bg.gradient(
                    scene,
                    0.0,
                    Color::hex(0xF7F9FE),
                    Color::hex(0xDDE8FF),
                    vec2(0.85, 0.9),
                );
                bg.fill(
                    rect(40.0, 40.0, 480.0, 420.0),
                    220.0,
                    Color::hex(0x38BDF8).fade(0.24),
                );
                bg.fill(
                    rect(screen.width() * 0.55, screen.height() * 0.16, 440.0, 380.0),
                    220.0,
                    Color::hex(0xFB923C).fade(0.18),
                );
                bg.fill(
                    rect(screen.width() * 0.25, screen.height() * 0.55, 420.0, 340.0),
                    210.0,
                    Color::hex(0x8B5CF6).fade(0.20),
                );
            }
        }

        let sidebar_w = if screen.width() < 1080.0 {
            180.0
        } else {
            192.0
        };
        let side_rect = rect(14.0, 14.0, sidebar_w, (screen.height() - 28.0).max(300.0));
        self.draw_sidebar(ctx, side_rect);

        let main_left = side_rect.max.x + 12.0;
        let main_right = (screen.max.x - 14.0).max(main_left + 320.0);
        let header_rect = rect(main_left, HEADER_TOP, main_right - main_left, HEADER_HEIGHT);
        let page_title = self.page.title();

        let content_rect = Rect {
            min: vec2(main_left, HEADER_TOP),
            max: vec2(
                main_right,
                (screen.max.y - 14.0).max(HEADER_TOP + HEADER_HEIGHT + 156.0),
            ),
        };
        let content_width = (content_rect.width() - 24.0).clamp(680.0, 960.0);
        let scroll_id = match self.page {
            TopPage::Workbench => match self.stage {
                WorkbenchStage::Import => "glass_page_workbench_import",
                WorkbenchStage::Transcribe => "glass_page_workbench_transcribe",
                WorkbenchStage::Edit => "glass_page_workbench_edit",
                WorkbenchStage::Export => "glass_page_workbench_export",
            },
            TopPage::Batch => "glass_page_batch",
            TopPage::Style => "glass_page_style",
            TopPage::Logs => "glass_page_logs",
            TopPage::Settings => self.settings_page.scroll_id(),
        };
        let mut actions = Vec::new();
        let mut requested_theme = None;
        region(ctx, "glass_page", content_rect, |ui| {
            if self.page == TopPage::Settings {
                let app_state = self
                    .store
                    .as_ref()
                    .and_then(|store| store.app_state())
                    .cloned();
                {
                    let mut kit = UiKit::new(ui);
                    kit.space(HEADER_HEIGHT);
                    self.settings_page.draw_tabs(&mut kit);
                    kit.space(8.0);
                }
                ScrollArea::new()
                    .id(scroll_id)
                    .content_width(content_width)
                    .insets(0.0, 16.0)
                    .show(ui, |ui| {
                        let mut kit = UiKit::new(ui);
                        let output = self.settings_page.draw_body(
                            &mut kit,
                            app_state.as_ref(),
                            &mut actions,
                        );
                        requested_theme = output.theme;
                        if output.open_style {
                            self.page = TopPage::Style;
                        }
                    });
            } else if self.page == TopPage::Workbench {
                // Keep the stage control outside the per-stage scroll area.
                // Its widget id stays stable while pages change, so a click
                // animates the thumb once instead of resetting after release.
                {
                    let mut kit = UiKit::new(ui);
                    kit.space(70.0);
                    self.draw_workbench_tabs(&mut kit);
                    kit.space(10.0);
                }
                let body_scroll_id = match self.stage {
                    WorkbenchStage::Import => "glass_page_workbench_import",
                    WorkbenchStage::Transcribe => "glass_page_workbench_transcribe",
                    WorkbenchStage::Edit => "glass_page_workbench_edit",
                    WorkbenchStage::Export => "glass_page_workbench_export",
                };
                ScrollArea::new()
                    .id(body_scroll_id)
                    .content_width(content_width)
                    .insets(0.0, 16.0)
                    .show(ui, |ui| {
                        let mut kit = UiKit::new(ui);
                        self.draw_workbench_body(&mut kit, &mut actions);
                    });
            } else {
                ScrollArea::new()
                    .id(scroll_id)
                    .content_width(content_width)
                    .insets(70.0, 16.0)
                    .show(ui, |ui| {
                        let mut kit = UiKit::new(ui);
                        self.draw_page(&mut kit, &mut actions);
                    });
            }
        });
        if let Some(theme) = requested_theme {
            self.theme_mode = theme;
            theme.apply(ctx);
            theme.save();
            ctx.request_repaint();
        }
        draw_page_header(ctx, header_rect, page_title);

        for action in actions {
            let dispatch_error = self
                .store
                .as_mut()
                .and_then(|store| store.dispatch(action).err());
            if let Some(err) = dispatch_error {
                self.import_page.mark_dispatch_failed(err.clone());
                self.transcribe_page.mark_dispatch_failed(err.clone());
                self.edit_page.mark_dispatch_failed(err.clone());
                self.export_page.mark_dispatch_failed(err.clone());
                self.batch_page.mark_dispatch_failed(err.clone());
                self.logs_page.mark_dispatch_failed(err.clone());
                self.settings_page.mark_dispatch_failed(err);
            }
        }
    }

    fn close_requested(&mut self, _ctx: &mut Context) -> bool {
        if self.exiting {
            return true;
        }
        self.exiting = true;
        self.shutdown();
        true
    }
}

impl Drop for GlassApp {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn draw_page_header(ctx: &mut Context, rect: Rect, title: &str) {
    let id = Id::new(("region", Id::new("page_header").0));
    let layer = ctx.layer(id, Order::Bar);
    let mut ui = Ui::new(ctx, layer, id, rect);
    let blur_rect = Rect {
        min: vec2(rect.min.x, 0.0),
        max: rect.max,
    };
    ui.clip = blur_rect;
    let mut painter = ui.painter();
    // One smooth blur layer avoids the visible horizontal seams that stacked
    // blur strips produce. The bottom feather turns the blur into a continuous
    // falloff instead of a hard rectangular mask.
    let mask = painter.add_mask(
        blur_rect,
        Corner::Radius(0.0),
        false,
        Feather {
            left: 12.0,
            top: 0.0,
            right: 12.0,
            bottom: blur_rect.height() * 0.58,
        },
    );
    painter.with_mask(mask, |painter| {
        painter.blur(blur_rect, Corner::Radius(0.0), HEADER_MAX_BLUR);
    });
    drop(painter);
    ui.padded(vec2(16.0, 9.0), |ui| {
        ui.heading(title);
    });
}

/// Blur strength at a normalized vertical position (`0` top, `1` bottom).
#[cfg(test)]
fn header_blur_radius(y: f32) -> f32 {
    let upward = (1.0 - y.clamp(0.0, 1.0)).powf(1.65);
    HEADER_MAX_BLUR * upward
}

pub fn install_chinese_font(ctx: &mut Context) {
    let candidates = [
        (r"C:\Windows\Fonts\msyh.ttc", "Microsoft YaHei"),
        (r"C:\Windows\Fonts\simhei.ttf", "SimHei"),
    ];
    for (path, family) in candidates {
        if let Ok(bytes) = std::fs::read(path) {
            ctx.text.add_font(bytes);
            ctx.text.sans = family.to_string();
            return;
        }
    }
}

fn toast_text(data: &Value) -> String {
    let title = data
        .get("title")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim();
    let message = data
        .get("message")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim();
    match (title.is_empty(), message.is_empty()) {
        (false, false) => format!("{title}: {message}"),
        (false, true) => title.to_string(),
        (true, false) => message.to_string(),
        (true, true) => "收到后台通知".to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn header_blur_fades_monotonically_downward() {
        let top = header_blur_radius(0.0);
        let middle = header_blur_radius(0.5);
        let bottom = header_blur_radius(1.0);
        assert!(top > middle);
        assert!(middle > bottom);
        assert_eq!(bottom, 0.0);
        assert!(top <= HEADER_MAX_BLUR);
    }
}

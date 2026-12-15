use eframe::egui;
use rust_client::ui_temp::shell::TempApp;
use rust_client::ui_temp::smoke;

const WINDOW_TITLE: &str = "VideoCaptioner Bridge 验证客户端（临时 egui）";

fn main() {
    if std::env::args().any(|arg| arg == "--headless-smoke") {
        match smoke::run_smoke() {
            Ok(summary) => println!("{summary}"),
            Err(err) => {
                eprintln!("SMOKE FAILED: {err}");
                std::process::exit(1);
            }
        }
        return;
    }

    if let Err(err) = run_gui() {
        eprintln!("启动临时 GUI 失败: {err}");
        std::process::exit(1);
    }
}

fn run_gui() -> eframe::Result<()> {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size([1100.0, 760.0])
            .with_title(WINDOW_TITLE),
        ..Default::default()
    };
    eframe::run_native(
        WINDOW_TITLE,
        options,
        Box::new(|cc| Ok(Box::new(TempApp::new(cc)))),
    )
}

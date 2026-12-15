use rust_client::ui_glass::shell::GlassApp;
use rust_client::ui_glass::smoke;
use rust_glass::prelude::*;

fn main() {
    if std::env::args().any(|arg| arg == "--bridge-smoke") {
        match smoke::run_bridge_smoke() {
            Ok(summary) => println!("{summary}"),
            Err(err) => {
                eprintln!("SMOKE FAILED: {err}");
                std::process::exit(1);
            }
        }
        return;
    }

    let options = Options {
        title: "VideoCaptioner".into(),
        size: (1240.0, 860.0),
        min_size: (1080.0, 760.0),
        title_bar_colors: Some([Color::hex(0xEEF3FC), Color::hex(0x101827)]),
        ..Default::default()
    };
    if let Err(err) = run(options, GlassApp::new()) {
        eprintln!("启动 rust-glass GUI 失败: {err}");
        std::process::exit(1);
    }
}

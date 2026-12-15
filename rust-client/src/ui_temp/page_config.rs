use crate::app::{Action, AppState};
use crate::ui_temp::kit::UiKit;
use crate::ui_temp::state::parse_json_object;

pub struct ConfigView {
    pub values_json: String,
    pub last_result: Option<String>,
    pub last_error: Option<String>,
}

impl Default for ConfigView {
    fn default() -> Self {
        Self {
            values_json: r#"{"workflow_mode":"review"}"#.to_string(),
            last_result: None,
            last_error: None,
        }
    }
}

pub fn draw(
    ui: &mut UiKit,
    view: &mut ConfigView,
    app_state: Option<&AppState>,
    actions: &mut Vec<Action>,
) {
    ui.heading("配置");
    ui.secondary("显示 AppState 中的配置快照；修改时提交 values JSON 对象。");

    ui.horizontal(|ui| {
        if ui.button("刷新配置 (config.get)").clicked() {
            view.last_result = Some("已发送 config.get".to_string());
            view.last_error = None;
            actions.push(Action::ConfigGet { keys: None });
        }
        if ui.prominent_button("设置配置 (config.set)").clicked() {
            match parse_json_object(&view.values_json) {
                Ok(values) => {
                    view.last_result = Some("已发送 config.set".to_string());
                    view.last_error = None;
                    actions.push(Action::ConfigSet { values });
                }
                Err(err) => {
                    view.last_error = Some(err);
                    view.last_result = None;
                }
            }
        }
    });

    ui.label("values (JSON 对象，预填安全示例)");
    ui.text_edit_multiline(&mut view.values_json, "{\"workflow_mode\":\"review\"}", 4);

    if let Some(result) = &view.last_result {
        ui.label(&format!("最近结果: {result}"));
    }
    if let Some(err) = &view.last_error {
        ui.label(&format!("本地错误: {err}"));
    }

    ui.separator();
    match app_state {
        Some(state) => {
            let revision = state
                .config_revision
                .map(|revision| revision.to_string())
                .unwrap_or_else(|| "未读取".to_string());
            ui.label(&format!(
                "配置 revision: {revision}；已缓存 {} 个配置项",
                state.config.len()
            ));
            if let Some(err) = &state.last_error {
                ui.label(&format!("最近错误: {} {}", err.code, err.message));
            }
        }
        None => {
            ui.secondary("后台服务未启动");
        }
    }

    ui.scroll("config_values_scroll", 360.0, |ui| {
        let Some(state) = app_state else {
            return;
        };
        if state.config.is_empty() {
            ui.secondary("暂无配置，点击“刷新配置”读取。");
            return;
        }
        for (key, value) in state.config.iter() {
            ui.secondary(key);
            ui.monospace(&serde_json::to_string_pretty(value).unwrap_or_default());
        }
    });
}

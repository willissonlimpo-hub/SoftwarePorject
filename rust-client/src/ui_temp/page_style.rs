use crate::app::Action;
use crate::ui_temp::kit::{self, UiKit};
use crate::ui_temp::state::{dispatch_params, insert_trimmed, parse_params_json, LogEntry};
use serde_json::{json, Map, Value};

pub struct StyleView {
    pub name: String,
    pub mode: String,
    pub values_json: String,
    pub preview_text: String,
    pub background_path: String,
    pub import_fonts_params: String,
    pub last_sent: Option<String>,
    pub last_error: Option<String>,
}

impl Default for StyleView {
    fn default() -> Self {
        Self {
            name: String::new(),
            mode: String::new(),
            values_json:
                r##"{"font_name":"Microsoft YaHei","font_size":48,"text_color":"#FFFFFF","bg_color":"#000000"}"##
                    .to_string(),
            preview_text: String::new(),
            background_path: String::new(),
            import_fonts_params: r#"{"paths":["C:\\Windows\\Fonts\\simhei.ttf"]}"#.to_string(),
            last_sent: None,
            last_error: None,
        }
    }
}

pub fn build_style_get_params(name: &str) -> Value {
    let mut params = Map::new();
    insert_trimmed(&mut params, "name", name);
    Value::Object(params)
}

pub fn build_style_save_params(name: &str, mode: &str, values_json: &str) -> Result<Value, String> {
    let name = name.trim();
    if name.is_empty() {
        return Err("name 不能为空".to_string());
    }
    let values = parse_params_json(values_json)?;
    let mut params = Map::new();
    params.insert("name".to_string(), json!(name));
    params.insert("values".to_string(), values);
    insert_trimmed(&mut params, "mode", mode);
    Ok(Value::Object(params))
}

pub fn build_style_preview_params(name: &str, preview_text: &str, background_path: &str) -> Value {
    let mut params = Map::new();
    insert_trimmed(&mut params, "name", name);
    insert_trimmed(&mut params, "preview_text", preview_text);
    insert_trimmed(&mut params, "background_path", background_path);
    Value::Object(params)
}

pub fn draw(
    ui: &mut UiKit,
    view: &mut StyleView,
    logs: &[LogEntry],
    last_preview_path: Option<&str>,
    actions: &mut Vec<Action>,
) {
    ui.scroll("style_page_scroll", 620.0, |ui| {
        ui.heading("字幕样式");
        ui.secondary(
            "style.* 命令；预览完成后从 preview.ready 事件提取 image_path（临时客户端只显示路径）。",
        );

        ui.label("name（get/preview 可选，save 必填）");
        ui.text_edit(&mut view.name, "default");
        ui.label("mode（save 可选：ass / rounded）");
        ui.text_edit(&mut view.mode, "可留空或 ass / rounded");

        let mut requests: Vec<(&str, Result<Value, String>)> = Vec::new();
        ui.horizontal(|ui| {
            if ui.button("style.list").clicked() {
                requests.push(("style.list", Ok(json!({}))));
            }
            if ui.button("style.get").clicked() {
                requests.push(("style.get", Ok(build_style_get_params(&view.name))));
            }
            if ui.button("style.fonts").clicked() {
                requests.push(("style.fonts", Ok(json!({}))));
            }
        });

        ui.label("style.save values (JSON 对象)");
        ui.text_edit_multiline(&mut view.values_json, "{}", 5);
        if ui.prominent_button("发送 style.save").clicked() {
            requests.push((
                "style.save",
                build_style_save_params(&view.name, &view.mode, &view.values_json),
            ));
        }

        ui.label("style.import_fonts params (JSON)");
        ui.text_edit_multiline(&mut view.import_fonts_params, "{}", 2);
        if ui.button("发送 style.import_fonts").clicked() {
            requests.push((
                "style.import_fonts",
                parse_params_json(&view.import_fonts_params),
            ));
        }

        ui.separator();
        ui.heading("样式预览");
        ui.label("preview_text（可选）");
        ui.text_edit(&mut view.preview_text, "示例字幕文字");
        ui.label("background_path（可选）");
        ui.text_edit(&mut view.background_path, "C:\\media\\frame.png");
        if ui.prominent_button("发送 style.preview").clicked() {
            requests.push((
                "style.preview",
                Ok(build_style_preview_params(
                    &view.name,
                    &view.preview_text,
                    &view.background_path,
                )),
            ));
        }

        for (method, params) in requests {
            dispatch_params(
                method,
                params,
                actions,
                &mut view.last_sent,
                &mut view.last_error,
            );
        }
        if let Some(sent) = &view.last_sent {
            ui.label(&format!("最近发送: {sent}"));
        }
        if let Some(err) = &view.last_error {
            ui.label(&format!("本地错误: {err}"));
        }

        match last_preview_path {
            Some(path) => ui.label(&format!("最近预览路径: {path}")),
            None => ui.secondary("尚未收到 preview.ready 预览路径"),
        }

        kit::draw_log_tail(ui, logs, "style_log_scroll", 180.0, 10);
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn style_get_and_preview_omit_empty_fields() {
        assert_eq!(build_style_get_params("  "), json!({}));
        assert_eq!(
            build_style_get_params(" default "),
            json!({"name": "default"})
        );
        assert_eq!(
            build_style_preview_params("default", " 你好 ", ""),
            json!({"name": "default", "preview_text": "你好"})
        );
    }

    #[test]
    fn style_save_validates_name_and_values() {
        assert!(build_style_save_params("", "", "{}")
            .unwrap_err()
            .contains("name"));
        assert!(build_style_save_params("a", "", "{bad")
            .unwrap_err()
            .contains("JSON"));
        assert_eq!(
            build_style_save_params("s1", " rounded ", r#"{"font_size":48}"#).unwrap(),
            json!({"name": "s1", "values": {"font_size": 48}, "mode": "rounded"})
        );
    }
}

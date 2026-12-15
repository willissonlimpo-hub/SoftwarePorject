use crate::app::Action;
use crate::ui_temp::kit::UiKit;
use serde_json::{json, Value};

pub const MEDIA_FILTERS: &str =
    "媒体文件 (*.mp4 *.mkv *.mov *.avi *.flv *.mp3 *.wav *.m4a *.flac);;所有文件 (*.*)";

pub struct FileView {
    pub title: String,
    pub filters: String,
    pub initial_dir: String,
    pub default_path: String,
    pub multiple: bool,
    pub save: bool,
}

impl Default for FileView {
    fn default() -> Self {
        Self {
            title: "选择文件".to_string(),
            filters: MEDIA_FILTERS.to_string(),
            initial_dir: String::new(),
            default_path: String::new(),
            multiple: false,
            save: false,
        }
    }
}

pub fn build_pick_file_params(view: &FileView) -> Value {
    let mut params = serde_json::Map::new();
    if !view.title.trim().is_empty() {
        params.insert("title".to_string(), json!(view.title.trim()));
    }
    if !view.filters.trim().is_empty() {
        params.insert("filters".to_string(), json!(view.filters.trim()));
    }
    if !view.initial_dir.trim().is_empty() {
        params.insert("initial_dir".to_string(), json!(view.initial_dir.trim()));
    }
    if !view.default_path.trim().is_empty() {
        params.insert("default_path".to_string(), json!(view.default_path.trim()));
    }
    params.insert("multiple".to_string(), json!(view.multiple));
    params.insert("save".to_string(), json!(view.save));
    Value::Object(params)
}

pub fn draw(ui: &mut UiKit, view: &mut FileView, actions: &mut Vec<Action>) {
    ui.heading("文件对话框（Qt）");
    ui.secondary("通过 dialog.pick_file 调起 Qt 原生文件选择；结果在调试页日志中查看。");

    ui.label("title");
    ui.text_edit(&mut view.title, "选择文件");
    ui.label("filters");
    ui.text_edit(&mut view.filters, MEDIA_FILTERS);
    ui.label("initial_dir");
    ui.text_edit(&mut view.initial_dir, "可留空");
    ui.label("default_path");
    ui.text_edit(&mut view.default_path, "可留空");

    ui.horizontal(|ui| {
        ui.toggle(&mut view.multiple, "multiple（多选）");
        ui.toggle(&mut view.save, "save（另存为）");
    });

    ui.horizontal(|ui| {
        if ui.prominent_button("发送 dialog.pick_file").clicked() {
            actions.push(Action::RawRequest {
                method: "dialog.pick_file".to_string(),
                params: build_pick_file_params(view),
            });
        }
        if ui.button("选择媒体文件（多选）").clicked() {
            actions.push(Action::RawRequest {
                method: "dialog.pick_file".to_string(),
                params: json!({
                    "title": "选择媒体文件",
                    "filters": MEDIA_FILTERS,
                    "multiple": true,
                    "save": false
                }),
            });
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pick_file_params_omit_empty_strings() {
        let view = FileView::default();
        let params = build_pick_file_params(&view);
        assert_eq!(params["title"], json!("选择文件"));
        assert_eq!(params["filters"], json!(MEDIA_FILTERS));
        assert!(params.get("initial_dir").is_none());
        assert!(params.get("default_path").is_none());
        assert_eq!(params["multiple"], json!(false));
        assert_eq!(params["save"], json!(false));
    }

    #[test]
    fn pick_file_params_include_optional_fields() {
        let view = FileView {
            title: " 保存 ".to_string(),
            filters: String::new(),
            initial_dir: "C:\\media".to_string(),
            default_path: "out.srt".to_string(),
            multiple: true,
            save: true,
        };
        let params = build_pick_file_params(&view);
        assert_eq!(params["title"], json!("保存"));
        assert!(params.get("filters").is_none());
        assert_eq!(params["initial_dir"], json!("C:\\media"));
        assert_eq!(params["default_path"], json!("out.srt"));
        assert_eq!(params["multiple"], json!(true));
        assert_eq!(params["save"], json!(true));
    }
}

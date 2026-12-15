use crate::app::{Action, AppState};
use crate::bridge::{Event, Response, State};
use crate::ui_glass::kit::UiKit;
use crate::ui_glass::store::{build_pick_file_params, repo_root};
use rust_glass::prelude::{Button, Color, ColorPicker, DragValue, Icon, ImageId, TextEdit, Vec2};
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::path::Path;

pub const METHOD_LIST: &str = "style.list";
pub const METHOD_GET: &str = "style.get";
pub const METHOD_SAVE: &str = "style.save";
pub const METHOD_FONTS: &str = "style.fonts";
pub const METHOD_IMPORT_FONTS: &str = "style.import_fonts";
pub const METHOD_PREVIEW: &str = "style.preview";
pub const METHOD_PICK_FILE: &str = "dialog.pick_file";

const FONT_FILTERS: &str = "字体文件 (*.ttf *.otf *.ttc *.otc);;所有文件 (*.*)";
const IMAGE_FILTERS: &str = "图片文件 (*.png *.jpg *.jpeg *.webp *.bmp);;所有文件 (*.*)";
const LAYOUT_LABELS: &[&str] = &["译文在上", "原文在上", "仅译文", "仅原文"];
const MODE_LABELS: &[&str] = &["ASS 样式", "圆角背景"];
const PREVIEW_TEXT_LABELS: &[&str] = &["长文本", "中文本", "短文本"];
const PREVIEW_TEXTS: &[&str] = &[
    "This is a long text for testing subtitle preview, text wrapping, and style settings.\n这是一段用于测试字幕预览、自动换行以及样式设置的较长文本内容。",
    "Welcome to apply for the prestigious South China Normal University!\n欢迎报考百年名校华南师范大学",
    "Elementary school students know this\n小学二年级的都知道",
];

#[derive(Debug, Clone, Default, PartialEq, Eq)]
struct Pending {
    fonts: bool,
    list: bool,
    get: bool,
    save: bool,
    pick_fonts: bool,
    pick_background: bool,
    import_fonts: bool,
    preview: bool,
}

impl Pending {
    fn any(&self) -> bool {
        self.fonts
            || self.list
            || self.get
            || self.save
            || self.pick_fonts
            || self.pick_background
            || self.import_fonts
            || self.preview
    }

    fn clear(&mut self) {
        *self = Self::default();
    }
}

#[derive(Debug, Clone, PartialEq)]
struct SecondaryDraft {
    font_name: String,
    font_size: i32,
    color: String,
    outline_color: String,
    outline_width: f32,
    spacing: f32,
}

#[derive(Debug, Clone, PartialEq)]
struct StyleDraft {
    font_name: String,
    font_size: i32,

    primary_color: String,
    outline_color: String,
    outline_width: f32,
    bold: bool,
    spacing: f32,
    ass_margin_bottom: i32,
    secondary: SecondaryDraft,

    text_color: String,
    bg_color: String,
    corner_radius: i32,
    padding_h: i32,
    padding_v: i32,
    rounded_margin_bottom: i32,
    line_spacing: i32,
    letter_spacing: i32,
}

impl StyleDraft {
    fn defaults(mode: &str) -> Self {
        let mut draft = Self {
            font_name: "Noto Sans SC".to_string(),
            font_size: if mode == "rounded" { 42 } else { 42 },
            primary_color: "#65ff5a".to_string(),
            outline_color: "#000000".to_string(),
            outline_width: 2.0,
            bold: true,
            spacing: 3.2,
            ass_margin_bottom: 30,
            secondary: SecondaryDraft {
                font_name: "Arial".to_string(),
                font_size: 30,
                color: "#ffffff".to_string(),
                outline_color: "#000000".to_string(),
                outline_width: 2.0,
                spacing: 0.8,
            },
            text_color: "#000000".to_string(),
            bg_color: "#0de3ffe5".to_string(),
            corner_radius: 14,
            padding_h: 24,
            padding_v: 18,
            rounded_margin_bottom: 40,
            line_spacing: 12,
            letter_spacing: 1,
        };
        if mode == "rounded" {
            // Keep the parent font defaults identical when a rounded style
            // arrives without one; individual fields are filled from JSON.
            draft.font_size = 42;
        }
        draft
    }

    fn from_values(mode: &str, values: &Map<String, Value>) -> Self {
        let mut draft = Self::defaults(mode);
        draft.font_name = map_string(values, "font_name", &draft.font_name);
        draft.font_size = map_i32(values, "font_size", draft.font_size);
        draft.primary_color = map_string(values, "primary_color", &draft.primary_color);
        draft.outline_color = map_string(values, "outline_color", &draft.outline_color);
        draft.outline_width = map_f32(values, "outline_width", draft.outline_width);
        draft.bold = map_bool(values, "bold", draft.bold);
        draft.spacing = map_f32(values, "spacing", draft.spacing);
        draft.text_color = map_string(values, "text_color", &draft.text_color);
        draft.bg_color = map_string(values, "bg_color", &draft.bg_color);
        draft.corner_radius = map_i32(values, "corner_radius", draft.corner_radius);
        draft.padding_h = map_i32(values, "padding_h", draft.padding_h);
        draft.padding_v = map_i32(values, "padding_v", draft.padding_v);
        draft.line_spacing = map_i32(values, "line_spacing", draft.line_spacing);
        draft.letter_spacing = map_i32(values, "letter_spacing", draft.letter_spacing);
        if mode == "rounded" {
            draft.rounded_margin_bottom =
                map_i32(values, "margin_bottom", draft.rounded_margin_bottom);
        } else {
            draft.ass_margin_bottom = map_i32(values, "margin_bottom", draft.ass_margin_bottom);
            if let Some(secondary) = values.get("secondary").and_then(Value::as_object) {
                draft.secondary.font_name =
                    map_string(secondary, "font_name", &draft.secondary.font_name);
                draft.secondary.font_size =
                    map_i32(secondary, "font_size", draft.secondary.font_size);
                draft.secondary.color = map_string(secondary, "color", &draft.secondary.color);
                draft.secondary.outline_color =
                    map_string(secondary, "outline_color", &draft.secondary.outline_color);
                draft.secondary.outline_width =
                    map_f32(secondary, "outline_width", draft.secondary.outline_width);
                draft.secondary.spacing = map_f32(secondary, "spacing", draft.secondary.spacing);
            }
        }
        draft
    }

    fn apply_to_values(&self, mode: &str, values: &mut Map<String, Value>) {
        values.insert(
            "font_name".to_string(),
            Value::String(self.font_name.clone()),
        );
        values.insert("font_size".to_string(), json!(self.font_size));
        if mode == "rounded" {
            values.insert(
                "text_color".to_string(),
                Value::String(self.text_color.clone()),
            );
            values.insert("bg_color".to_string(), Value::String(self.bg_color.clone()));
            values.insert("corner_radius".to_string(), json!(self.corner_radius));
            values.insert("padding_h".to_string(), json!(self.padding_h));
            values.insert("padding_v".to_string(), json!(self.padding_v));
            values.insert(
                "margin_bottom".to_string(),
                json!(self.rounded_margin_bottom),
            );
            values.insert("line_spacing".to_string(), json!(self.line_spacing));
            values.insert("letter_spacing".to_string(), json!(self.letter_spacing));
        } else {
            values.insert(
                "primary_color".to_string(),
                Value::String(self.primary_color.clone()),
            );
            values.insert(
                "outline_color".to_string(),
                Value::String(self.outline_color.clone()),
            );
            values.insert(
                "outline_width".to_string(),
                json!(round_float(self.outline_width)),
            );
            values.insert("bold".to_string(), Value::Bool(self.bold));
            values.insert("spacing".to_string(), json!(round_float(self.spacing)));
            values.insert("margin_bottom".to_string(), json!(self.ass_margin_bottom));
            values.insert(
                "secondary".to_string(),
                json!({
                    "font_name": self.secondary.font_name,
                    "font_size": self.secondary.font_size,
                    "color": self.secondary.color,
                    "outline_color": self.secondary.outline_color,
                    "outline_width": round_float(self.secondary.outline_width),
                    "spacing": round_float(self.secondary.spacing),
                }),
            );
        }
    }
}

pub struct StylePage {
    mode: String,
    config_mode_seen: Option<String>,
    config_seen: bool,

    style_names: Vec<String>,
    selected_style: usize,
    current_style: String,
    pending_style_name: Option<String>,
    fonts: Vec<String>,

    values: Map<String, Value>,
    draft: StyleDraft,
    draft_style_name: String,
    draft_dirty: bool,

    preview_text_index: usize,
    preview_orientation_index: usize,
    preview_background: String,
    preview_path: Option<String>,
    preview_loaded_path: Option<String>,
    preview_image: Option<(ImageId, Vec2)>,

    queued_actions: Vec<Action>,
    queued_style_get: Option<String>,
    initialized: bool,
    needs_mode_reload: bool,
    needs_preview: bool,
    pending: Pending,
    error: Option<String>,
    notice: Option<String>,
}

impl Default for StylePage {
    fn default() -> Self {
        Self {
            mode: "rounded".to_string(),
            config_mode_seen: None,
            config_seen: false,
            style_names: Vec::new(),
            selected_style: 0,
            current_style: String::new(),
            pending_style_name: None,
            fonts: Vec::new(),
            values: Map::new(),
            draft: StyleDraft::defaults("rounded"),
            draft_style_name: String::new(),
            draft_dirty: false,
            preview_text_index: 0,
            preview_orientation_index: 0,
            preview_background: String::new(),
            preview_path: None,
            preview_loaded_path: None,
            preview_image: None,
            queued_actions: Vec::new(),
            queued_style_get: None,
            initialized: false,
            needs_mode_reload: false,
            needs_preview: false,
            pending: Pending::default(),
            error: None,
            notice: None,
        }
    }
}

impl StylePage {
    pub fn observe_state(&mut self, _state: &State) {}

    pub fn mark_dispatch_failed(&mut self, message: impl Into<String>) {
        if self.pending.any() {
            self.pending.clear();
            self.pending_style_name = None;
            self.error = Some(message.into());
            self.notice = None;
        }
    }

    pub fn handle_response(&mut self, method: &str, response: &Response) -> Option<Action> {
        match method {
            METHOD_LIST if self.pending.list => self.handle_list_response(response),
            METHOD_FONTS if self.pending.fonts => self.handle_fonts_response(response),
            METHOD_GET if self.pending.get => self.handle_get_response(response),
            METHOD_SAVE if self.pending.save => self.handle_save_response(response),
            METHOD_PREVIEW if self.pending.preview => self.handle_preview_response(response),
            METHOD_IMPORT_FONTS if self.pending.import_fonts => {
                self.handle_import_fonts_response(response)
            }
            METHOD_PICK_FILE if self.pending.pick_fonts || self.pending.pick_background => {
                self.handle_pick_response(response)
            }
            _ => None,
        }
    }

    pub fn handle_event(&mut self, event: &Event) -> bool {
        if event.event != "preview.ready" {
            return false;
        }
        let Some(path) = event
            .data
            .get("image_path")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|path| !path.is_empty())
        else {
            return false;
        };
        let style_matches = event
            .data
            .get("style_name")
            .and_then(Value::as_str)
            .is_none_or(|name| {
                name == self.current_style || self.pending_style_name.as_deref() == Some(name)
            });
        let mode_matches = event
            .data
            .get("mode")
            .and_then(Value::as_str)
            .is_none_or(|mode| mode == self.mode);
        if !style_matches || !mode_matches {
            return false;
        }
        self.preview_path = Some(path.to_string());
        self.pending.preview = false;
        self.error = None;
        true
    }

    fn handle_list_response(&mut self, response: &Response) -> Option<Action> {
        self.pending.list = false;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let Some(result) = response.result.as_ref() else {
            self.error = Some("后台没有返回样式列表".to_string());
            self.notice = None;
            return None;
        };
        match parse_style_list(result) {
            Ok((mode, current, styles)) => {
                self.mode = mode;
                self.needs_mode_reload = false;
                self.style_names = styles;
                self.current_style = current.clone();
                self.selected_style = self
                    .style_names
                    .iter()
                    .position(|name| *name == current)
                    .unwrap_or(0);
                self.draft_style_name = current.clone();
                self.error = None;
                self.pending.get = true;
                Some(raw_request(METHOD_GET, json!({"name": current})))
            }
            Err(message) => {
                self.error = Some(message);
                self.notice = None;
                None
            }
        }
    }

    fn handle_fonts_response(&mut self, response: &Response) -> Option<Action> {
        self.pending.fonts = false;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let Some(result) = response.result.as_ref() else {
            return None;
        };
        let Some(items) = result.get("fonts").and_then(Value::as_array) else {
            self.error = Some("字体列表响应缺少 fonts".to_string());
            self.notice = None;
            return None;
        };
        let mut seen = BTreeSet::new();
        self.fonts = items
            .iter()
            .filter_map(Value::as_str)
            .map(str::trim)
            .filter(|name| !name.is_empty() && seen.insert(name.to_string()))
            .map(str::to_string)
            .collect();
        self.error = None;
        None
    }

    fn handle_get_response(&mut self, response: &Response) -> Option<Action> {
        self.pending.get = false;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let Some(result) = response.result.as_ref() else {
            self.error = Some("后台没有返回样式内容".to_string());
            self.notice = None;
            return None;
        };
        match parse_style_get(result) {
            Ok((name, mode, values)) => {
                self.current_style = name.clone();
                self.mode = mode.clone();
                self.draft_style_name = name.clone();
                self.selected_style = self
                    .style_names
                    .iter()
                    .position(|item| *item == name)
                    .unwrap_or(
                        self.selected_style
                            .min(self.style_names.len().saturating_sub(1)),
                    );
                self.draft = StyleDraft::from_values(&mode, &values);
                self.values = values;
                self.draft_dirty = false;
                self.error = None;
                self.notice = None;
                if let Some(next) = self.queued_style_get.take() {
                    if next != name {
                        self.pending.get = true;
                        return Some(raw_request(METHOD_GET, json!({"name": next})));
                    }
                }
                self.preview_action()
            }
            Err(message) => {
                self.error = Some(message);
                self.notice = None;
                None
            }
        }
    }

    fn handle_save_response(&mut self, response: &Response) -> Option<Action> {
        self.pending.save = false;
        let pending_name = self.pending_style_name.take();
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let result = response.result.as_ref();
        let name = result
            .and_then(|result| result.get("name"))
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|name| !name.is_empty())
            .map(str::to_string)
            .or(pending_name)
            .unwrap_or_else(|| self.draft_style_name.trim().to_string());
        let mode = result
            .and_then(|result| result.get("mode"))
            .and_then(Value::as_str)
            .map(str::to_string)
            .unwrap_or_else(|| self.mode.clone());
        self.current_style = name.clone();
        self.mode = mode;
        self.draft_style_name = name.clone();
        self.draft_dirty = false;
        self.error = None;
        self.notice = Some("样式已保存，正在刷新列表与预览".to_string());
        self.pending.list = true;
        self.queued_actions
            .push(raw_request(METHOD_LIST, json!({})));
        None
    }

    fn handle_preview_response(&mut self, response: &Response) -> Option<Action> {
        self.pending.preview = false;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
        }
        None
    }

    fn handle_import_fonts_response(&mut self, response: &Response) -> Option<Action> {
        self.pending.import_fonts = false;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let Some(result) = response.result.as_ref() else {
            return None;
        };
        let families = result
            .get("families")
            .and_then(Value::as_array)
            .map(|items| {
                items
                    .iter()
                    .filter_map(Value::as_str)
                    .filter(|name| !name.trim().is_empty())
                    .collect::<Vec<_>>()
            })
            .unwrap_or_default();
        let errors = result
            .get("errors")
            .and_then(Value::as_array)
            .map(|items| {
                items
                    .iter()
                    .filter_map(Value::as_str)
                    .map(str::to_string)
                    .collect::<Vec<_>>()
            })
            .unwrap_or_default();
        self.error = (!errors.is_empty()).then(|| errors.join("；"));
        self.notice = if families.is_empty() {
            None
        } else {
            Some(format!("已导入字体：{}", families.join("、")))
        };
        if !families.is_empty() {
            self.pending.fonts = true;
            self.queued_actions
                .push(raw_request(METHOD_FONTS, json!({})));
        }
        None
    }

    fn handle_pick_response(&mut self, response: &Response) -> Option<Action> {
        let for_background = self.pending.pick_background;
        let for_fonts = self.pending.pick_fonts;
        self.pending.pick_background = false;
        self.pending.pick_fonts = false;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let Some(result) = response.result.as_ref().and_then(Value::as_object) else {
            self.error = Some("文件对话框没有返回结果".to_string());
            self.notice = None;
            return None;
        };
        if result
            .get("cancelled")
            .and_then(Value::as_bool)
            .unwrap_or(false)
        {
            self.error = None;
            self.notice = Some(if for_background {
                "已取消选择预览背景".to_string()
            } else {
                "已取消选择字体".to_string()
            });
            return None;
        }
        let paths = result
            .get("paths")
            .and_then(Value::as_array)
            .map(|items| {
                items
                    .iter()
                    .filter_map(Value::as_str)
                    .map(str::trim)
                    .filter(|path| !path.is_empty())
                    .map(str::to_string)
                    .collect::<Vec<_>>()
            })
            .unwrap_or_default();
        if paths.is_empty() {
            self.error = Some("文件对话框没有返回可用路径".to_string());
            self.notice = None;
            return None;
        }
        if for_background {
            let path = paths[0].clone();
            self.preview_background = path.clone();
            self.error = None;
            self.notice = Some("已选择预览背景，正在更新预览".to_string());
            self.queued_actions.push(config_set_action(
                "subtitle_preview_image",
                Value::String(path),
            ));
            return self.preview_action();
        }
        if for_fonts {
            self.pending.import_fonts = true;
            self.error = None;
            self.notice = Some("正在导入字体...".to_string());
            return Some(raw_request(METHOD_IMPORT_FONTS, json!({"paths": paths})));
        }
        None
    }

    fn request_fonts(&mut self, actions: &mut Vec<Action>) {
        if self.pending.fonts {
            return;
        }
        self.pending.fonts = true;
        actions.push(raw_request(METHOD_FONTS, json!({})));
    }

    fn request_list(&mut self, actions: &mut Vec<Action>) {
        if self.pending.list || self.pending.get {
            return;
        }
        self.pending.list = true;
        actions.push(raw_request(METHOD_LIST, json!({})));
    }

    fn request_style_get(&mut self, index: usize, actions: &mut Vec<Action>) {
        let Some(name) = self.style_names.get(index).cloned() else {
            return;
        };
        self.selected_style = index;
        self.draft_style_name = name.clone();
        if self.pending.get {
            self.queued_style_get = Some(name);
            return;
        }
        self.pending.get = true;
        self.error = None;
        self.notice = Some("正在读取样式...".to_string());
        actions.push(raw_request(METHOD_GET, json!({"name": name})));
    }

    fn prepare_new_style(&mut self) {
        let mut index = 1usize;
        let name = loop {
            let candidate = if index == 1 {
                "新样式".to_string()
            } else {
                format!("新样式 {index}")
            };
            if !self.style_names.iter().any(|item| *item == candidate) {
                break candidate;
            }
            index += 1;
        };
        self.mode = self.effective_mode();
        self.draft = StyleDraft::defaults(&self.mode);
        self.values = Map::new();
        self.draft_style_name = name;
        self.draft_dirty = true;
        self.error = None;
        self.notice = Some("已准备新样式，修改名称或参数后点击保存。".to_string());
    }

    fn save_action(&mut self) -> Option<Action> {
        let name = self.draft_style_name.trim().to_string();
        if let Err(message) = validate_style_name(&name) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        if self.pending.save {
            return None;
        }
        let mut values = self.values.clone();
        self.draft.apply_to_values(&self.mode, &mut values);
        self.pending.save = true;
        self.pending_style_name = Some(name.clone());
        self.error = None;
        self.notice = Some("正在保存样式...".to_string());
        Some(raw_request(
            METHOD_SAVE,
            json!({
                "name": name,
                "values": Value::Object(values),
                "mode": self.mode
            }),
        ))
    }

    fn preview_action(&mut self) -> Option<Action> {
        if self.current_style.trim().is_empty() {
            return None;
        }
        if self.pending.preview {
            self.needs_preview = true;
            return None;
        }
        let mut params = Map::new();
        params.insert(
            "name".to_string(),
            Value::String(self.current_style.clone()),
        );
        if self.preview_text_index > 0 {
            if let Some(text) = PREVIEW_TEXTS.get(self.preview_text_index) {
                params.insert(
                    "preview_text".to_string(),
                    Value::String((*text).to_string()),
                );
            }
        }
        if !self.preview_background.trim().is_empty()
            && Path::new(self.preview_background.trim()).is_file()
        {
            params.insert(
                "background_path".to_string(),
                Value::String(self.preview_background.trim().to_string()),
            );
        } else if self.preview_background.trim().is_empty() && self.preview_orientation_index == 1 {
            let portrait = repo_root()
                .join("resource")
                .join("assets")
                .join("default_bg_portrait.png");
            if portrait.is_file() {
                params.insert(
                    "background_path".to_string(),
                    Value::String(portrait.to_string_lossy().to_string()),
                );
            }
        }
        self.pending.preview = true;
        self.needs_preview = false;
        self.error = None;
        Some(raw_request(METHOD_PREVIEW, Value::Object(params)))
    }

    fn schedule_preview(&mut self, actions: &mut Vec<Action>) {
        if let Some(action) = self.preview_action() {
            actions.push(action);
        } else if self.pending.preview {
            self.needs_preview = true;
        }
    }

    fn pick_fonts_action(&mut self) -> Option<Action> {
        if self.pending.pick_fonts || self.pending.import_fonts {
            return None;
        }
        self.pending.pick_fonts = true;
        self.error = None;
        self.notice = None;
        Some(raw_request(
            METHOD_PICK_FILE,
            build_pick_file_params("选择字体文件", FONT_FILTERS, "", "", true, false),
        ))
    }

    fn pick_background_action(&mut self) -> Option<Action> {
        if self.pending.pick_background {
            return None;
        }
        self.pending.pick_background = true;
        self.error = None;
        self.notice = None;
        Some(raw_request(
            METHOD_PICK_FILE,
            build_pick_file_params("选择预览背景", IMAGE_FILTERS, "", "", false, false),
        ))
    }

    fn effective_mode(&self) -> String {
        if matches!(self.mode.as_str(), "ass" | "rounded") {
            self.mode.clone()
        } else {
            mode_from_rendering_label(&self.mode)
        }
    }

    fn sync_preview_image(&mut self, ui: &mut UiKit) {
        if self.preview_path == self.preview_loaded_path {
            return;
        }
        if let Some((old_id, _)) = self.preview_image.take() {
            ui.remove_image(old_id);
        }
        self.preview_loaded_path = self.preview_path.clone();
        let Some(path) = self.preview_path.as_deref() else {
            return;
        };
        match ui.decode_image_file(Path::new(path), 520.0, 340.0) {
            Ok(image) => self.preview_image = Some(image),
            Err(message) => {
                self.preview_image = None;
                self.error = Some(format!("无法读取预览图片：{message}"));
            }
        }
    }

    pub fn draw(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
    ) {
        if !self.queued_actions.is_empty() {
            actions.append(&mut self.queued_actions);
        }

        let layout = if let Some(app_state) =
            app_state.filter(|state| state.is_ready() && !state.config.is_empty())
        {
            let cfg_mode = config_mode(app_state);
            if !self.config_seen {
                self.config_seen = true;
                self.preview_background =
                    config_string(Some(app_state), "subtitle_preview_image", "");
            }
            if self.config_mode_seen.as_deref() != Some(cfg_mode.as_str()) {
                let was_initialized = self.initialized;
                self.config_mode_seen = Some(cfg_mode.clone());
                if was_initialized {
                    self.mode = cfg_mode;
                    self.needs_mode_reload = true;
                } else {
                    self.mode = cfg_mode;
                }
            }
            if !self.initialized && !self.pending.fonts && !self.pending.list {
                self.initialized = true;
                self.request_fonts(actions);
                self.request_list(actions);
            }
            config_string(Some(app_state), "subtitle_layout", "译文在上")
        } else {
            "译文在上".to_string()
        };

        if self.needs_mode_reload && !self.pending.list && !self.pending.get {
            self.needs_mode_reload = false;
            self.request_list(actions);
        }
        if self.needs_preview && !self.pending.preview && !self.pending.get {
            if let Some(action) = self.preview_action() {
                actions.push(action);
            }
        }

        self.sync_preview_image(ui);

        ui.heading("字幕样式");
        ui.secondary("调整字幕字体、颜色、描边与圆角背景，并通过实时预览确认最终效果。");
        ui.space(4.0);

        if let Some(error) = &self.error {
            ui.card(|ui| {
                ui.subheading("需要处理");
                ui.label(error);
            });
            ui.space(3.0);
        } else if let Some(notice) = &self.notice {
            ui.secondary(notice);
            ui.space(2.0);
        }

        let mut local_actions = Vec::new();
        ui.weighted_row(&[1.35, 1.0], 16.0, |ui, column| {
            if column == 0 {
                self.draw_preview_panel(ui, &mut local_actions);
            } else {
                ui.scroll("style_settings_scroll", 720.0, |ui| {
                    self.draw_settings_panel(ui, &layout, app_state, &mut local_actions);
                });
            }
        });
        actions.append(&mut local_actions);
    }

    fn draw_preview_panel(&mut self, ui: &mut UiKit, actions: &mut Vec<Action>) {
        let mut select_style = false;
        let mut new_style = false;
        let mut save_style = false;
        let mut import_fonts = false;
        let mut refresh = false;
        let mut preview_changed = false;
        let mut reset_background = false;
        let mut pick_background = false;

        ui.card(|ui| {
            ui.horizontal(|ui| {
                ui.subheading("实时预览");
                ui.secondary(if self.mode == "rounded" {
                    "圆角背景模式"
                } else {
                    "ASS 样式模式"
                });
            });
            ui.space(2.0);
            if let Some((image_id, size)) = self.preview_image {
                ui.horizontal_centered(|ui| {
                    ui.image(image_id, size);
                });
            } else {
                ui.space(24.0);
                ui.horizontal_centered(|ui| {
                    ui.secondary(
                        if self.pending.preview || self.pending.get || self.pending.list {
                            "正在生成字幕预览..."
                        } else {
                            "保存样式后点击刷新预览"
                        },
                    )
                });
                ui.space(24.0);
            }
            ui.space(2.0);
            ui.separator();
            ui.space(2.0);

            ui.horizontal(|ui| {
                ui.label("字幕样式");
                if self.style_names.is_empty() {
                    ui.secondary("尚未读取样式列表");
                } else {
                    let names = self.style_names.clone();
                    let refs = names.iter().map(String::as_str).collect::<Vec<_>>();
                    let selected = self.selected_style.min(names.len() - 1);
                    self.selected_style = selected;
                    if ui.combo(&mut self.selected_style, &refs, 150.0) {
                        select_style = true;
                    }
                }
                if ui.add(Button::new("新建样式").icon(Icon::Plus)).clicked() {
                    new_style = true;
                }
                if ui.add(Button::new("导入字体").icon(Icon::Pencil)).clicked() {
                    import_fonts = true;
                }
                if ui.add(Button::new("刷新").icon(Icon::Grid)).clicked() {
                    refresh = true;
                }
            });
            ui.space(2.0);
            ui.horizontal(|ui| {
                ui.label("样式名称");
                if ui
                    .add(
                        TextEdit::new(&mut self.draft_style_name)
                            .hint("输入样式名称")
                            .width(180.0),
                    )
                    .changed
                {
                    self.draft_dirty = true;
                }
                if ui
                    .prominent_button(if self.pending.save {
                        "正在保存..."
                    } else {
                        "保存样式并预览"
                    })
                    .clicked()
                {
                    save_style = true;
                }
            });
            ui.caption(if self.draft_dirty {
                "当前样式有未保存修改，保存后后台会重新生成预览。"
            } else if self.current_style.is_empty() {
                "等待读取当前样式。"
            } else {
                "预览图来自后台的真实 ASS / 圆角背景渲染结果。"
            });

            ui.space(3.0);
            ui.separator();
            ui.space(2.0);
            ui.subheading("预览设置");
            ui.horizontal(|ui| {
                ui.label("预览文字");
                let labels = PREVIEW_TEXT_LABELS
                    .iter()
                    .map(|text| (*text).to_string())
                    .collect::<Vec<_>>();
                let refs = labels.iter().map(String::as_str).collect::<Vec<_>>();
                if ui.combo(&mut self.preview_text_index, &refs, 150.0) {
                    preview_changed = true;
                }
            });
            ui.horizontal(|ui| {
                ui.label("预览方向");
                let mut orientation = self.preview_orientation_index.min(1);
                if ui.combo(&mut orientation, &["横屏", "竖屏"], 150.0) {
                    self.preview_orientation_index = orientation;
                    preview_changed = true;
                }
            });
            ui.label("预览背景");
            ui.horizontal(|ui| {
                let _ = ui
                    .add(
                        TextEdit::new(&mut self.preview_background)
                            .hint("留空时使用内置背景")
                            .width(230.0),
                    )
                    .changed;
                if ui.button("选择图片").clicked() {
                    pick_background = true;
                }
                if ui.button("默认背景").clicked() {
                    reset_background = true;
                }
            });
        });

        if select_style {
            let selected_name = self
                .style_names
                .get(self.selected_style)
                .cloned()
                .unwrap_or_default();
            if self.draft_dirty && selected_name != self.current_style {
                self.selected_style = self
                    .style_names
                    .iter()
                    .position(|name| *name == self.current_style)
                    .unwrap_or(0);
                self.draft_style_name = self.current_style.clone();
                self.error = Some("当前样式有未保存修改，请先保存后再切换样式。".to_string());
                self.notice = None;
            } else {
                self.request_style_get(self.selected_style, actions);
            }
        } else if new_style {
            if self.draft_dirty {
                self.error = Some("当前样式有未保存修改，请先保存后再新建样式。".to_string());
                self.notice = None;
            } else {
                self.prepare_new_style();
            }
        } else if save_style {
            if let Some(action) = self.save_action() {
                actions.push(action);
            }
        } else if import_fonts {
            if let Some(action) = self.pick_fonts_action() {
                actions.push(action);
            }
        } else if refresh {
            if self.draft_dirty {
                self.error = Some("当前样式有未保存修改，请先保存后再刷新。".to_string());
                self.notice = None;
            } else if !self.pending.list && !self.pending.get {
                self.request_fonts(actions);
                self.request_list(actions);
            }
        } else if preview_changed {
            self.schedule_preview(actions);
        } else if pick_background {
            if let Some(action) = self.pick_background_action() {
                actions.push(action);
            }
        } else if reset_background {
            self.preview_background.clear();
            self.notice = Some("已恢复默认预览背景".to_string());
            self.error = None;
            actions.push(config_set_action(
                "subtitle_preview_image",
                Value::String(String::new()),
            ));
            self.schedule_preview(actions);
        }
    }

    fn draw_settings_panel(
        &mut self,
        ui: &mut UiKit,
        layout: &str,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
    ) {
        let mut mode_changed: Option<String> = None;
        let mut layout_changed: Option<String> = None;
        let mut dirty = false;

        ui.card(|ui| {
            ui.subheading("字幕排布");
            ui.horizontal(|ui| {
                ui.label("渲染模式");
                let mut selected = if self.mode == "rounded" { 1 } else { 0 };
                if ui.combo(&mut selected, MODE_LABELS, 160.0) {
                    let next = if selected == 1 { "rounded" } else { "ass" };
                    if next != self.mode {
                        if self.draft_dirty {
                            self.error = Some(
                                "当前样式有未保存修改，请先保存后再切换渲染模式。".to_string(),
                            );
                            self.notice = None;
                        } else {
                            self.mode = next.to_string();
                            self.draft = StyleDraft::from_values(&self.mode, &self.values);
                            mode_changed = Some(
                                if next == "rounded" {
                                    "圆角背景"
                                } else {
                                    "ASS 样式"
                                }
                                .to_string(),
                            );
                        }
                    }
                }
            });
            ui.horizontal(|ui| {
                ui.label("字幕排布");
                let mut layout_index = LAYOUT_LABELS
                    .iter()
                    .position(|value| *value == layout)
                    .unwrap_or(0);
                if ui.combo(&mut layout_index, LAYOUT_LABELS, 160.0) {
                    let next = LAYOUT_LABELS[layout_index];
                    if next != layout {
                        layout_changed = Some(next.to_string());
                    }
                }
            });
        });

        if let Some(mode_label) = mode_changed {
            actions.push(config_set_action(
                "subtitle_render_mode",
                Value::String(mode_label),
            ));
            self.needs_mode_reload = true;
            self.notice = Some("正在切换渲染模式并读取对应样式...".to_string());
            self.error = None;
            self.pending_style_name = None;
        } else if let Some(next_layout) = layout_changed {
            actions.push(config_set_action(
                "subtitle_layout",
                Value::String(next_layout),
            ));
            self.schedule_preview(actions);
        }

        ui.space(3.0);
        if self.mode == "rounded" {
            let fonts = &self.fonts;
            let draft = &mut self.draft;
            ui.card(|ui| {
                ui.subheading("圆角背景样式");
                draw_font_field(ui, "字体", &mut draft.font_name, fonts, 168.0, &mut dirty);
                draw_int_field(
                    ui,
                    "字体大小",
                    &mut draft.font_size,
                    16,
                    120,
                    0.5,
                    &mut dirty,
                );
                draw_color_field(ui, "文字颜色", &mut draft.text_color, &mut dirty);
                draw_color_field(ui, "背景颜色", &mut draft.bg_color, &mut dirty);
                draw_int_field(
                    ui,
                    "圆角半径",
                    &mut draft.corner_radius,
                    0,
                    50,
                    0.5,
                    &mut dirty,
                );
                draw_int_field(
                    ui,
                    "水平内边距",
                    &mut draft.padding_h,
                    4,
                    100,
                    0.5,
                    &mut dirty,
                );
                draw_int_field(
                    ui,
                    "垂直内边距",
                    &mut draft.padding_v,
                    4,
                    50,
                    0.5,
                    &mut dirty,
                );
                draw_int_field(
                    ui,
                    "底部边距",
                    &mut draft.rounded_margin_bottom,
                    20,
                    300,
                    0.5,
                    &mut dirty,
                );
                draw_int_field(
                    ui,
                    "行间距",
                    &mut draft.line_spacing,
                    0,
                    50,
                    0.5,
                    &mut dirty,
                );
                draw_int_field(
                    ui,
                    "字符间距",
                    &mut draft.letter_spacing,
                    0,
                    20,
                    0.5,
                    &mut dirty,
                );
            });
        } else {
            let fonts = &self.fonts;
            let draft = &mut self.draft;
            ui.card(|ui| {
                ui.subheading("主字幕样式");
                draw_font_field(
                    ui,
                    "主字幕字体",
                    &mut draft.font_name,
                    fonts,
                    164.0,
                    &mut dirty,
                );
                draw_int_field(
                    ui,
                    "主字幕字号",
                    &mut draft.font_size,
                    8,
                    1000,
                    1.0,
                    &mut dirty,
                );
                draw_float_field(
                    ui,
                    "主字幕间距",
                    &mut draft.spacing,
                    0.0,
                    10.0,
                    0.05,
                    1,
                    &mut dirty,
                );
                draw_color_field(ui, "主字幕颜色", &mut draft.primary_color, &mut dirty);
                draw_color_field(ui, "边框颜色", &mut draft.outline_color, &mut dirty);
                draw_float_field(
                    ui,
                    "边框大小",
                    &mut draft.outline_width,
                    0.0,
                    10.0,
                    0.05,
                    1,
                    &mut dirty,
                );
                ui.horizontal(|ui| {
                    ui.label("粗体");
                    if ui.toggle(&mut draft.bold, "启用粗体").changed {
                        dirty = true;
                    }
                });
                draw_int_field(
                    ui,
                    "底部边距",
                    &mut draft.ass_margin_bottom,
                    0,
                    1000,
                    0.5,
                    &mut dirty,
                );
            });
            ui.space(3.0);
            ui.card(|ui| {
                ui.subheading("副字幕样式");
                draw_font_field(
                    ui,
                    "副字幕字体",
                    &mut draft.secondary.font_name,
                    fonts,
                    164.0,
                    &mut dirty,
                );
                draw_int_field(
                    ui,
                    "副字幕字号",
                    &mut draft.secondary.font_size,
                    8,
                    1000,
                    1.0,
                    &mut dirty,
                );
                draw_float_field(
                    ui,
                    "副字幕间距",
                    &mut draft.secondary.spacing,
                    0.0,
                    50.0,
                    0.05,
                    1,
                    &mut dirty,
                );
                draw_color_field(ui, "副字幕颜色", &mut draft.secondary.color, &mut dirty);
                draw_color_field(
                    ui,
                    "边框颜色",
                    &mut draft.secondary.outline_color,
                    &mut dirty,
                );
                draw_float_field(
                    ui,
                    "边框大小",
                    &mut draft.secondary.outline_width,
                    0.0,
                    50.0,
                    0.05,
                    1,
                    &mut dirty,
                );
            });
        }

        if dirty {
            self.draft_dirty = true;
        }
        let _ = app_state;
    }
}

fn draw_font_field(
    ui: &mut UiKit,
    label: &str,
    value: &mut String,
    fonts: &[String],
    width: f32,
    changed: &mut bool,
) {
    ui.horizontal(|ui| {
        ui.label(label);
        if draw_string_combo(ui, value, fonts, width) {
            *changed = true;
        }
    });
}

fn draw_string_combo(ui: &mut UiKit, value: &mut String, choices: &[String], width: f32) -> bool {
    let (labels, mut selected) = choice_labels(choices, value);
    let refs = labels.iter().map(String::as_str).collect::<Vec<_>>();
    if ui.combo(&mut selected, &refs, width) {
        let next = labels
            .get(selected)
            .map(|label| label.strip_suffix("（当前）").unwrap_or(label).to_string())
            .unwrap_or_default();
        if next != *value {
            *value = next;
            return true;
        }
    }
    false
}

fn choice_labels(choices: &[String], current: &str) -> (Vec<String>, usize) {
    let mut labels = choices.to_vec();
    if let Some(index) = labels.iter().position(|item| item == current) {
        return (labels, index);
    }
    labels.push(format!("{current}（当前）"));
    let index = labels.len() - 1;
    (labels, index)
}

fn draw_int_field(
    ui: &mut UiKit,
    label: &str,
    value: &mut i32,
    min: i32,
    max: i32,
    speed: f32,
    changed: &mut bool,
) {
    ui.horizontal(|ui| {
        ui.label(label);
        let mut number = *value as f32;
        if ui
            .add(
                DragValue::new(&mut number)
                    .range(min as f32..=max as f32)
                    .speed(speed)
                    .decimals(0),
            )
            .changed
        {
            let next = number.round() as i32;
            if next != *value {
                *value = next;
                *changed = true;
            }
        }
    });
}

fn draw_float_field(
    ui: &mut UiKit,
    label: &str,
    value: &mut f32,
    min: f32,
    max: f32,
    speed: f32,
    decimals: usize,
    changed: &mut bool,
) {
    ui.horizontal(|ui| {
        ui.label(label);
        if ui
            .add(
                DragValue::new(value)
                    .range(min..=max)
                    .speed(speed)
                    .decimals(decimals),
            )
            .changed
        {
            *changed = true;
        }
    });
}

fn draw_color_field(ui: &mut UiKit, label: &str, value: &mut String, changed: &mut bool) {
    ui.horizontal(|ui| {
        ui.label(label);
        let with_alpha = value.trim().trim_start_matches('#').chars().count() == 8;
        let mut color = parse_hex_color(value);
        let old_alpha = color.a;
        if ui.add(ColorPicker::new(&mut color)).changed {
            let corrected = if with_alpha {
                color.alpha(old_alpha)
            } else {
                color.alpha(1.0)
            };
            let formatted = format_hex_color(corrected, with_alpha);
            if formatted != *value {
                *value = formatted;
                *changed = true;
            }
        }
        if ui
            .add(TextEdit::new(value).hint("#RRGGBB").width(106.0))
            .changed
        {
            *changed = true;
        }
    });
}

fn parse_style_list(value: &Value) -> Result<(String, String, Vec<String>), String> {
    let obj = value
        .as_object()
        .ok_or_else(|| "样式列表响应不是对象".to_string())?;
    let mode = obj
        .get("mode")
        .and_then(Value::as_str)
        .filter(|mode| matches!(*mode, "ass" | "rounded"))
        .ok_or_else(|| "样式列表缺少有效的 mode".to_string())?
        .to_string();
    let current = obj
        .get("current")
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|name| !name.is_empty())
        .unwrap_or("default")
        .to_string();
    let items = obj
        .get("styles")
        .and_then(Value::as_array)
        .ok_or_else(|| "样式列表响应缺少 styles".to_string())?;
    let mut seen = BTreeSet::new();
    let mut styles = items
        .iter()
        .filter_map(Value::as_str)
        .map(str::trim)
        .filter(|name| !name.is_empty() && seen.insert(name.to_string()))
        .map(str::to_string)
        .collect::<Vec<_>>();
    if styles.is_empty() {
        styles.push("default".to_string());
    }
    if !styles.iter().any(|name| *name == "default") {
        styles.insert(0, "default".to_string());
    }
    Ok((mode, current, styles))
}

fn parse_style_get(value: &Value) -> Result<(String, String, Map<String, Value>), String> {
    let obj = value
        .as_object()
        .ok_or_else(|| "样式响应不是对象".to_string())?;
    let name = obj
        .get("name")
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|name| !name.is_empty())
        .ok_or_else(|| "样式响应缺少 name".to_string())?
        .to_string();
    let mode = obj
        .get("mode")
        .and_then(Value::as_str)
        .filter(|mode| matches!(*mode, "ass" | "rounded"))
        .ok_or_else(|| "样式响应缺少有效的 mode".to_string())?
        .to_string();
    let values = obj
        .get("values")
        .and_then(Value::as_object)
        .ok_or_else(|| "样式响应缺少 values 对象".to_string())?
        .clone();
    Ok((name, mode, values))
}

fn validate_style_name(name: &str) -> Result<(), String> {
    if name.is_empty() {
        return Err("样式名称不能为空".to_string());
    }
    if name == "." || name == ".." || name.chars().any(|ch| "/\\:*?\"<>|".contains(ch)) {
        return Err("样式名称不能包含 / \\ : * ? \" < > | 等字符".to_string());
    }
    Ok(())
}

fn map_string(values: &Map<String, Value>, key: &str, default: &str) -> String {
    values
        .get(key)
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|value| !value.is_empty())
        .unwrap_or(default)
        .to_string()
}

fn map_i32(values: &Map<String, Value>, key: &str, default: i32) -> i32 {
    values
        .get(key)
        .and_then(|value| {
            value
                .as_i64()
                .or_else(|| value.as_f64().map(|number| number.round() as i64))
        })
        .map(|number| number.clamp(i32::MIN as i64, i32::MAX as i64) as i32)
        .unwrap_or(default)
}

fn map_f32(values: &Map<String, Value>, key: &str, default: f32) -> f32 {
    values
        .get(key)
        .and_then(Value::as_f64)
        .map(|number| number as f32)
        .unwrap_or(default)
}

fn map_bool(values: &Map<String, Value>, key: &str, default: bool) -> bool {
    values.get(key).and_then(Value::as_bool).unwrap_or(default)
}

fn parse_hex_color(input: &str) -> Color {
    let raw = input.trim().trim_start_matches('#');
    if !raw.chars().all(|ch| ch.is_ascii_hexdigit()) {
        return Color::WHITE;
    }
    match raw.len() {
        6 => u32::from_str_radix(raw, 16)
            .map(Color::hex)
            .unwrap_or(Color::WHITE),
        8 => {
            let rgb = u32::from_str_radix(&raw[..6], 16)
                .map(Color::hex)
                .unwrap_or(Color::WHITE);
            let alpha = u8::from_str_radix(&raw[6..], 16).unwrap_or(255) as f32 / 255.0;
            rgb.alpha(alpha)
        }
        _ => Color::WHITE,
    }
}

fn format_hex_color(color: Color, with_alpha: bool) -> String {
    let channel = |value: f32| (value.clamp(0.0, 1.0) * 255.0).round() as u8;
    if with_alpha {
        format!(
            "#{:02X}{:02X}{:02X}{:02X}",
            channel(color.r),
            channel(color.g),
            channel(color.b),
            channel(color.a)
        )
    } else {
        format!(
            "#{:02X}{:02X}{:02X}",
            channel(color.r),
            channel(color.g),
            channel(color.b)
        )
    }
}

fn round_float(value: f32) -> f64 {
    (value as f64 * 1000.0).round() / 1000.0
}

fn mode_from_rendering_label(value: &str) -> String {
    if value == "圆角背景" || value == "rounded" {
        "rounded".to_string()
    } else {
        "ass".to_string()
    }
}

fn config_mode(app_state: &AppState) -> String {
    mode_from_rendering_label(&config_string(
        Some(app_state),
        "subtitle_render_mode",
        "圆角背景",
    ))
}

fn config_string(app_state: Option<&AppState>, key: &str, default: &str) -> String {
    app_state
        .and_then(|state| state.config.get(key))
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|value| !value.is_empty())
        .unwrap_or(default)
        .to_string()
}

fn config_set_action(key: &str, value: Value) -> Action {
    let mut values = Map::new();
    values.insert(key.to_string(), value);
    Action::ConfigSet { values }
}

fn raw_request(method: &str, params: Value) -> Action {
    Action::RawRequest {
        method: method.to_string(),
        params,
    }
}

fn response_error(response: &Response) -> Option<String> {
    if response.ok {
        return None;
    }
    Some(match &response.error {
        Some(error) => format!("{}: {}", error.code, error.message),
        None => "后台返回失败，但没有提供错误信息".to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bridge::{BridgeError, Event, RequestId};

    fn success(result: Value) -> Response {
        Response::success(RequestId::new("style-test"), result)
    }

    fn failure(code: &str, message: &str) -> Response {
        Response::failure(
            Some(RequestId::new("style-test")),
            BridgeError::new(code, message),
        )
    }

    fn loaded_page() -> StylePage {
        let mut page = StylePage::default();
        page.initialized = true;
        page.pending.list = true;
        let follow = page.handle_response(
            METHOD_LIST,
            &success(json!({
                "mode": "rounded",
                "current": "default",
                "styles": ["default", "夜间"]
            })),
        );
        assert!(matches!(follow, Some(Action::RawRequest { method, .. }) if method == METHOD_GET));
        page.handle_response(
            METHOD_GET,
            &success(json!({
                "name": "default",
                "mode": "rounded",
                "values": {
                    "font_name": "Microsoft YaHei",
                    "font_size": 48,
                    "text_color": "#FFFFFF",
                    "bg_color": "#191919C8",
                    "corner_radius": 16,
                    "custom_future_field": {"keep": true}
                }
            })),
        );
        page
    }

    #[test]
    fn color_parser_preserves_alpha_and_formats_both_forms() {
        let rgb = parse_hex_color("#12ABEF");
        assert_eq!(format_hex_color(rgb, false), "#12ABEF");
        let rgba = parse_hex_color("#191919C8");
        assert_eq!(format_hex_color(rgba, true), "#191919C8");
        assert!((rgba.a - 200.0 / 255.0).abs() < 0.001);
        assert_eq!(parse_hex_color("not-a-color"), Color::WHITE);
    }

    #[test]
    fn list_response_parses_and_selects_current_style() {
        let mut page = StylePage::default();
        page.pending.list = true;
        let action = page.handle_response(
            METHOD_LIST,
            &success(json!({
                "mode": "ass",
                "current": "夜间",
                "styles": ["default", "夜间", "夜间"]
            })),
        );
        assert_eq!(page.mode, "ass");
        assert_eq!(page.style_names, vec!["default", "夜间"]);
        assert_eq!(page.selected_style, 1);
        assert_eq!(page.current_style, "夜间");
        assert!(
            matches!(action, Some(Action::RawRequest { method, params }) if method == METHOD_GET && params["name"] == "夜间")
        );
    }

    #[test]
    fn get_response_populates_draft_and_requests_preview() {
        let mut page = StylePage::default();
        page.style_names = vec!["default".to_string()];
        page.pending.get = true;
        let action = page.handle_response(
            METHOD_GET,
            &success(json!({
                "name": "default",
                "mode": "rounded",
                "values": {
                    "font_name": "Microsoft YaHei",
                    "font_size": 48,
                    "bg_color": "#191919C8",
                    "future_field": 7
                }
            })),
        );
        assert_eq!(page.draft.font_name, "Microsoft YaHei");
        assert_eq!(page.draft.font_size, 48);
        assert_eq!(page.values["future_field"], json!(7));
        assert!(!page.draft_dirty);
        assert!(page.pending.preview);
        assert!(
            matches!(action, Some(Action::RawRequest { method, params }) if method == METHOD_PREVIEW && params["name"] == "default")
        );
    }

    #[test]
    fn rounded_save_updates_known_fields_and_keeps_unknown_fields() {
        let mut page = loaded_page();
        page.draft.font_size = 60;
        page.draft.bg_color = "#112233CC".to_string();
        let action = page.save_action().expect("save action");
        match action {
            Action::RawRequest { method, params } => {
                assert_eq!(method, METHOD_SAVE);
                assert_eq!(params["mode"], "rounded");
                assert_eq!(params["values"]["font_size"], json!(60));
                assert_eq!(params["values"]["bg_color"], json!("#112233CC"));
                assert_eq!(
                    params["values"]["custom_future_field"],
                    json!({"keep": true})
                );
                assert_eq!(params["values"]["font_name"], json!("Microsoft YaHei"));
            }
            other => panic!("unexpected action: {other:?}"),
        }
    }

    #[test]
    fn ass_save_writes_primary_and_secondary_without_dropping_unknowns() {
        let mut values = Map::new();
        values.insert("future_key".to_string(), json!("keep-me"));
        let mut page = StylePage::default();
        page.mode = "ass".to_string();
        page.current_style = "default".to_string();
        page.style_names = vec!["default".to_string()];
        page.values = values;
        page.draft = StyleDraft::defaults("ass");
        page.draft.primary_color = "#FF0000".to_string();
        page.draft.secondary.font_size = 32;
        page.draft_style_name = "default".to_string();
        let action = page.save_action().expect("save action");
        match action {
            Action::RawRequest { method, params } => {
                assert_eq!(method, METHOD_SAVE);
                assert_eq!(params["values"]["future_key"], json!("keep-me"));
                assert_eq!(params["values"]["primary_color"], json!("#FF0000"));
                assert_eq!(params["values"]["secondary"]["font_size"], json!(32));
                assert_eq!(params["values"]["secondary"]["font_name"], json!("Arial"));
            }
            other => panic!("unexpected action: {other:?}"),
        }
    }

    #[test]
    fn invalid_style_names_are_rejected_before_sending() {
        let mut page = loaded_page();
        for name in ["", "  ", "a/b", ".."] {
            page.draft_style_name = name.to_string();
            assert!(page.save_action().is_none(), "name should fail: {name:?}");
            assert!(page.error.is_some());
            assert!(!page.pending.save);
        }
    }

    #[test]
    fn save_response_clears_pending_and_queues_list_refresh() {
        let mut page = loaded_page();
        page.draft_style_name = "fresh".to_string();
        let _ = page.save_action();
        page.handle_response(
            METHOD_SAVE,
            &success(json!({"name": "fresh", "mode": "rounded", "preview_pending": true})),
        );
        assert!(!page.pending.save);
        assert_eq!(page.current_style, "fresh");
        assert!(!page.draft_dirty);
        assert!(page.pending.list);
        assert!(matches!(
            page.queued_actions.last(),
            Some(Action::RawRequest { method, .. }) if method == METHOD_LIST
        ));
    }

    #[test]
    fn preview_event_only_accepts_matching_style_and_mode() {
        let mut page = loaded_page();
        assert!(!page.handle_event(&Event::new(
            "preview.ready",
            json!({"style_name": "other", "mode": "rounded", "image_path": "C:\\x.png"})
        )));
        assert!(!page.handle_event(&Event::new(
            "preview.ready",
            json!({"style_name": "default", "mode": "ass", "image_path": "C:\\x.png"})
        )));
        assert!(page.handle_event(&Event::new(
            "preview.ready",
            json!({"style_name": "default", "mode": "rounded", "image_path": "C:\\x.png"})
        )));
        assert_eq!(page.preview_path.as_deref(), Some("C:\\x.png"));
    }

    #[test]
    fn cancelled_font_picker_clears_flag_and_reports_cancel() {
        let mut page = loaded_page();
        page.pending.pick_fonts = true;
        let action = page.handle_response(
            METHOD_PICK_FILE,
            &success(json!({"paths": [], "cancelled": true})),
        );
        assert!(action.is_none());
        assert!(!page.pending.pick_fonts);
        assert!(page.notice.as_deref().unwrap().contains("取消"));
    }

    #[test]
    fn selected_fonts_follow_up_with_import_fonts_and_refresh_fonts() {
        let mut page = loaded_page();
        page.pending.pick_fonts = true;
        let action = page.handle_response(
            METHOD_PICK_FILE,
            &success(
                json!({"paths": ["C:\\fonts\\a.ttf", "C:\\fonts\\b.otf"], "cancelled": false}),
            ),
        );
        assert!(page.pending.import_fonts);
        match action {
            Some(Action::RawRequest { method, params }) => {
                assert_eq!(method, METHOD_IMPORT_FONTS);
                assert_eq!(params["paths"].as_array().unwrap().len(), 2);
            }
            other => panic!("unexpected action: {other:?}"),
        }
        page.handle_response(
            METHOD_IMPORT_FONTS,
            &success(json!({"families": ["Demo Font"], "errors": []})),
        );
        assert!(page.pending.fonts);
        assert!(matches!(
            page.queued_actions.last(),
            Some(Action::RawRequest { method, .. }) if method == METHOD_FONTS
        ));
    }

    #[test]
    fn selected_background_queues_config_and_requests_preview() {
        let mut page = loaded_page();
        page.pending.preview = false;
        page.pending.pick_background = true;
        let action = page.handle_response(
            METHOD_PICK_FILE,
            &success(json!({"paths": ["C:\\images\\bg.png"], "cancelled": false})),
        );
        assert_eq!(page.preview_background, "C:\\images\\bg.png");
        assert!(matches!(
            page.queued_actions.last(),
            Some(Action::ConfigSet { values })
                if values["subtitle_preview_image"] == json!("C:\\images\\bg.png")
        ));
        assert!(
            matches!(action, Some(Action::RawRequest { method, .. }) if method == METHOD_PREVIEW)
        );
    }

    #[test]
    fn errors_and_dispatch_failures_clear_pending_state() {
        let mut page = loaded_page();
        page.pending.save = true;
        page.pending_style_name = Some("bad".to_string());
        page.handle_response(METHOD_SAVE, &failure("UNKNOWN_STYLE", "不存在"));
        assert!(!page.pending.save);
        assert!(page.error.as_deref().unwrap().contains("UNKNOWN_STYLE"));

        page.pending.save = true;
        page.mark_dispatch_failed("管道已关闭");
        assert!(!page.pending.any());
        assert_eq!(page.error.as_deref(), Some("管道已关闭"));
    }

    #[test]
    fn unknown_current_font_is_kept_in_combo_labels() {
        let choices = vec!["Arial".to_string(), "Noto Sans SC".to_string()];
        let (labels, selected) = choice_labels(&choices, "Custom Font");
        assert_eq!(selected, 2);
        assert_eq!(labels[selected], "Custom Font（当前）");
    }
}

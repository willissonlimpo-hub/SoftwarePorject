use crate::ui_temp::state::LogEntry;
use eframe::egui;

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Response {
    pub clicked: bool,
    pub changed: bool,
}

impl Response {
    pub fn clicked(&self) -> bool {
        self.clicked
    }

    pub fn changed(&self) -> bool {
        self.changed
    }
}

impl From<egui::Response> for Response {
    fn from(response: egui::Response) -> Self {
        Self {
            clicked: response.clicked(),
            changed: response.changed(),
        }
    }
}

pub struct UiKit<'a> {
    ui: &'a mut egui::Ui,
}

impl<'a> UiKit<'a> {
    pub fn new(ui: &'a mut egui::Ui) -> Self {
        Self { ui }
    }

    pub fn heading(&mut self, text: &str) {
        self.ui.heading(text);
    }

    pub fn label(&mut self, text: &str) {
        self.ui.label(text);
    }

    pub fn secondary(&mut self, text: &str) {
        self.ui.label(egui::RichText::new(text).weak().small());
    }

    pub fn monospace(&mut self, text: &str) {
        self.ui.monospace(text);
    }

    pub fn separator(&mut self) {
        self.ui.separator();
    }

    pub fn button(&mut self, text: &str) -> Response {
        self.ui.add(egui::Button::new(text)).into()
    }

    pub fn prominent_button(&mut self, text: &str) -> Response {
        let fill = self.ui.visuals().selection.bg_fill;
        self.ui.add(egui::Button::new(text).fill(fill)).into()
    }

    pub fn selectable(&mut self, selected: bool, text: &str) -> Response {
        self.ui.selectable_label(selected, text).into()
    }

    pub fn text_edit(&mut self, value: &mut String, hint: &str) -> Response {
        self.ui
            .add(
                egui::TextEdit::singleline(value)
                    .hint_text(hint)
                    .desired_width(f32::INFINITY),
            )
            .into()
    }

    pub fn text_edit_multiline(&mut self, value: &mut String, hint: &str, rows: usize) -> Response {
        self.ui
            .add(
                egui::TextEdit::multiline(value)
                    .hint_text(hint)
                    .desired_rows(rows)
                    .desired_width(f32::INFINITY)
                    .font(egui::TextStyle::Monospace),
            )
            .into()
    }

    pub fn toggle(&mut self, value: &mut bool, text: &str) -> Response {
        self.ui.checkbox(value, text).into()
    }

    pub fn horizontal<R>(&mut self, add: impl FnOnce(&mut UiKit<'_>) -> R) -> R {
        self.ui.horizontal(|ui| add(&mut UiKit::new(ui))).inner
    }

    pub fn scroll<R>(
        &mut self,
        id: &str,
        max_height: f32,
        add: impl FnOnce(&mut UiKit<'_>) -> R,
    ) -> R {
        self.ui
            .push_id(id, |ui| {
                egui::ScrollArea::vertical()
                    .id_salt(id)
                    .max_height(max_height)
                    .auto_shrink([false, false])
                    .show(ui, |ui| add(&mut UiKit::new(ui)))
                    .inner
            })
            .inner
    }
}

pub fn draw_log_tail(
    ui: &mut UiKit,
    logs: &[LogEntry],
    id: &str,
    max_height: f32,
    max_entries: usize,
) {
    ui.separator();
    let shown = logs.len().min(max_entries);
    ui.heading(&format!(
        "响应/事件日志（共 {} 条，显示最后 {} 条）",
        logs.len(),
        shown
    ));
    ui.scroll(id, max_height, |ui| {
        if logs.is_empty() {
            ui.secondary("暂无消息");
            return;
        }
        for entry in &logs[logs.len() - shown..] {
            ui.secondary(&entry.label);
            ui.monospace(&entry.json);
        }
    });
}

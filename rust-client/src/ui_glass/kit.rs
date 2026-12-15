use rust_glass::input::Key;
use rust_glass::prelude::*;

pub struct UiKit<'a, 'b> {
    ui: &'a mut Ui<'b>,
}

impl<'a, 'b> UiKit<'a, 'b> {
    pub fn new(ui: &'a mut Ui<'b>) -> Self {
        Self { ui }
    }

    pub fn heading(&mut self, text: &str) {
        self.ui.heading(text);
    }

    pub fn subheading(&mut self, text: &str) {
        self.ui.subheading(text);
    }

    pub fn label(&mut self, text: &str) {
        self.ui.label(text);
    }

    /// Draws a right-aligned label inside a fixed-width slot.
    ///
    /// Sliders show changing numbers next to a right-aligned track. If the
    /// label's natural width changes between `9` and `10`, the whole row moves
    /// under a held pointer and feeds a new value back into the slider. A
    /// fixed slot keeps the track stationary while the number changes.
    pub fn fixed_label(&mut self, text: &str, width: f32) {
        let style = TextStyle::new(self.ui.ctx.theme.body_size);
        let layout = self.ui.layout_text(text, &style);
        let color = self.ui.surface.text_color();
        let height = self.ui.ctx.theme.control_height;
        let rect = self.ui.allocate(vec2(width, height));
        let position = vec2(
            rect.max.x - layout.size.x,
            rect.center().y - layout.size.y * 0.5,
        );
        self.ui.painter().text(position, &layout, color);
    }

    pub fn secondary(&mut self, text: &str) {
        self.ui.secondary(text);
    }

    pub fn caption(&mut self, text: &str) {
        self.ui.caption(text);
    }

    pub fn body_text_height(&mut self, text: &str) -> f32 {
        let style = TextStyle::new(self.ui.ctx.theme.body_size);
        self.ui.layout_text(text, &style).size.y
    }

    pub fn caption_text_height(&mut self, text: &str) -> f32 {
        let style = TextStyle::new(self.ui.ctx.theme.caption_size);
        self.ui.layout_text(text, &style).size.y
    }

    /// A single-line read-only path well. Long paths wrap inside the control
    /// instead of spilling explanatory labels around it.
    pub fn path_display(&mut self, path: &str, placeholder: &str) {
        let width = self.ui.available_width().max(120.0);
        let font = self.ui.ctx.theme.body_size;
        let style = TextStyle::new(font).wrap((width - 28.0).max(60.0));
        let (text, color) = if path.is_empty() {
            (placeholder, self.ui.surface.secondary_color())
        } else {
            (path, self.ui.surface.text_color())
        };
        let layout = self.ui.layout_text(text, &style);
        let height = layout.size.y.max(self.ui.ctx.theme.control_height) + 12.0;
        let rect = self.ui.allocate(vec2(width, height));
        let fill = self.ui.surface.fill_color();
        self.ui.painter().fill(rect, Corner::Radius(14.0), fill);
        let position = vec2(
            rect.min.x + 14.0,
            rect.min.y + (rect.height() - layout.size.y) * 0.5,
        );
        let mut painter = self.ui.painter();
        painter.clip = Rect {
            min: vec2(rect.min.x + 8.0, rect.min.y),
            max: vec2(rect.max.x - 8.0, rect.max.y),
        };
        painter.text(position, &layout, color);
    }

    pub fn strong(&mut self, text: &str) {
        self.ui.strong(text);
    }

    pub fn monospace(&mut self, text: &str) {
        let size = self.ui.ctx.theme.body_size;
        let color = self.ui.surface.text_color();
        self.ui
            .styled_text(text, TextStyle::new(size).mono(), color);
    }

    pub fn separator(&mut self) {
        self.ui.separator();
    }

    pub fn space(&mut self, amount: f32) {
        self.ui.space(amount);
    }

    pub fn available_width(&self) -> f32 {
        self.ui.available_width()
    }

    pub fn button(&mut self, text: &str) -> Response {
        self.ui.button(text)
    }

    pub fn prominent_button(&mut self, text: &str) -> Response {
        self.ui.prominent_button(text)
    }

    pub fn add_enabled<W: Widget>(&mut self, enabled: bool, widget: W) -> Response {
        self.ui.add_enabled(enabled, |ui| ui.add(widget))
    }

    /// Draws a button that stays visible while it cannot be clicked yet.
    pub fn enabled_button(&mut self, text: &str, enabled: bool, prominent: bool) -> Response {
        self.ui.add_enabled(enabled, |ui| {
            if prominent {
                ui.prominent_button(text)
            } else {
                ui.button(text)
            }
        })
    }

    pub fn text_edit<'t>(&mut self, value: &'t mut String, hint: &'t str) -> Response {
        let width = self.ui.available_width().clamp(120.0, 760.0);
        self.ui.add(TextEdit::new(value).hint(hint).width(width))
    }

    pub fn text_edit_multiline<'t>(
        &mut self,
        value: &'t mut String,
        hint: &'t str,
        rows: usize,
    ) -> Response {
        let width = self.ui.available_width().clamp(120.0, 760.0);
        self.ui
            .add(TextEdit::new(value).hint(hint).rows(rows).width(width))
    }

    pub fn text_edit_cell<'t>(
        &mut self,
        value: &'t mut String,
        hint: &'t str,
        rows: usize,
    ) -> Response {
        let width = self.ui.available_width().max(60.0);
        self.ui.add(
            TextEdit::new(value)
                .hint(hint)
                .rows(rows.max(1))
                .width(width),
        )
    }

    /// An inline table editor with a flat fill instead of a glass capsule.
    ///
    /// `TextEdit` already has a glass-surface path that draws only a flat
    /// translucent fill. Temporarily selecting that surface keeps all of the
    /// widget's cursor, selection, undo and IME behaviour while avoiding a
    /// separate liquid-glass shell for every table cell.
    pub fn flat_text_edit_cell<'t>(
        &mut self,
        value: &'t mut String,
        hint: &'t str,
        rows: usize,
    ) -> Response {
        let old_surface = self.ui.surface;
        self.ui.surface = Surface::Glass {
            dark: old_surface.darkness().clamp(0.72, 1.0),
        };
        let response = self.text_edit_cell(value, hint, rows);
        self.ui.surface = old_surface;
        response
    }

    /// A flat, clickable table cell used for read-only subtitle text.
    pub fn clickable_text_cell(&mut self, text: &str, muted: bool, selected: bool) -> Response {
        let width = self.ui.available_width().max(60.0);
        let font = self.ui.ctx.theme.body_size;
        let style = TextStyle::new(font).wrap((width - 8.0).max(24.0));
        let layout = self.ui.layout_text(text, &style);
        let height = layout.size.y.max(self.ui.ctx.theme.control_height);
        let response = self.ui.allocate_response(vec2(width, height), Sense::Click);
        let rect = response.rect;
        if response.hovered || selected {
            let alpha = if response.hovered { 0.42 } else { 0.22 };
            let hover_fill = self.ui.surface.fill_color().fade(alpha);
            self.ui
                .painter()
                .fill(rect, Corner::Radius(8.0), hover_fill);
        }
        if response.hovered {
            self.ui.ctx.cursor = rust_glass::context::Cursor::Pointer;
        }
        let color = if muted {
            self.ui.surface.secondary_color()
        } else {
            self.ui.surface.text_color()
        };
        let position = vec2(
            rect.min.x + 4.0,
            rect.min.y + (rect.height() - layout.size.y) * 0.5,
        );
        self.ui.painter().text(position, &layout, color);
        response
    }

    /// Shows a context menu for `target` while it is open. Returns `Some` when
    /// the closure reports a picked action, and closes the popup in that case.
    pub fn context_menu<R>(
        &mut self,
        target: &Response,
        width: f32,
        add: impl FnOnce(&mut UiKit<'_, '_>) -> Option<R>,
    ) -> Option<R> {
        let id = target.id.with("ctx");
        let mut picked: Option<R> = None;
        rust_glass::widgets::menu::context_menu(self.ui.ctx, target, width, |ui| {
            picked = add(&mut UiKit::new(ui));
        });
        if picked.is_some() {
            self.ui.ctx.set_popup(id, false);
        }
        picked
    }

    pub fn multi_select_modifier(&self) -> bool {
        let modifiers = self.ui.ctx.input.modifiers;
        modifiers.ctrl || modifiers.command
    }

    pub fn range_select_modifier(&self) -> bool {
        self.ui.ctx.input.modifiers.shift
    }

    /// Consumes a command/control shortcut that no text field claimed.
    pub fn take_command_shortcut(&mut self, key: Key) -> bool {
        if !self.multi_select_modifier() {
            return false;
        }
        self.ui.ctx.input.take_key(key)
    }

    /// Consumes a plain shortcut that no focused text field claimed.
    pub fn take_plain_shortcut(&mut self, key: Key) -> bool {
        let modifiers = self.ui.ctx.input.modifiers;
        if modifiers.ctrl || modifiers.command || modifiers.alt {
            return false;
        }
        self.ui.ctx.input.take_key(key)
    }

    pub fn toggle(&mut self, value: &mut bool, text: &str) -> Response {
        self.ui.toggle(value, text)
    }

    pub fn combo(&mut self, selected: &mut usize, options: &[&str], width: f32) -> bool {
        ComboBox::new(selected, options).width(width).show(self.ui)
    }

    pub fn checkbox(&mut self, value: &mut bool, text: &str) -> Response {
        self.ui.checkbox(value, text)
    }

    pub fn card<R>(&mut self, add: impl FnOnce(&mut UiKit<'_, '_>) -> R) -> R {
        if self.ui.ctx.theme.dark {
            self.ui.card(|ui| add(&mut UiKit::new(ui)))
        } else {
            // `Ui::card` is intentionally near-opaque for content. In light
            // mode that turns every group into flat white paper, so use the
            // thick glass material instead and let the backdrop glow through.
            let material = self.ui.ctx.theme.thick;
            self.ui.glass_panel(material, |ui| add(&mut UiKit::new(ui)))
        }
    }

    pub fn horizontal<R>(&mut self, add: impl FnOnce(&mut UiKit<'_, '_>) -> R) -> R {
        self.ui.horizontal(|ui| add(&mut UiKit::new(ui)))
    }

    pub fn horizontal_centered<R>(&mut self, add: impl FnOnce(&mut UiKit<'_, '_>) -> R) -> R {
        self.ui.horizontal_centered(|ui| add(&mut UiKit::new(ui)))
    }

    pub fn horizontal_right<R>(&mut self, add: impl FnOnce(&mut UiKit<'_, '_>) -> R) -> R {
        self.ui.horizontal_right(|ui| add(&mut UiKit::new(ui)))
    }

    pub fn grid(
        &mut self,
        columns: usize,
        gap: f32,
        mut add: impl FnMut(&mut UiKit<'_, '_>, usize),
    ) {
        self.ui.grid(columns, gap, |ui, column| {
            add(&mut UiKit::new(ui), column);
        });
    }

    /// Lays out a single row whose columns have proportional widths.
    ///
    /// `Ui::grid` splits every column equally, which makes compact selection
    /// columns and wide subtitle columns impossible. This keeps rust-glass's
    /// normal text fields and buttons, while letting table-like pages follow
    /// the Qt editor's column proportions.
    pub fn weighted_row(
        &mut self,
        weights: &[f32],
        gap: f32,
        mut add: impl FnMut(&mut UiKit<'_, '_>, usize),
    ) {
        if weights.is_empty() {
            return;
        }
        let available = self.ui.available();
        let total: f32 = weights.iter().copied().sum::<f32>().max(1.0);
        let usable = (available.width() - gap * (weights.len() - 1) as f32).max(1.0);
        let row_id = self.ui.next_id();
        let mut x = available.min.x;
        let mut height = 0.0f32;
        for (column, weight) in weights.iter().copied().enumerate() {
            let width = (usable * weight / total).max(24.0);
            let rect = Rect::from_min_size(
                vec2(x, available.min.y),
                vec2(width, available.height().max(1.0)),
            );
            let (_, used) = self.ui.in_rect_sized(row_id.with(column), rect, |ui| {
                add(&mut UiKit::new(ui), column);
            });
            height = height.max(used.y);
            x += width + gap;
        }
        self.ui.allocate(vec2(available.width(), height));
    }

    pub fn add<W: Widget>(&mut self, widget: W) -> Response {
        self.ui.add(widget)
    }

    pub fn menu_button<R>(
        &mut self,
        button: MenuButton<'_>,
        add: impl FnOnce(&mut UiKit<'_, '_>) -> R,
    ) -> (Response, Option<R>) {
        let mut output = None;
        let response = button.show(self.ui, |ui| {
            output = Some(add(&mut UiKit::new(ui)));
        });
        (response, output)
    }

    pub fn close_popup(&mut self, id: Id) {
        self.ui.ctx.set_popup(id, false);
    }

    pub fn decode_image_file(
        &mut self,
        path: &std::path::Path,
        max_width: f32,
        max_height: f32,
    ) -> Result<(ImageId, Vec2), String> {
        let image = image::open(path).map_err(|err| err.to_string())?;
        let image = image.thumbnail(max_width.round() as u32, max_height.round() as u32);
        let rgba = image.to_rgba8();
        let (width, height) = rgba.dimensions();
        let pixels = rgba.into_raw();
        let image_id = self.ui.ctx.add_image(width, height, pixels);
        Ok((image_id, vec2(width as f32, height as f32)))
    }

    pub fn image(&mut self, id: ImageId, size: Vec2) -> Response {
        self.ui.image(id, size, 12.0)
    }

    pub fn remove_image(&mut self, id: ImageId) {
        self.ui.ctx.remove_image(id);
    }

    pub fn scroll<R>(
        &mut self,
        id: &'static str,
        height: f32,
        add: impl FnOnce(&mut UiKit<'_, '_>) -> R,
    ) -> R {
        ScrollArea::new()
            .id(id)
            .height(height)
            .show(self.ui, |ui| add(&mut UiKit::new(ui)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use rust_glass::context::Order;
    use rust_glass::{Context, Id, Ui};

    #[test]
    fn closed_menu_button_does_not_require_popup_closure() {
        let mut ctx = Context::new();
        ctx.begin_frame(vec2(400.0, 200.0), 1.0, 0.0, &[]);
        let layer = ctx.layer(Id::new("layer"), Order::Content);
        let mut ui = Ui::new(
            &mut ctx,
            layer,
            Id::new("toolbar"),
            rect(20.0, 20.0, 320.0, 80.0),
        );
        let mut kit = UiKit::new(&mut ui);
        let (_response, picked) = kit.menu_button(MenuButton::new("更多"), |_ui| Some(3_usize));
        drop(kit);
        ui.ctx.end_frame();

        assert_eq!(picked, None);
    }
}

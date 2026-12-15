use rust_glass::prelude::{Color, Context, Theme};
use std::path::PathBuf;

/// Appearance chosen by the Rust client itself.
///
/// The theme belongs to the new GUI and is deliberately kept outside the
/// Python/Qt bridge config so changing it never waits for a bridge round trip.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum ThemeMode {
    Light,
    #[default]
    Dark,
    Auto,
}

impl ThemeMode {
    pub const ALL: [Self; 3] = [Self::Light, Self::Dark, Self::Auto];
    pub const LABELS: [&'static str; 3] = ["浅色", "深色", "使用系统设置"];

    pub fn value(self) -> &'static str {
        match self {
            Self::Light => "Light",
            Self::Dark => "Dark",
            Self::Auto => "Auto",
        }
    }

    pub fn from_value(value: &str) -> Option<Self> {
        match value.trim() {
            "Light" | "light" | "浅色" => Some(Self::Light),
            "Dark" | "dark" | "深色" => Some(Self::Dark),
            "Auto" | "auto" | "System" | "系统" => Some(Self::Auto),
            _ => None,
        }
    }

    pub fn index(self) -> usize {
        match self {
            Self::Light => 0,
            Self::Dark => 1,
            Self::Auto => 2,
        }
    }

    pub fn prefers_dark(self) -> bool {
        match self {
            Self::Light => false,
            Self::Dark => true,
            Self::Auto => system_prefers_dark(),
        }
    }

    pub fn load() -> Self {
        preference_path()
            .and_then(|path| std::fs::read_to_string(path).ok())
            .and_then(|value| Self::from_value(&value))
            .unwrap_or_default()
    }

    pub fn save(self) {
        let Some(path) = preference_path() else {
            return;
        };
        if let Some(parent) = path.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        let _ = std::fs::write(path, self.value());
    }

    pub fn apply(self, ctx: &mut Context) {
        let base = Theme::default();
        ctx.theme.regular = base.regular;
        ctx.theme.clear = base.clear;
        ctx.theme.thick = base.thick;
        ctx.theme.lens = base.lens;
        ctx.theme.blob = base.blob;
        ctx.theme.blob_labels = base.blob_labels;
        ctx.theme.dark = self.prefers_dark();
        ctx.theme.accent = Color::hex(0x0A84FF);
        if ctx.theme.dark {
            ctx.theme.glass_tint = 0.42;
        } else {
            // Keep the pastel backdrop visible through light glass. The
            // default light material range maps almost everything to white,
            // which makes panels and controls look like opaque paper.
            ctx.theme.glass_tint = 0.24;
            ctx.theme.thick.light_range = (0.14, 1.0);
            ctx.theme.thick.blur = 8.0;
            ctx.theme.thick.saturation = 1.65;
            ctx.theme.thick.shadow = 0.20;
            ctx.theme.regular.light_range = (0.20, 1.0);
            ctx.theme.regular.saturation = 1.55;
            ctx.theme.clear.light_range = (0.04, 1.0);
        }
    }
}

fn preference_path() -> Option<PathBuf> {
    let base = std::env::var_os("APPDATA")
        .or_else(|| std::env::var_os("LOCALAPPDATA"))
        .or_else(|| std::env::var_os("XDG_CONFIG_HOME"))
        .map(PathBuf::from)
        .or_else(|| std::env::current_dir().ok())?;
    Some(base.join("VideoCaptionerRust").join("theme.txt"))
}

#[cfg(windows)]
fn system_prefers_dark() -> bool {
    use std::os::windows::process::CommandExt;

    let output = std::process::Command::new("reg")
        .args([
            "query",
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            "/v",
            "AppsUseLightTheme",
        ])
        .creation_flags(0x0800_0000)
        .output();
    output
        .ok()
        .and_then(|output| parse_apps_use_light_theme(&String::from_utf8_lossy(&output.stdout)))
        .map(|light| !light)
        .unwrap_or(true)
}

#[cfg(not(windows))]
fn system_prefers_dark() -> bool {
    true
}

fn parse_apps_use_light_theme(output: &str) -> Option<bool> {
    output.lines().find_map(|line| {
        let lower = line.to_ascii_lowercase();
        if !lower.contains("appsuselighttheme") {
            return None;
        }
        line.split_whitespace()
            .last()
            .and_then(|value| {
                let value = value.trim();
                if let Some(hex) = value
                    .strip_prefix("0x")
                    .or_else(|| value.strip_prefix("0X"))
                {
                    u32::from_str_radix(hex, 16).ok()
                } else {
                    value.parse::<u32>().ok()
                }
            })
            .map(|value| value != 0)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn theme_values_round_trip() {
        for mode in ThemeMode::ALL {
            assert_eq!(ThemeMode::from_value(mode.value()), Some(mode));
        }
        assert_eq!(ThemeMode::from_value("invalid"), None);
    }

    #[test]
    fn parses_windows_light_theme_registry_value() {
        let light = "HKEY_CURRENT_USER\\...\r\n    AppsUseLightTheme    REG_DWORD    0x1\r\n";
        let dark = "HKEY_CURRENT_USER\\...\r\n    AppsUseLightTheme    REG_DWORD    0x0\r\n";
        assert_eq!(parse_apps_use_light_theme(light), Some(true));
        assert_eq!(parse_apps_use_light_theme(dark), Some(false));
        assert_eq!(parse_apps_use_light_theme("unrelated output"), None);
    }
}

use crate::app::{Action, AppState};
use crate::bridge::{Response, State};
use crate::ui_glass::kit::UiKit;
use crate::ui_glass::theme::ThemeMode;
use rust_glass::prelude::{Button, Icon, Segmented, TextEdit};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};

pub const METHOD_PICK_FOLDER: &str = "dialog.pick_folder";
pub const METHOD_TEST_CONNECTION: &str = "config.test_connection";
pub const METHOD_OPEN_LANGUAGE: &str = "dialog.open_language";
pub const METHOD_OPEN_PROMPT: &str = "dialog.open_prompt";
pub const METHOD_OPEN_SUBTITLE_SETTINGS: &str = "dialog.open_subtitle_settings";
pub const METHOD_OPEN_TRANSCRIPTION_SETTINGS: &str = "dialog.open_transcription_settings";
pub const METHOD_OPEN_MODEL_MANAGER: &str = "dialog.open_model_manager";
pub const METHOD_CONFIG_SET: &str = "config.set";
pub const METHOD_CONFIG_GET: &str = "config.get";

const SECTIONS: &[&str] = &["模型服务", "处理规则", "应用设置"];

#[derive(Clone, Copy)]
struct ChoiceSpec {
    values: &'static [&'static str],
    labels: &'static [&'static str],
}

const TRANSCRIBE_MODELS: ChoiceSpec = ChoiceSpec {
    values: &[
        "B 接口",
        "J 接口",
        "Whisper [API] ✨",
        "FasterWhisper ✨",
        "WhisperCpp",
    ],
    labels: &[
        "Bcut 接口",
        "CapCut 接口",
        "Whisper [API] ✨",
        "FasterWhisper ✨",
        "WhisperCpp",
    ],
};
const LLM_SERVICES: ChoiceSpec = ChoiceSpec {
    values: &[
        "OpenAI 兼容",
        "SiliconCloud",
        "DeepSeek",
        "Ollama",
        "LM Studio",
        "Gemini",
        "ChatGLM",
    ],
    labels: &[
        "OpenAI 兼容",
        "SiliconCloud",
        "DeepSeek",
        "Ollama",
        "LM Studio",
        "Gemini",
        "ChatGLM",
    ],
};
const LLM_PROVIDERS: &[ProviderSpec] = &[
    ProviderSpec {
        value: "OpenAI 兼容",
        prefix: "openai",
    },
    ProviderSpec {
        value: "SiliconCloud",
        prefix: "silicon_cloud",
    },
    ProviderSpec {
        value: "DeepSeek",
        prefix: "deepseek",
    },
    ProviderSpec {
        value: "Ollama",
        prefix: "ollama",
    },
    ProviderSpec {
        value: "LM Studio",
        prefix: "lm_studio",
    },
    ProviderSpec {
        value: "Gemini",
        prefix: "gemini",
    },
    ProviderSpec {
        value: "ChatGLM",
        prefix: "chatglm",
    },
];
const TRANSLATORS: ChoiceSpec = ChoiceSpec {
    values: &["LLM 大模型翻译", "DeepLx 翻译", "谷歌翻译", "MyMemory 翻译"],
    labels: &["LLM 大模型翻译", "DeepLx 翻译", "谷歌翻译", "MyMemory 翻译"],
};
const SUBTITLE_LAYOUTS: ChoiceSpec = ChoiceSpec {
    values: &["译文在上", "原文在上", "仅译文", "仅原文"],
    labels: &["译文在上", "原文在上", "仅译文", "仅原文"],
};
const VIDEO_QUALITIES: ChoiceSpec = ChoiceSpec {
    values: &["极高质量", "高质量", "中等质量", "低质量"],
    labels: &["极高质量", "高质量", "中等质量", "低质量"],
};
const TARGET_LANGUAGES: &[&str] = &[
    "简体中文",
    "繁体中文",
    "英语",
    "英语(美国)",
    "英语(英国)",
    "日本語",
    "韩语",
    "粤语",
    "泰语",
    "越南语",
    "印尼语",
    "马来语",
    "菲律宾语",
    "法语",
    "德语",
    "西班牙语",
    "西班牙语(拉丁美洲)",
    "俄语",
    "葡萄牙语",
    "葡萄牙语(巴西)",
    "葡萄牙语(葡萄牙)",
    "意大利语",
    "荷兰语",
    "波兰语",
    "土耳其语",
    "希腊语",
    "捷克语",
    "瑞典语",
    "丹麦语",
    "芬兰语",
    "挪威语",
    "匈牙利语",
    "罗马尼亚语",
];
const TARGET_LANGUAGE_LABELS: &[&str] = TARGET_LANGUAGES;
const TARGET_LANGUAGE_SPEC: ChoiceSpec = ChoiceSpec {
    values: TARGET_LANGUAGES,
    labels: TARGET_LANGUAGE_LABELS,
};
const APP_LANGUAGES: ChoiceSpec = ChoiceSpec {
    values: &["zh_CN", "zh_HK", "en_US", "Auto"],
    labels: &["简体中文", "繁體中文", "English", "使用系统设置"],
};
const DPI_SCALES: ChoiceSpec = ChoiceSpec {
    values: &["1", "1.25", "1.5", "1.75", "2", "Auto"],
    labels: &["100%", "125%", "150%", "175%", "200%", "使用系统设置"],
};

#[derive(Clone, Copy)]
struct ProviderSpec {
    value: &'static str,
    prefix: &'static str,
}

impl ProviderSpec {
    fn api_base_key(self) -> String {
        format!("{}_api_base", self.prefix)
    }

    fn api_key_key(self) -> String {
        format!("{}_api_key", self.prefix)
    }

    fn model_key(self) -> String {
        format!("{}_model", self.prefix)
    }
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct SettingsPageOutput {
    pub open_style: bool,
    pub theme: Option<ThemeMode>,
}

#[allow(dead_code)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Pending {
    Saving,
    PickingWorkDir,
    PickingOutputDir,
    TestingLlm,
    TestingWhisper,
    OpeningLanguage,
    OpeningPrompt,
    OpeningSubtitleSettings,
    OpeningTranscriptionSettings,
    OpeningModelManager,
}

impl Pending {
    fn is_dialog(self) -> bool {
        matches!(
            self,
            Self::OpeningLanguage
                | Self::OpeningPrompt
                | Self::OpeningSubtitleSettings
                | Self::OpeningTranscriptionSettings
                | Self::OpeningModelManager
        )
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct TestResult {
    target: &'static str,
    ok: bool,
    message: String,
}

pub struct SettingsPage {
    section: usize,
    pending: Option<Pending>,
    error: Option<String>,
    notice: Option<String>,
    test_result: Option<TestResult>,
    drafts: BTreeMap<String, String>,
    dirty: BTreeSet<String>,
    saving_keys: BTreeSet<String>,
    initial_config_requested: bool,
    theme_mode: ThemeMode,
}

impl Default for SettingsPage {
    fn default() -> Self {
        Self {
            section: 0,
            pending: None,
            error: None,
            notice: None,
            test_result: None,
            drafts: BTreeMap::new(),
            dirty: BTreeSet::new(),
            saving_keys: BTreeSet::new(),
            initial_config_requested: false,
            theme_mode: ThemeMode::default(),
        }
    }
}

impl SettingsPage {
    pub fn with_theme(theme_mode: ThemeMode) -> Self {
        Self {
            theme_mode,
            ..Self::default()
        }
    }

    pub fn observe_state(&mut self, _state: &State) {}

    pub fn scroll_id(&self) -> &'static str {
        match self.section {
            0 => "glass_page_settings_services",
            1 => "glass_page_settings_processing",
            _ => "glass_page_settings_application",
        }
    }

    pub fn mark_dispatch_failed(&mut self, message: impl Into<String>) {
        if self.pending.is_none() {
            return;
        }
        self.pending = None;
        self.saving_keys.clear();
        self.error = Some(message.into());
        self.notice = None;
    }

    pub fn handle_response(&mut self, method: &str, response: &Response) -> Option<Action> {
        match (method, self.pending) {
            (METHOD_CONFIG_SET, Some(Pending::Saving)) => {
                self.pending = None;
                if let Some(message) = response_error(response) {
                    self.error = Some(message);
                    self.notice = None;
                    self.saving_keys.clear();
                    return None;
                }
                for key in std::mem::take(&mut self.saving_keys) {
                    self.dirty.remove(&key);
                }
                self.error = None;
                self.notice = Some(if self.dirty.is_empty() {
                    "设置已保存".to_string()
                } else {
                    "已保存当前修改，仍有未保存的文本改动".to_string()
                });
                None
            }
            (METHOD_PICK_FOLDER, Some(Pending::PickingWorkDir | Pending::PickingOutputDir)) => {
                self.handle_folder_response(response)
            }
            (METHOD_TEST_CONNECTION, Some(Pending::TestingLlm | Pending::TestingWhisper)) => {
                self.handle_test_response(response);
                None
            }
            (
                METHOD_OPEN_LANGUAGE
                | METHOD_OPEN_PROMPT
                | METHOD_OPEN_SUBTITLE_SETTINGS
                | METHOD_OPEN_TRANSCRIPTION_SETTINGS
                | METHOD_OPEN_MODEL_MANAGER,
                Some(pending),
            ) if pending.is_dialog() => {
                self.handle_dialog_response(pending, response);
                None
            }
            _ => None,
        }
    }

    pub fn draw_tabs(&mut self, ui: &mut UiKit) {
        ui.horizontal_centered(|ui| {
            ui.add(
                Segmented::new(&mut self.section, SECTIONS)
                    .width(520.0)
                    .scale(1.18),
            );
        });
    }

    pub fn draw_body(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
    ) -> SettingsPageOutput {
        let mut output = SettingsPageOutput::default();
        let ready = app_state.is_some_and(AppState::is_ready);
        let config_ready = ready && app_state.is_some_and(|state| !state.config.is_empty());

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
        if let Some(result) = &self.test_result {
            ui.card(|ui| {
                ui.subheading(if result.ok {
                    "连接测试成功"
                } else {
                    "连接测试未通过"
                });
                ui.label(&format!("{}：{}", result.target, result.message));
            });
            ui.space(3.0);
        }

        if !ready {
            ui.card(|ui| {
                ui.subheading("正在连接后台服务");
                ui.secondary("服务就绪后会加载当前配置。");
            });
            return output;
        }
        if !config_ready {
            if !self.initial_config_requested {
                self.initial_config_requested = true;
                actions.push(Action::ConfigGet { keys: None });
            }
            ui.card(|ui| {
                ui.subheading("正在读取设置");
                ui.secondary("请稍候，正在从后台获取当前配置。");
            });
            return output;
        }

        let mut drafts = self.drafts.clone();
        let mut dirty = self.dirty.clone();
        match self.section {
            0 => self.draw_services(ui, app_state, actions, &mut drafts, &mut dirty),
            1 => self.draw_processing(ui, app_state, actions, &mut drafts, &mut dirty, &mut output),
            _ => {
                self.draw_application(ui, app_state, actions, &mut drafts, &mut dirty, &mut output)
            }
        }
        self.drafts = drafts;
        self.dirty = dirty;

        if !self.dirty.is_empty() || self.pending == Some(Pending::Saving) {
            ui.space(3.0);
            self.draw_save_bar(ui, app_state, actions);
        }
        output
    }

    fn draw_services(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
        drafts: &mut BTreeMap<String, String>,
        dirty: &mut BTreeSet<String>,
    ) {
        let config = app_state.map(|state| &state.config);
        let transcribe_model = cfg_str(config, "transcribe_model", "B 接口");
        let llm_service = cfg_str(config, "llm_service", "OpenAI 兼容");
        let translator = cfg_str(config, "translator_service", "谷歌翻译");

        setting_group(ui, "转录配置");
        draw_config_combo(
            ui,
            "转录模型",
            "语音转换文字要使用的语音识别服务",
            "transcribe_model",
            &transcribe_model,
            "B 接口",
            TRANSCRIBE_MODELS,
            actions,
        );
        if transcribe_model == "Whisper [API] ✨" {
            draw_draft_text(
                ui,
                "Whisper API Base URL",
                "输入 Whisper API Base URL",
                "whisper_api_base",
                "https://api.openai.com/v1",
                &cfg_str(config, "whisper_api_base", ""),
                false,
                drafts,
                dirty,
            );
            draw_draft_text(
                ui,
                "Whisper API Key",
                "输入 Whisper API Key",
                "whisper_api_key",
                "sk-",
                &cfg_str(config, "whisper_api_key", ""),
                true,
                drafts,
                dirty,
            );
            draw_draft_text(
                ui,
                "Whisper 模型",
                "选择或输入 Whisper 模型",
                "whisper_api_model",
                "例如 whisper-1",
                &cfg_str(config, "whisper_api_model", ""),
                false,
                drafts,
                dirty,
            );
            if draw_setting_button(
                ui,
                "测试 Whisper API 连接",
                "点击测试 API 连接是否正常",
                Button::new("测试 Whisper 连接").icon(Icon::Check),
            ) {
                self.begin_connection_test(Pending::TestingWhisper, "whisper", dirty, actions);
            }
        }

        ui.space(10.0);
        setting_group(ui, "LLM配置");
        let provider = provider_spec(&llm_service).unwrap_or(LLM_PROVIDERS[0]);
        let base_key = provider.api_base_key();
        let key_key = provider.api_key_key();
        let model_key = provider.model_key();
        draw_config_combo(
            ui,
            "LLM 提供商",
            "选择大模型提供商，用于字幕断句、优化、翻译",
            "llm_service",
            &llm_service,
            "OpenAI 兼容",
            LLM_SERVICES,
            actions,
        );
        draw_draft_text(
            ui,
            "API Key",
            &format!("输入您的 {llm_service} API Key"),
            &key_key,
            "sk-",
            &cfg_str(config, &key_key, ""),
            true,
            drafts,
            dirty,
        );
        draw_draft_text(
            ui,
            "Base URL",
            &format!("输入 {llm_service} Base URL"),
            &base_key,
            "https://api.openai.com/v1",
            &cfg_str(config, &base_key, ""),
            false,
            drafts,
            dirty,
        );
        draw_draft_text(
            ui,
            "模型",
            &format!("选择或输入 {llm_service} 模型"),
            &model_key,
            "输入模型名称",
            &cfg_str(config, &model_key, ""),
            false,
            drafts,
            dirty,
        );
        if draw_setting_button(
            ui,
            "检查 LLM 连接",
            "点击检查 API 连接是否正常，并获取模型列表",
            Button::new("检查连接").icon(Icon::Check),
        ) {
            self.begin_connection_test(Pending::TestingLlm, "llm", dirty, actions);
        }

        ui.space(10.0);
        setting_group(ui, "翻译服务");
        draw_config_segmented_weighted(
            ui,
            "翻译服务",
            "选择字幕翻译使用的服务",
            "translator_service",
            &translator,
            "谷歌翻译",
            TRANSLATORS,
            1.05,
            1.55,
            actions,
        );
        if translator == "LLM 大模型翻译" {
            draw_config_toggle(
                ui,
                "need_reflect_translate",
                "需要反思翻译",
                "启用反思翻译可以提高翻译质量，但耗费更多时间和 token",
                cfg_bool(config, "need_reflect_translate", false),
                actions,
            );
            draw_config_slider(
                ui,
                "batch_size",
                "批处理大小",
                "每批处理字幕的数量，建议为 10 的倍数",
                cfg_i32(config, "batch_size", 10),
                5,
                50,
                actions,
            );
        } else if translator == "DeepLx 翻译" {
            draw_draft_text(
                ui,
                "DeepLx 后端",
                "输入 DeepLx 的后端地址（开启 DeepLx 翻译时必填）",
                "deeplx_endpoint",
                "https://api.deeplx.org/translate",
                &cfg_str(config, "deeplx_endpoint", ""),
                false,
                drafts,
                dirty,
            );
        }
        draw_config_slider(
            ui,
            "thread_num",
            "线程数",
            "请求并行处理的数量，服务商允许时可适当增大",
            cfg_i32(config, "thread_num", 10),
            1,
            50,
            actions,
        );
    }

    fn draw_processing(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
        _drafts: &mut BTreeMap<String, String>,
        _dirty: &mut BTreeSet<String>,
        output: &mut SettingsPageOutput,
    ) {
        let config = app_state.map(|state| &state.config);

        setting_group(ui, "翻译与优化");
        draw_config_toggle(
            ui,
            "need_optimize",
            "字幕校正",
            "对生成字幕中的错别字、专有名词等进行校正",
            cfg_bool(config, "need_optimize", false),
            actions,
        );
        draw_config_toggle(
            ui,
            "need_translate",
            "字幕翻译",
            "对生成的字幕进行翻译",
            cfg_bool(config, "need_translate", false),
            actions,
        );
        draw_config_combo(
            ui,
            "目标语言",
            "选择翻译字幕的目标语言",
            "target_language",
            &cfg_str(config, "target_language", "简体中文"),
            "简体中文",
            TARGET_LANGUAGE_SPEC,
            actions,
        );

        ui.space(10.0);
        setting_group(ui, "字幕合成配置");
        if draw_setting_button(
            ui,
            "字幕样式",
            "选择字幕的样式（颜色、大小、字体等）",
            Button::new("修改").icon(Icon::Palette),
        ) {
            output.open_style = true;
        }
        draw_config_combo(
            ui,
            "字幕排布",
            "选择原文与译文的字幕排列方式",
            "subtitle_layout",
            &cfg_str(config, "subtitle_layout", "译文在上"),
            "译文在上",
            SUBTITLE_LAYOUTS,
            actions,
        );
        draw_config_toggle(
            ui,
            "need_video",
            "导出视频",
            "开启时触发合成视频，关闭时跳过",
            cfg_bool(config, "need_video", true),
            actions,
        );
        draw_config_toggle(
            ui,
            "soft_subtitle",
            "可关闭字幕",
            "开启时字幕可在播放器中关闭或调整，关闭时字幕烧录到视频画面上",
            cfg_bool(config, "soft_subtitle", false),
            actions,
        );
        draw_config_segmented(
            ui,
            "视频质量",
            "硬字幕视频合成时的质量等级（质量越高文件越大，编码时间越长）",
            "video_quality",
            &cfg_str(config, "video_quality", "中等质量"),
            "中等质量",
            VIDEO_QUALITIES,
            actions,
        );
    }

    fn draw_application(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
        _drafts: &mut BTreeMap<String, String>,
        _dirty: &mut BTreeSet<String>,
        output: &mut SettingsPageOutput,
    ) {
        let config = app_state.map(|state| &state.config);
        let work_dir = cfg_str(config, "work_dir", "");
        let output_dir = cfg_str(config, "output_dir", "");
        let output_desc = if output_dir.is_empty() {
            "选择生成结果保存目录"
        } else {
            &output_dir
        };
        let work_desc = if work_dir.is_empty() {
            "选择下载与缓存文件保存目录"
        } else {
            &work_dir
        };

        setting_group(ui, "保存配置");
        if draw_setting_button(
            ui,
            "结果目录",
            output_desc,
            Button::new("更改目录").icon(Icon::Folder),
        ) {
            self.begin_pick_folder(
                Pending::PickingOutputDir,
                "选择结果保存目录",
                output_dir.clone(),
                actions,
            );
        }
        if draw_setting_button(
            ui,
            "下载目录",
            work_desc,
            Button::new("更改目录").icon(Icon::Folder),
        ) {
            self.begin_pick_folder(
                Pending::PickingWorkDir,
                "选择文件夹",
                work_dir.clone(),
                actions,
            );
        }
        draw_config_toggle(
            ui,
            "cache_enabled",
            "启用缓存",
            "相同配置下会复用之前的 ASR 和 LLM 结果；关闭后每次重新生成",
            cfg_bool(config, "cache_enabled", true),
            actions,
        );

        ui.space(10.0);
        setting_group(ui, "个性化");
        if let Some(mode) = draw_theme_segmented(ui, self.theme_mode) {
            self.theme_mode = mode;
            output.theme = Some(mode);
        }
        draw_config_combo(
            ui,
            "界面缩放",
            "更改小部件和字体的大小",
            "dpiScale",
            &cfg_value_string(config, "dpiScale", "Auto"),
            "Auto",
            DPI_SCALES,
            actions,
        );
        draw_config_combo(
            ui,
            "语言",
            "设置您偏好的界面语言",
            "language",
            &cfg_value_string(config, "language", "Auto"),
            "Auto",
            APP_LANGUAGES,
            actions,
        );

        ui.space(10.0);
        setting_group(ui, "关于");
        ui.card(|ui| {
            ui.strong("VideoCaptioner");
            let version = app_state
                .and_then(|state| state.hello_result.as_ref())
                .and_then(|hello| hello.get("app_version"))
                .and_then(Value::as_str)
                .unwrap_or("—");
            ui.secondary(&format!("版本 {version} · HarmonyOS Sans Fonts"));
        });
        ui.space(2.0);
    }

    fn draw_save_bar(
        &mut self,
        ui: &mut UiKit,
        app_state: Option<&AppState>,
        actions: &mut Vec<Action>,
    ) {
        let saving = self.pending == Some(Pending::Saving);
        let dirty_count = self.dirty.len();
        let (save_clicked, discard_clicked) = ui.card(|ui| {
            let clicks = ui.horizontal(|ui| {
                ui.label(&format!("{dirty_count} 项文本修改尚未保存"));
                let save = ui.prominent_button(if saving {
                    "正在保存..."
                } else {
                    "保存修改"
                });
                let discard = ui.button("放弃修改");
                (save.clicked(), discard.clicked())
            });
            ui.caption("快捷键下拉框、开关和数值会立即写入；文本输入需点击此处保存。");
            clicks
        });
        if discard_clicked && !saving {
            self.dirty.clear();
            self.drafts.clear();
            self.pending = None;
            self.error = None;
            self.notice = Some("已放弃未保存修改".to_string());
        } else if save_clicked && !saving {
            self.begin_save(app_state, actions);
        }
    }

    fn begin_save(&mut self, app_state: Option<&AppState>, actions: &mut Vec<Action>) {
        let mut values = Map::new();
        for key in &self.dirty {
            let value = self
                .drafts
                .get(key)
                .cloned()
                .or_else(|| config_string(app_state, key))
                .unwrap_or_default();
            values.insert(key.clone(), Value::String(value));
        }
        if values.is_empty() {
            return;
        }
        self.saving_keys = self.dirty.clone();
        self.pending = Some(Pending::Saving);
        self.error = None;
        self.notice = Some("正在保存设置...".to_string());
        actions.push(Action::ConfigSet { values });
    }

    fn begin_pick_folder(
        &mut self,
        pending: Pending,
        title: &'static str,
        initial_dir: String,
        actions: &mut Vec<Action>,
    ) {
        if self.pending.is_some() {
            return;
        }
        self.pending = Some(pending);
        self.error = None;
        self.notice = None;
        actions.push(raw_request(
            METHOD_PICK_FOLDER,
            json!({ "title": title, "initial_dir": initial_dir }),
        ));
    }

    fn begin_connection_test(
        &mut self,
        pending: Pending,
        target: &'static str,
        dirty: &BTreeSet<String>,
        actions: &mut Vec<Action>,
    ) {
        if self.pending.is_some() {
            return;
        }
        if !dirty.is_empty() {
            self.error = Some("请先保存未提交的文本修改，再测试连接。".to_string());
            self.notice = None;
            return;
        }
        self.pending = Some(pending);
        self.error = None;
        self.notice = Some(format!("正在测试 {target} 连接..."));
        self.test_result = None;
        actions.push(raw_request(
            METHOD_TEST_CONNECTION,
            json!({ "target": target }),
        ));
    }

    #[allow(dead_code)]
    fn open_dialog(
        &mut self,
        _ui: &mut UiKit,
        method: &'static str,
        pending: Pending,
        params: Value,
        actions: &mut Vec<Action>,
    ) {
        if self.pending.is_some() {
            return;
        }
        self.pending = Some(pending);
        self.error = None;
        self.notice = None;
        actions.push(raw_request(method, params));
    }

    fn handle_folder_response(&mut self, response: &Response) -> Option<Action> {
        let pending = self.pending.take()?;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return None;
        }
        let Some(result) = response.result.as_ref().and_then(Value::as_object) else {
            self.error = Some("文件夹选择成功，但后台没有返回结果".to_string());
            self.notice = None;
            return None;
        };
        if result
            .get("cancelled")
            .and_then(Value::as_bool)
            .unwrap_or(false)
        {
            self.error = None;
            self.notice = Some("已取消选择文件夹".to_string());
            return None;
        }
        let Some(path) = result
            .get("path")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|path| !path.is_empty())
        else {
            self.error = Some("文件夹对话框没有返回可用路径".to_string());
            self.notice = None;
            return None;
        };
        let key = match pending {
            Pending::PickingWorkDir => "work_dir",
            Pending::PickingOutputDir => "output_dir",
            _ => return None,
        };
        self.drafts.insert(key.to_string(), path.to_string());
        self.dirty.insert(key.to_string());
        self.saving_keys.clear();
        self.saving_keys.insert(key.to_string());
        self.pending = Some(Pending::Saving);
        self.error = None;
        self.notice = Some("正在保存目录设置...".to_string());
        Some(config_action(key, Value::String(path.to_string())))
    }

    fn handle_test_response(&mut self, response: &Response) {
        let pending = self.pending.take();
        let target = if pending == Some(Pending::TestingWhisper) {
            "Whisper"
        } else {
            "LLM"
        };
        if let Some(message) = response_error(response) {
            self.error = Some(message.clone());
            self.notice = None;
            self.test_result = Some(TestResult {
                target,
                ok: false,
                message,
            });
            return;
        }
        let result = response.result.as_ref();
        let ok = result
            .and_then(|value| value.get("ok"))
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let mut message = result
            .and_then(|value| value.get("message"))
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|value| !value.is_empty())
            .unwrap_or(if ok {
                "连接正常"
            } else {
                "后台未提供详细原因"
            })
            .to_string();
        if let Some(models) = result
            .and_then(|value| value.get("models"))
            .and_then(Value::as_array)
        {
            message.push_str(&format!("；发现 {} 个模型", models.len()));
        }
        self.test_result = Some(TestResult {
            target,
            ok,
            message: message.clone(),
        });
        if ok {
            self.error = None;
            self.notice = Some("连接测试成功".to_string());
        } else {
            self.error = Some(format!("{target} 连接测试失败：{message}"));
            self.notice = None;
        }
    }

    fn handle_dialog_response(&mut self, pending: Pending, response: &Response) {
        self.pending = None;
        if let Some(message) = response_error(response) {
            self.error = Some(message);
            self.notice = None;
            return;
        }
        self.error = None;
        if pending == Pending::OpeningLanguage
            && response
                .result
                .as_ref()
                .and_then(|result| result.get("confirmed"))
                .and_then(Value::as_bool)
                == Some(false)
        {
            self.notice = Some("已取消语言设置".to_string());
            return;
        }
        self.notice = Some(match pending {
            Pending::OpeningLanguage => "语言设置已更新".to_string(),
            Pending::OpeningPrompt => "已关闭翻译提示词窗口".to_string(),
            Pending::OpeningSubtitleSettings => "已关闭断句参数窗口".to_string(),
            Pending::OpeningTranscriptionSettings => "已关闭转写设置窗口".to_string(),
            Pending::OpeningModelManager => "已关闭模型管理窗口".to_string(),
            _ => "已关闭设置窗口".to_string(),
        });
    }
}

fn setting_group(ui: &mut UiKit, title: &str) {
    ui.subheading(title);
    ui.space(3.0);
}

/// Mirrors a Fluent `SettingCard`: title and description on the left, the
/// corresponding rust-glass control aligned to the right edge.
fn setting_row<R>(
    ui: &mut UiKit,
    title: &str,
    description: &str,
    control: impl FnOnce(&mut UiKit, f32) -> R,
) -> R {
    setting_row_weighted(ui, title, description, 1.62, 1.0, control)
}

fn setting_row_weighted<R>(
    ui: &mut UiKit,
    title: &str,
    description: &str,
    title_weight: f32,
    control_weight: f32,
    control: impl FnOnce(&mut UiKit, f32) -> R,
) -> R {
    setting_row_columns(
        ui,
        title,
        description,
        title_weight,
        control_weight,
        true,
        control,
    )
}

fn setting_row_columns<R>(
    ui: &mut UiKit,
    title: &str,
    description: &str,
    title_weight: f32,
    control_weight: f32,
    align_right: bool,
    control: impl FnOnce(&mut UiKit, f32) -> R,
) -> R {
    const COLUMN_GAP: f32 = 18.0;
    let inner_width = (ui.available_width() - 36.0).max(1.0);
    let usable_width = (inner_width - COLUMN_GAP).max(1.0);
    let weights = (title_weight + control_weight).max(1.0);
    let control_width = ((usable_width * control_weight / weights) - 2.0).clamp(170.0, 540.0);
    let mut result = None;
    let mut control = Some(control);
    ui.card(|ui| {
        ui.weighted_row(&[title_weight, control_weight], COLUMN_GAP, |ui, column| {
            if column == 0 {
                ui.strong(title);
                ui.secondary(description);
            } else if let Some(control) = control.take() {
                result = Some(if align_right {
                    ui.horizontal_right(|ui| control(ui, control_width))
                } else {
                    control(ui, control_width)
                });
            }
        });
    });
    ui.space(2.0);
    result.expect("setting row always renders its control column")
}

fn draw_setting_button(ui: &mut UiKit, title: &str, description: &str, button: Button<'_>) -> bool {
    setting_row(ui, title, description, |ui, _width| {
        ui.add(button).clicked()
    })
}

fn draw_config_combo(
    ui: &mut UiKit,
    title: &str,
    description: &str,
    key: &str,
    current: &str,
    default: &str,
    spec: ChoiceSpec,
    actions: &mut Vec<Action>,
) {
    let (labels, values, mut selected) = build_choices(Some(current), default, spec);
    let refs = labels.iter().map(String::as_str).collect::<Vec<_>>();
    let changed = setting_row(ui, title, description, |ui, width| {
        ui.combo(&mut selected, &refs, width)
    });
    if changed && values.get(selected).is_some_and(|value| value != current) {
        if let Some(value) = values.get(selected) {
            actions.push(config_action(key, Value::String(value.clone())));
        }
    }
}

fn draw_theme_segmented(ui: &mut UiKit, current: ThemeMode) -> Option<ThemeMode> {
    let mut selected = current.index();
    let changed = setting_row_columns(
        ui,
        "应用主题",
        "更改客户端的浅色或深色外观",
        1.62,
        1.0,
        false,
        |ui, width| {
            ui.add(Segmented::new(&mut selected, &ThemeMode::LABELS).width(width))
                .changed
        },
    );
    changed.then(|| ThemeMode::ALL[selected.min(ThemeMode::ALL.len() - 1)])
}

fn draw_config_segmented(
    ui: &mut UiKit,
    title: &str,
    description: &str,
    key: &str,
    current: &str,
    default: &str,
    spec: ChoiceSpec,
    actions: &mut Vec<Action>,
) {
    draw_config_segmented_weighted(
        ui,
        title,
        description,
        key,
        current,
        default,
        spec,
        1.62,
        1.0,
        actions,
    );
}

#[allow(clippy::too_many_arguments)]
fn draw_config_segmented_weighted(
    ui: &mut UiKit,
    title: &str,
    description: &str,
    key: &str,
    current: &str,
    default: &str,
    spec: ChoiceSpec,
    title_weight: f32,
    control_weight: f32,
    actions: &mut Vec<Action>,
) {
    let (labels, values, mut selected) = build_choices(Some(current), default, spec);
    let refs = labels.iter().map(String::as_str).collect::<Vec<_>>();
    let changed = setting_row_columns(
        ui,
        title,
        description,
        title_weight,
        control_weight,
        false,
        |ui, width| {
            ui.add(Segmented::new(&mut selected, &refs).width(width))
                .changed
        },
    );
    if changed && values.get(selected).is_some_and(|value| value != current) {
        if let Some(value) = values.get(selected) {
            actions.push(config_action(key, Value::String(value.clone())));
        }
    }
}

fn draw_config_toggle(
    ui: &mut UiKit,
    key: &str,
    title: &str,
    description: &str,
    current: bool,
    actions: &mut Vec<Action>,
) {
    let mut value = current;
    let changed = setting_row(ui, title, description, |ui, _width| {
        ui.toggle(&mut value, "").changed
    });
    if changed && value != current {
        actions.push(config_action(key, Value::Bool(value)));
    }
}

fn draw_config_slider(
    ui: &mut UiKit,
    key: &str,
    title: &str,
    description: &str,
    current: i32,
    min: i32,
    max: i32,
    actions: &mut Vec<Action>,
) {
    let current = current.clamp(min, max);
    let mut value = current as f32;
    let changed = setting_row(ui, title, description, |ui, width| {
        draw_slider_control(ui, &mut value, min as f32, max as f32, width).changed
    });
    let value = value.round() as i32;
    if changed && value != current {
        actions.push(config_action(key, Value::from(value)));
    }
}

fn draw_slider_control(
    ui: &mut UiKit,
    value: &mut f32,
    min: f32,
    max: f32,
    width: f32,
) -> rust_glass::Response {
    const VALUE_WIDTH: f32 = 34.0;
    const ROW_GAP: f32 = 10.0;
    ui.horizontal(|ui| {
        let response = ui.add(
            rust_glass::prelude::Slider::new(value, min..=max)
                .step(1.0)
                .width((width - VALUE_WIDTH - ROW_GAP).max(120.0)),
        );
        ui.fixed_label(&format!("{}", value.round() as i32), VALUE_WIDTH);
        response
    })
}

fn draw_draft_text(
    ui: &mut UiKit,
    title: &str,
    description: &str,
    key: &str,
    hint: &str,
    server_value: &str,
    password: bool,
    drafts: &mut BTreeMap<String, String>,
    dirty: &mut BTreeSet<String>,
) {
    if !dirty.contains(key) {
        drafts.insert(key.to_string(), server_value.to_string());
    }
    let value = drafts.entry(key.to_string()).or_default();
    let response = setting_row(ui, title, description, |ui, width| {
        let edit = TextEdit::new(value).hint(hint).width(width);
        if password {
            ui.add(edit.password())
        } else {
            ui.add(edit)
        }
    });
    if response.changed {
        dirty.insert(key.to_string());
    }
}

#[allow(dead_code)]
fn model_manager_target(model: &str) -> Option<&'static str> {
    match model {
        "WhisperCpp" => Some("whisper_cpp"),
        "FasterWhisper ✨" => Some("faster_whisper"),
        _ => None,
    }
}

fn provider_spec(service: &str) -> Option<ProviderSpec> {
    LLM_PROVIDERS
        .iter()
        .copied()
        .find(|spec| spec.value == service)
}

fn build_choices(
    current: Option<&str>,
    default: &str,
    spec: ChoiceSpec,
) -> (Vec<String>, Vec<String>, usize) {
    let current = current
        .map(str::trim)
        .filter(|value| !value.is_empty())
        .unwrap_or(default);
    let mut values = spec
        .values
        .iter()
        .map(|value| (*value).to_string())
        .collect::<Vec<_>>();
    let mut labels = spec
        .labels
        .iter()
        .map(|label| (*label).to_string())
        .collect::<Vec<_>>();
    if let Some(index) = values.iter().position(|value| value == current) {
        return (labels, values, index);
    }
    values.push(current.to_string());
    labels.push(format!("{current}（当前设置）"));
    let index = values.len() - 1;
    (labels, values, index)
}

fn config_action(key: &str, value: Value) -> Action {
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

fn cfg_str(config: Option<&Map<String, Value>>, key: &str, default: &str) -> String {
    config
        .and_then(|values| values.get(key))
        .and_then(Value::as_str)
        .filter(|value| !value.trim().is_empty())
        .unwrap_or(default)
        .to_string()
}

fn cfg_value_string(config: Option<&Map<String, Value>>, key: &str, default: &str) -> String {
    match config.and_then(|values| values.get(key)) {
        Some(Value::String(value)) if !value.trim().is_empty() => value.clone(),
        Some(Value::Number(value)) => value.to_string(),
        Some(Value::Bool(value)) => value.to_string(),
        _ => default.to_string(),
    }
}

fn cfg_bool(config: Option<&Map<String, Value>>, key: &str, default: bool) -> bool {
    config
        .and_then(|values| values.get(key))
        .and_then(Value::as_bool)
        .unwrap_or(default)
}

fn cfg_i32(config: Option<&Map<String, Value>>, key: &str, default: i32) -> i32 {
    config
        .and_then(|values| values.get(key))
        .and_then(Value::as_i64)
        .and_then(|value| i32::try_from(value).ok())
        .unwrap_or(default)
}

fn config_string(app_state: Option<&AppState>, key: &str) -> Option<String> {
    app_state
        .and_then(|state| state.config.get(key))
        .and_then(Value::as_str)
        .map(str::to_string)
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
    use crate::bridge::{BridgeError, RequestId};
    use rust_glass::prelude::{rect, Context, Id, Order, Rect, Ui, Vec2};

    fn success(result: Value) -> Response {
        Response::success(RequestId::new("test"), result)
    }

    fn failure(code: &str, message: &str) -> Response {
        Response::failure(
            Some(RequestId::new("test")),
            BridgeError::new(code, message),
        )
    }

    #[test]
    fn config_readers_are_safe_for_missing_and_wrong_types() {
        let mut config = Map::new();
        config.insert("need_translate".into(), Value::Bool(true));
        config.insert("batch_size".into(), Value::from(18));
        config.insert("work_dir".into(), Value::String("D:/work".into()));
        assert!(cfg_bool(Some(&config), "need_translate", false));
        assert!(!cfg_bool(Some(&config), "need_optimize", false));
        assert_eq!(cfg_i32(Some(&config), "batch_size", 10), 18);
        assert_eq!(cfg_i32(Some(&config), "thread_num", 10), 10);
        assert_eq!(cfg_str(Some(&config), "work_dir", ""), "D:/work");
        assert_eq!(cfg_str(Some(&config), "output_dir", "fallback"), "fallback");
    }

    #[test]
    fn choices_match_enum_values_and_preserve_unknown_current_values() {
        let (labels, values, selected) =
            build_choices(Some("FasterWhisper ✨"), "B 接口", TRANSCRIBE_MODELS);
        assert_eq!(values[selected], "FasterWhisper ✨");
        assert_eq!(labels[selected], "FasterWhisper ✨");

        let (labels, values, selected) = build_choices(Some("旧模型"), "OpenAI 兼容", LLM_SERVICES);
        assert_eq!(values[selected], "旧模型");
        assert!(labels[selected].contains("当前设置"));
    }

    #[test]
    fn provider_specs_map_to_real_config_keys() {
        let deepseek = provider_spec("DeepSeek").unwrap();
        assert_eq!(deepseek.api_base_key(), "deepseek_api_base");
        assert_eq!(deepseek.api_key_key(), "deepseek_api_key");
        assert_eq!(deepseek.model_key(), "deepseek_model");
        assert!(provider_spec("未知服务").is_none());
    }

    #[test]
    fn model_manager_target_only_for_local_models() {
        assert_eq!(model_manager_target("WhisperCpp"), Some("whisper_cpp"));
        assert_eq!(
            model_manager_target("FasterWhisper ✨"),
            Some("faster_whisper")
        );
        assert_eq!(model_manager_target("Whisper [API] ✨"), None);
    }

    #[test]
    fn saving_only_sends_dirty_text_fields_and_clears_them_on_success() {
        let mut page = SettingsPage::default();
        page.drafts
            .insert("openai_api_key".into(), "secret-value".into());
        page.drafts.insert("output_dir".into(), "D:/outputs".into());
        page.dirty.insert("openai_api_key".into());
        page.dirty.insert("output_dir".into());
        let mut actions = Vec::new();
        page.begin_save(None, &mut actions);
        assert_eq!(page.pending, Some(Pending::Saving));
        let action = &actions[0];
        assert_eq!(action.method(), METHOD_CONFIG_SET);
        assert_eq!(action.params()["values"]["openai_api_key"], "secret-value");
        assert_eq!(action.params()["values"]["output_dir"], "D:/outputs");
        assert!(!action.params()["values"].get("need_translate").is_some());

        page.handle_response(
            METHOD_CONFIG_SET,
            &success(json!({"values": {}, "changed": [], "revision": 1})),
        );
        assert_eq!(page.pending, None);
        assert!(page.dirty.is_empty());
        assert_eq!(page.notice.as_deref(), Some("设置已保存"));
        assert!(!page.notice.as_deref().unwrap().contains("secret-value"));
    }

    #[test]
    fn saving_error_keeps_drafts_and_does_not_expose_secret() {
        let mut page = SettingsPage::default();
        page.drafts
            .insert("deepseek_api_key".into(), "very-secret".into());
        page.dirty.insert("deepseek_api_key".into());
        page.saving_keys.insert("deepseek_api_key".into());
        page.pending = Some(Pending::Saving);
        page.handle_response(
            METHOD_CONFIG_SET,
            &failure("INVALID_PARAMS", "密钥格式不正确"),
        );
        assert_eq!(page.pending, None);
        assert!(page.dirty.contains("deepseek_api_key"));
        assert!(page.error.as_deref().unwrap().contains("密钥格式不正确"));
        assert!(!page.error.as_deref().unwrap().contains("very-secret"));
    }

    #[test]
    fn folder_picker_returns_follow_up_config_set_and_saves_selection() {
        let mut page = SettingsPage::default();
        let mut actions = Vec::new();
        page.begin_pick_folder(
            Pending::PickingWorkDir,
            "选择工作目录",
            "C:/old".into(),
            &mut actions,
        );
        assert_eq!(actions[0].method(), METHOD_PICK_FOLDER);
        let follow_up = page
            .handle_response(
                METHOD_PICK_FOLDER,
                &success(json!({"path": "D:/work", "cancelled": false})),
            )
            .unwrap();
        assert_eq!(follow_up.method(), METHOD_CONFIG_SET);
        assert_eq!(follow_up.params()["values"]["work_dir"], "D:/work");
        assert_eq!(page.pending, Some(Pending::Saving));
        assert!(page.dirty.contains("work_dir"));
        assert_eq!(page.drafts["work_dir"], "D:/work");
    }

    #[test]
    fn folder_picker_cancel_leaves_page_idle() {
        let mut page = SettingsPage::default();
        page.pending = Some(Pending::PickingOutputDir);
        assert!(page
            .handle_response(
                METHOD_PICK_FOLDER,
                &success(json!({"path": null, "cancelled": true})),
            )
            .is_none());
        assert_eq!(page.pending, None);
        assert!(page.notice.as_deref().unwrap().contains("取消"));
    }

    #[test]
    fn connection_test_result_reports_success_and_model_count() {
        let mut page = SettingsPage::default();
        page.pending = Some(Pending::TestingLlm);
        page.handle_response(
            METHOD_TEST_CONNECTION,
            &success(json!({"ok": true, "message": "OK", "models": ["a", "b"]})),
        );
        assert_eq!(page.pending, None);
        let result = page.test_result.unwrap();
        assert!(result.ok);
        assert_eq!(result.target, "LLM");
        assert!(result.message.contains("2 个模型"));
    }

    #[test]
    fn connection_test_failure_is_visible() {
        let mut page = SettingsPage::default();
        page.pending = Some(Pending::TestingWhisper);
        page.handle_response(
            METHOD_TEST_CONNECTION,
            &success(json!({"ok": false, "message": "认证失败"})),
        );
        assert!(page.error.as_deref().unwrap().contains("认证失败"));
        assert!(!page.test_result.unwrap().ok);
    }

    #[test]
    fn connection_test_requires_text_changes_to_be_saved_first() {
        let mut page = SettingsPage::default();
        let mut dirty = BTreeSet::new();
        dirty.insert("openai_api_key".into());
        let mut actions = Vec::new();
        page.begin_connection_test(Pending::TestingLlm, "llm", &dirty, &mut actions);
        assert!(actions.is_empty());
        assert!(page.pending.is_none());
        assert!(page.error.as_deref().unwrap().contains("先保存"));
    }

    #[test]
    fn dialog_responses_clear_pending_and_surface_backend_error() {
        let mut page = SettingsPage::default();
        page.pending = Some(Pending::OpeningPrompt);
        page.handle_response(
            METHOD_OPEN_PROMPT,
            &success(json!({"confirmed": true, "prompt": "保留术语"})),
        );
        assert_eq!(page.pending, None);
        assert!(page.notice.as_deref().unwrap().contains("翻译提示词"));

        page.pending = Some(Pending::OpeningLanguage);
        page.handle_response(METHOD_OPEN_LANGUAGE, &success(json!({"confirmed": false})));
        assert!(page.notice.as_deref().unwrap().contains("取消"));

        page.pending = Some(Pending::OpeningModelManager);
        page.handle_response(METHOD_OPEN_MODEL_MANAGER, &failure("INTERNAL", "打不开"));
        assert!(page.error.as_deref().unwrap().contains("打不开"));
        assert_eq!(page.pending, None);
    }

    #[test]
    fn dispatch_failure_clears_pending_and_reports_error() {
        let mut page = SettingsPage::default();
        page.pending = Some(Pending::OpeningPrompt);
        page.mark_dispatch_failed("后台连接已断开");
        assert_eq!(page.pending, None);
        assert!(page.error.as_deref().unwrap().contains("断开"));
    }

    fn slider_rect_for_value(value: f32) -> Rect {
        let mut ctx = Context::new();
        let mut track = None;
        for frame in 0..2 {
            ctx.begin_frame(Vec2::splat(500.0), 1.0, frame as f64 * 0.016, &[]);
            let layer = ctx.layer(Id::new("layer"), Order::Content);
            let mut ui = Ui::new(
                &mut ctx,
                layer,
                Id::new("settings"),
                rect(20.0, 20.0, 350.0, 80.0),
            );
            let mut kit = UiKit::new(&mut ui);
            let mut value = value;
            let response =
                kit.horizontal_right(|ui| draw_slider_control(ui, &mut value, 1.0, 50.0, 350.0));
            track = Some(response.rect);
            drop(kit);
            ui.ctx.end_frame();
        }
        track.expect("slider renders")
    }

    #[test]
    fn slider_track_stays_fixed_across_the_one_to_two_digit_boundary() {
        let nine = slider_rect_for_value(9.0);
        let ten = slider_rect_for_value(10.0);
        assert_eq!(nine, ten);
        assert_eq!(nine.width(), 306.0);
    }
}

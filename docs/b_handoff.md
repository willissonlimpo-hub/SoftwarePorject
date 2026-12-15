# B 阶段交接摘要（B1 完成；B2 原版外壳与导入页完成）

> 用途：交给负责后续 `rust-glass` 迁移的新 agent / compact 后的会话。先读本文件，再按需读具体源码，不必回看之前的调试过程。

## Objective

- 个人 Windows-only vibe coding demo：最终主窗口用 Rust + `rust-glass`，原 Qt + Python 业务逻辑保留，以隐藏 `MainWindow` + 本地 JSON Lines 服务运行。
- A0-A4 已完成；A5 已通过部分回归（正常，不阻塞）。B1 与 B2 的“准备素材”已完成；现已改成原 Qt 风格的五主导航和工作台四阶段，导入页完成，下一步实现转录阶段与任务启动。
- 当前用户态度：希望尽早看到可见效果再做范围决定；允许子代理协作，但控制 token/代码量，按 vibecoding demo 标准验收，不追求商业软件级完备。

## Important Details

### 架构与硬边界

- Rust 是唯一可见主窗口。Qt 隐藏 `MainWindow` 只做业务后台和独立弹窗。
- 继续由 Qt 负责：
  - 视频播放窗口 `MyVideoWidget`（`video.*`）
  - 日志窗口 `log.open_window`
  - 覆盖确认 `OverwriteConfirmDialog`
  - 文件/文件夹/另存为对话框 `dialog.pick_file/pick_folder`
  - 模型管理、语言、提示词、字幕/转录设置等已有 Qt 弹窗
- 通信：`docs/bridge_protocol.md` 协议 v1，JSON Lines，Rust 子进程 stdin/stdout，Qt 主线程串行执行。
- B 阶段只改 `rust-client/**`。不要改 `videocaptioner/**`、`docs/bridge_protocol.md`、`src/bridge/**`、`src/app/**`、`src/ui_temp/**`（保持 `temp_gui` 可编译）。如必须改核心，保持 GUI-free 且原测试通过，并在报告中列出。
- `rust-client/src/bridge/` 和 `src/app/` 必须继续零 egui/rust-glass 依赖。
- 不 git commit（除非用户明确要求）。禁止 UI 自动化模拟点击。
- 不做通用跨 GUI 抽象/大框架；优先简单直接、可运行、可读。中文文案可硬编码，不迁移 Qt `.qm`。
- 开发烈度：速度 > 完美；控制 token 和代码量；任务合理拆给子代理，主线只做验收/整合。

### 环境和命令

工作区根目录：

```text
C:\Users\st107\Desktop\agent\SoftwarePorject
```

rust-glass 本地源码：`C:\Users\st107\Desktop\agent\rust-glass`，crate 在 `crates/rust-glass`，版本 v0.4.0，Rust 1.90+，edition 2024。指南：
`C:\Users\st107\Desktop\agent\rust-glass\crates\rust-glass\GUIDE.md`

PowerShell 构建环境：

```powershell
cd C:\Users\st107\Desktop\agent\SoftwarePorject\rust-client
$env:CARGO_HOME="C:\Users\st107\Desktop\agent\.tools\cargo"
$env:RUSTUP_HOME="C:\Users\st107\Desktop\agent\.tools\rustup"
$env:Path="C:\Users\st107\Desktop\agent\.tools\cargo\bin;$env:Path"
```

常用命令：

```powershell
cargo fmt -- --check
cargo check --all-targets
cargo test
cargo run --bin glass_gui -- --bridge-smoke
cargo build --release --bin glass_gui
cargo run --bin temp_gui -- --headless-smoke
```

已构建 demo：

```text
C:\Users\st107\Desktop\agent\SoftwarePorject\rust-client\target\release\glass_gui.exe
```

```powershell
cd C:\Users\st107\Desktop\agent\SoftwarePorject\rust-client
.\target\release\glass_gui.exe
```

Python 隐藏服务入口（B 不用改，只需启动）：

```powershell
.venv\Scripts\python.exe -m videocaptioner.ui.bridge
```

`ui_glass/store.rs` 里已有 `repo_root()` / `default_bridge_config()`：程序取 `env!("CARGO_MANIFEST_DIR")` 的父目录为仓库根，启动 `.venv\Scripts\python.exe -m videocaptioner.ui.bridge`，cwd=仓库根，设置 `PYTHONUTF8=1`。

### A 侧当前状态（供 B 参考，无需修改）

- A0 协议：`docs/bridge_protocol.md`。
- A1 Rust 核心：`src/bridge/{protocol,client}.rs`、`src/app/{state,actions,controller}.rs`。
- A2/A4 Qt bridge：`videocaptioner/ui/bridge/`；`app.hello` capabilities 已包含 10 个模块：`config/dialogs/shell/workflow/subtitle/style/batch/llm_logs/video/logs`。
- A4 Qt 集成冒烟曾通过 37 项；B1 期间未改 Qt。
- A5 最新通知：
  - `ruff check videocaptioner\ui\bridge videocaptioner\ui\thread\batch_process_thread.py` 通过。
  - JSONL 冒烟正常。
  - `temp_gui.exe --headless-smoke` PASS，退出码 0。
  - 配置恢复、stdout 无污染、无残留进程。
  - 已知限制：未跑真实 ASR/LLM/下载/合成/批量；原生对话框和 VLC 播放需人工抽查；当前环境缺 VLC 库；批量无停止接口任务属于尽力取消。
  - A5 发现：`rust-client/src/app/controller.rs` 暂未消费 `state.get` 返回状态；A5 未改 `rust-client`，留给 B1/后续处理（目前仍未处理，非阻塞）。
- 所有代码尚未 git commit，工作区已有大量 A 阶段文件和 B1 新文件。

### B1 已完成内容

新增/修改：

- `rust-client/Cargo.toml`
  - 新增 `rust-glass = { path = "../../rust-glass/crates/rust-glass" }`
  - 新增 `[profile.dev.package."*"] opt-level = 3`（加快字体/文本调试运行；release 也可用）
  - 保留 `eframe = 0.31` 供 `temp_gui` 使用
- `rust-client/src/lib.rs`
  - 新增 `pub mod ui_glass;`
- `rust-client/src/bin/glass_gui.rs`
  - rust-glass 入口；无参数启动窗口；`--bridge-smoke` 走无窗口真实 bridge 冒烟
- `rust-client/src/ui_glass/mod.rs`
  - 导出 `kit/shell/smoke/store`
- `rust-client/src/ui_glass/store.rs`（约 11KB）
  - 非 GUI 的 `GlassStore`，逻辑来源于 `ui_temp/state.rs` 的 `TempStore`
  - `GlassStore::spawn(notifier)` 启动 Controller 并发送 `Action::Hello { client: "glass-b1/0.1" }`
  - 方法/字段：`app_state()`, `pending_count()`, `pending_method()`, `is_closing()`, `is_shutdown_done()`, `dispatch(Action) -> Result<RequestId, String>`, `poll() -> Vec<BridgeEvent>`, `shutdown(Duration) -> Option<ExitInfo>`
  - 记录 `logs: Vec<LogEntry>`、`last_response`、`last_event`、`last_preview_path`、响应/事件 JSON、pending 方法映射
  - 有 `Drop` 兜底 shutdown
  - 工具：`repo_root()`, `default_bridge_config()`, `parse_json_object()`, `build_pick_file_params()`
- `rust-client/src/ui_glass/kit.rs`（约 2.6KB）
  - rust-glass 版薄 `UiKit<'a>` 包装 `&mut rust_glass::Ui`
  - 覆盖 heading/label/secondary/monospace/separator/button/prominent_button/text_edit/text_edit_multiline/toggle/horizontal/scroll 等；含 `draw_log_tail`
  - 方法名尽量与 egui 版 `ui_temp/kit.rs` 一致，后续页面迁移可直接参考
- `rust-client/src/ui_glass/shell.rs`（约 29KB）
  - `GlassWaker`：包装 `ctx.waker()` 的 `Notifier`，后台响应/事件到达时唤醒窗口重绘；在 `setup`/可用时机获取 waker
  - `GlassApp`：实现 rust-glass `App`
  - 左侧 `Panel` 导航：**概览、配置、文件、工作流预览**
  - 主内容用 `region` + `ScrollArea`；底部区域显示最近 response/event 摘要
  - 概览页：连接状态、hello app_version/platform/capabilities 摘要、config revision、错误/Toast、`preview.ready` 路径、Ping、刷新配置、退出服务
  - 配置页：AppState.config 可滚动展示、多行 values JSON 输入、`config.get` / `config.set` 提交与结果/错误显示；Ready 后自动执行一次 `config.get`
  - 文件页：title/filters/initial_dir/default_path 输入 + multiple/save 开关 + `dialog.pick_file` 提交与结果展示
  - 工作流预览页：少量控件占位 + 最近响应/事件日志尾部（不是完整业务页）
  - 中文字体：优先注册 `C:\Windows\Fonts\msyh.ttc`，回退 `simhei.ttf`，并通过 rust-glass 文本 API 切换 sans 字体
  - 关闭：实现 `close_requested`，退出按钮也触发 `store.shutdown(3s)`；`Drop` 再调用 store shutdown
- `rust-client/src/ui_glass/smoke.rs`（约 10.8KB）
  - `run_bridge_smoke()`：无窗口真实 Qt 服务冒烟
  - 流程：等待 hello Ready → ping → 读取 `workflow_mode` → 修改 `workflow_mode`（auto→review 等并恢复）→ 校验 config revision/值 → shutdown
  - 若原值缺失/未知值，只读校验不写入并返回相应 PASS 文案
  - 使用自身子进程退出状态验证清理，不依赖“全局无 Python”

### B1 验证结果（实现子代理报告）

- `cargo fmt -- --check`：退出码 0
- `cargo check --all-targets`：退出码 0
- `cargo test`：32 个测试通过（lib 28 + 集成 4，0 失败）
- `cargo build --release --bin glass_gui`：退出码 0
- `glass_gui --bridge-smoke`：退出码 0，输出摘要：
  `PASS glass-bridge-smoke: ... ping=ok workflow_mode=auto->review->auto revisions=0->1->2 exit_code=0 elapsed=3.86s`
- `temp_gui --headless-smoke`：退出码 0，PASS，约 3.75s
- 短时启动 release GUI：窗口进程存活、Python 子进程拉起；发送窗口关闭后主进程和子进程均退出，无残留。
- 主线已启动过一次 release demo 供用户查看（如果当前桌面还有 `glass_gui` 窗口，先让用户关闭或确认后再做新验证）。

### 关于 rust-glass 控件缺口（B2 前需要记住）

先纠正：rust-glass **已有**较成熟的：
- `TextEdit`（单行/多行 `.rows(n)`、hint、password、search、icon，撤销/重做和中文 IME）
- `Checkbox`、`Radio`、`Toggle`
- `ComboBox`、`Slider`、`Stepper`、`Progress`
- `ScrollArea` / `show_rows` 虚拟化行
- `list::table()` 只是**只读等宽展示**，无选择/编辑/列宽/排序

真正缺口和既定处理方案：
1. **可编辑表格**：不自研通用 DataGrid。优先“列表 + 详情编辑”：
   - 字幕页：左侧 `ScrollArea::show_rows` 自绘可选择行（序号/时间/摘要），右侧详情区用 `TextEdit` 编辑选中段，按钮应用/合并/删除/保存；不做每格内联编辑。
   - 批量/日志：只读列表/表格 + 按钮；需要选择时再自绘行。
   - 只有确实必要时才在 `ui_glass/` 写最小辅助（`show_rows` + 选中 + 单激活单元格 TextEdit 覆盖或侧栏编辑），不做通用列定义/排序/拖拽框架。
2. **复杂配置/样式表单**：常见控件直接映射；复杂字段用 JSON `TextEdit` 兜底或继续调用 Qt 设置对话框命令（`dialog.open_model_manager/open_language/open_prompt/open_subtitle_settings/open_transcription_settings` 等）；颜色可用 rust-glass `color_picker` 或 hex 输入；字体用 `ComboBox`（`style.fonts`）。
3. **图片预览**：`style.preview` 的 `preview.ready` 返回 `image_path`；加 `image` crate 解码 → `ctx.add_image` 上传 → rust-glass `ui.image` 显示。
4. **Qt 独立窗口/原生对话框**：继续走 bridge，不在 rust-glass 里重写视频播放器/原生文件框/日志窗口。
5. **国际化**：不移植 `.qm`，Rust 端直接写中文。

### 已知限制/未测项

- 未手动点击验证 Qt 原生文件对话框（按约定 UI 不自动点击）；B1 已实现 `dialog.pick_file` 发送与结果回填，需要人工测试取消/选择/弹窗后不卡死。
- 未人工确认最终玻璃观感与中文字体渲染细节；已做启动/关闭冒烟和字体回退代码。
- Toast 和 `preview.ready` 事件处理已写，但未在 GUI 中专门触发验证。
- `controller.rs` 未消费 `state.get` 返回状态（A5 提出，尚未修）。
- A5 遗留：真实业务重任务未实跑；VLC 动态库缺失使实际视频播放未测；原生设置弹窗未自动测。
- 当前 B1 页面是“控制台式”输入框/按钮/JSON，不是最终业务 UX。
- 临时 egui 客户端 `temp_gui` 仍保留，eframe 仍留作参考；尚未移除。

### B2 第一切片：准备素材（完成）

- `rust-client/src/ui_glass/page_workflow.rs`：独立页面模块，只做“选择/输入素材 → `workflow.prepare` → 媒体信息与预计输出”，不启动转录、翻译或合成任务。
- 支持本地媒体选择并自动 prepare、手动输入路径或 `http(s)` URL、pending 防重复、取消/错误提示、URL 或缺少 `media` 的容错；展示时长、分辨率、音频轨道及输出路径。
- `shell.rs` 已移除旧工作流占位并接线实际响应，导航改为“准备素材”；响应消费后释放 pending 方法。
- `store.rs` 日志最多保留 300 条；`config.set` 请求值和敏感配置值不再进入日志/配置页显示；`pending_methods` 响应消费后回收。
- `smoke.rs` 真实桥接冒烟新增无网络 URL `workflow.prepare` 并用页面解析器校验。
- 验证：`cargo check --all-targets` 通过；42 个单测 + 4 个集成测试全部通过；release 构建成功；`glass_gui --bridge-smoke` 输出 `prepare=ok` 并正常退出；`temp_gui --headless-smoke` 通过。
- 限制：尚未人工验证本地文件对话框选择与媒体页实际视觉；配置页仍以 JSON 输入作为调试兜底；下一步只需先做字幕或样式中的一个页面。

### B2 第二切片：原版外壳 + 导入页（完成）

- `ui_glass/shell.rs` 已重排为原 Qt 风格：窗口默认 1240×860、最小 1080×760；侧栏为“字幕工作台 / 批量处理 / 字幕样式 / 运行记录”，底部“偏好设置”；工作台内为“导入 / 转录 / 编辑 / 导出”四阶段。默认界面不再显示原始 JSON 调试栏和 B1 控制台导航。
- `ui_glass/page_import.rs`：导入阶段采用素材卡、处理选项卡、媒体与预计输出卡、下一步提示；支持现有文件选择/准备素材及错误/取消；配置控件绑定 `workflow_mode / need_video / transcribe_model / need_optimize / need_split / need_translate / target_language`，用 `config.set` 回写并处理未知当前值；本轮不启动转录。
- `ui_glass/page_placeholders.rs`：转录、编辑、导出以及批量、样式、记录、设置均有原版风格的诚实空状态；不伪造可点击功能，不显示协议名和 JSON。
- `ui_glass/kit.rs` 新增最小 `combo` 包装。`glass_gui.rs` 更新窗口标题和尺寸。
- 验证：`cargo check --all-targets`、47 项库测试 + 4 项集成测试、release 构建和真实 `glass_gui --bridge-smoke` 均通过；实际窗口截图确认 1240×860 下侧栏、品牌、四阶段和导入选项无换行/遮挡。
- 限制：转录/编辑/导出与其它三个主导航仍是骨架；下一步只做“转录阶段 + workflow.start + 进度/错误/阶段切换”，不扩成整条重任务流水线。

## Work State

### Completed

- A0-A4 已完成并验证；A5 部分回归通过且不阻塞 B。
- B1 早期 rust-glass demo 已编码、构建、通过测试/冒烟并启动给用户查看：
  - rust-glass 窗口 + 侧边玻璃导航 + 概览/配置/文件/工作流预览
  - GlassWaker 唤醒机制、hello/自动 config.get、Ping、config get/set、dialog.pick_file、退出清理
  - `--bridge-smoke` 无窗口冒烟通过
- release exe 已存在：`rust-client\target\release\glass_gui.exe`。
- B2 第一版“准备素材”页已接入并构建完成：选择素材/填写来源后可查看媒体信息与预计输出；日志脱敏、截断和 pending 生命周期已收口。

### Active

- 等用户试用新的“准备素材”页并反馈视觉/交互；原生文件对话框和实际媒体信息展示需要人工点一次确认。
- 下一步在用户反馈后，只选一个字幕列表/详情编辑或样式预览页面继续 B2。
- 可顺手处理的小项（非阻塞）：`state.get` 消费问题、Toast/preview 触发显示、按页拆分 `shell.rs`。

### Blocked

- VLC 库缺失使 `video.open` 真实播放无法在当前环境自动化/直接验证。
- 真实 ASR/LLM/下载/合成/真实批量任务未实跑（A5 约定不强行消耗时间/费用）。
- 原生对话框需人工确认。

## Next Move

1. 先确认用户是否已看“准备素材”页；收集对视觉、导航、页面粒度的反馈；不要默认把 B2 做成完整 Qt 复刻。
2. B2 按模块并行/分小步迁移（建议独立文件、最后主线接线）：
   - 准备素材页已完成；后续如需接重任务，再补 start/progress/cancel，不把这一步与 prepare 混在一起。
   - 字幕页：实现列表 + 详情编辑第一版；调用 `subtitle.load/get/update/merge/delete/save/retranslate/process/cancel`。
   - 字幕样式页：`style.list/get/save/fonts/import_fonts/preview`；`preview.ready` 后解码显示预览图。
   - 批量与 LLM 日志页：`batch.*`、`llm_logs.*`、`log.open_window`；日志窗口仍 Qt。
   - 设置页：常用配置用普通控件，复杂字段 JSON/Qt 弹窗兜底。
   - 工作流/字幕/批量可用 `ui_temp/page_*.rs` 的 `View` 结构、参数构造和日志展示作为参考；页面是 immediate-mode `draw(ui, view, ..., actions)` 模式，数据与操作分离已经验证可迁移。
   - 可把 `ui_temp/kit.rs` 的方法名作为 rust-glass `ui_glass/kit.rs` 的参照，但不要做通用跨 GUI trait；缺少的控件用最小本地 helper 或简单替代。
3. B3：视情况移除/保留 `temp_gui`、补 Windows 启动脚本、最终清理和演示验收。
4. 每个子任务后跑最少必要验证（`cargo check`、相关测试、必要时 `--bridge-smoke`）；原生弹窗/最终视觉需人工确认。避免多个 agent 同时编辑同一文件或同时跑改配置测试。

## Relevant Files

- `docs/b_handoff.md`：本交接文档。
- `docs/bridge_protocol.md`：协议/命令/事件契约，B 视为冻结。
- `rust-client/Cargo.toml`：已含 eframe + rust-glass 路径依赖 + dev dep opt。
- `rust-client/src/lib.rs`：导出 `app`、`bridge`、`ui_glass`、`ui_temp`。
- `rust-client/src/bin/glass_gui.rs`：B1 rust-glass 入口和 `--bridge-smoke` 分支。
- `rust-client/src/ui_glass/{mod,store,kit,shell,smoke}.rs`：B1 实现。
- `rust-client/src/bridge/{protocol,client}.rs`：协议信封、客户端/子进程/Notifier（不要破坏）。
- `rust-client/src/app/{state,actions,controller}.rs`：AppState/Action/Controller（不要破坏；`state.get` 消费缺口可后续处理）。
- `rust-client/src/ui_temp/`：A3/A4 临时 egui 客户端与 7 页面参考：
  - `page_config.rs`、`page_file.rs`、`page_debug.rs`、`page_workflow.rs`、`page_subtitle_video.rs`、`page_style.rs`、`page_batch_logs.rs`
  - `kit.rs`、`shell.rs`、`state.rs`、`smoke.rs`
- `rust-client/src/bin/temp_gui.rs`：旧 egui 入口（保留）。
- `videocaptioner/ui/bridge/`：A 侧 Qt 处理器（不要修改）。
- `C:\Users\st107\Desktop\agent\rust-glass\crates\rust-glass\GUIDE.md`：rust-glass API 必读。
- `C:\Users\st107\Desktop\agent\rust-glass\crates\rust-glass\src\widgets\`：控件源码；注意 `list.rs::table` 只读、`text_edit.rs`、`checkbox.rs`、`toggle.rs`、`menu.rs::ComboBox`、`scroll.rs`。

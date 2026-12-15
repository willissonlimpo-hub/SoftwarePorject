# Rust 主窗口 ↔ Qt 隐藏服务桥接协议

> 第一步：定协议和功能边界。本文只定义协议与边界，不代表桥接代码已实现。
> 范围：Windows-only demo，单人 vibe coding，手写即可实现；不引入 gRPC / WebSocket / JSON Schema / 代码生成器。

## 1. 目标、进程与传输

### 1.1 架构

- Rust + rust-glass 负责新的主窗口：导航、布局、表单、字幕表格、样式编辑表单、批量队列表格、LLM 日志表格、配置页和可见的 InfoBar/Toast。
- Python + PyQt5 以**隐藏主窗口**的方式作为本地服务子进程运行；原 `MainWindow`、页面和核心逻辑保留并复用，不再 `show()` 主窗口。
- 原先会 `show()` / `exec_()` 的独立窗口或模态对话框仍由 Qt 弹出（视频播放器、覆盖确认、日志窗口、文件选择、模型管理/下载、语言选择、提示词、字幕设置等）。
- Rust 是唯一可见主窗口；Qt 只负责核心能力、数据与弹出窗口。

### 1.2 进程与管道

- Rust 启动 Python 子进程（实现时可新增类似 `python -m videocaptioner.ui.bridge` 或 `--bridge` 入口；本步骤不写代码）。
- 父进程工作目录建议为仓库根目录；Windows 下使用无控制台窗口方式启动（如 `CREATE_NO_WINDOW`），stderr 重定向到日志文件或由 Rust 持续读取。
- 通信管道：
  - **Rust → Python**：Python 子进程的 `stdin`，每行一条请求。
  - **Python → Rust**：Python 子进程的 `stdout`，每行一条响应或事件。
  - **日志/异常**：只能走 `stderr` 或日志文件，绝不写 `stdout`。
- 编码：UTF-8，无 BOM；每行一个单行 JSON 对象（JSON Lines），以 `\n` 结尾并立即 `flush()`。收发双方忽略空行，并容忍行尾 `\r`。

### 1.3 stdout / stderr 硬约束

- Python 入口启动后**第一时间**把业务 `stdout`（含 PyQt/qfluentwidgets 可能打印的内容）重定向到 `stderr` 或日志文件，只保留一个私有句柄写协议 JSON。
- 仅协议层可写 `stdout`；所有 `print`、日志、traceback、第三方库输出必须进入 `stderr` 或日志文件。
- 一次只能写一行完整 JSON；写入加锁并 `flush()`；禁止美化输出/多行 JSON。
- 协议层写出异常不得影响业务，但必须记录到 `stderr`。
- 若某行无法解析为 JSON：记 `stderr`，并返回 `id:null` 的 `BAD_REQUEST` 响应（Rust 可忽略 `id:null` 响应并作为协议错误处理）。

### 1.4 基本消息格式

所有消息都带 `"v": 1`（协议版本）。三种消息类型：

**请求（Rust → Python）**

```json
{"v":1,"type":"req","id":"12","method":"config.get","params":{"keys":["need_translate"]}}
```

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `v` | int | 是 | 当前固定 `1` |
| `type` | string | 是 | `"req"` |
| `id` | string | 是 | Rust 生成，连接内唯一；用于匹配响应 |
| `method` | string | 是 | 见第 5 节命令清单，区分大小写 |
| `params` | object | 是 | 无参数也用 `{}` |

**响应（Python → Rust）**

成功：

```json
{"v":1,"type":"res","id":"12","ok":true,"result":{"values":{"need_translate":true},"revision":1}}
```

失败：

```json
{"v":1,"type":"res","id":"12","ok":false,"error":{"code":"INVALID_PARAMS","message":"keys 必须是字符串数组","details":{}}}
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `v` | int | `1` |
| `type` | string | `"res"` |
| `id` | string \| null | 对应请求 `id`；无法解析请求时为 `null` |
| `ok` | bool | 成功/失败 |
| `result` | object | `ok:true` 时必有，无内容用 `{}` |
| `error` | object | `ok:false` 时必有：`{code, message, details?}` |

**事件（Python → Rust，异步）**

```json
{"v":1,"type":"evt","event":"task.progress","data":{"task_id":"a1b2c3d4","stage":"transcribe","file_path":"C:\\media\\demo.mp4","percent":42,"message":"正在识别语音"}}
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `v` | int | `1` |
| `type` | string | `"evt"` |
| `event` | string | 见第 6 节 |
| `data` | object | 事件负载，无 `id`，不需响应 |

### 1.5 错误结构

`error` 固定为 `{"code": string, "message": string, "details"?: object|string}`；`message` 可直接给用户看（中文可接受），`details` 用于排障且不得包含密钥。

| code | 含义 |
| --- | --- |
| `BAD_REQUEST` | JSON 非法、缺少必要字段、`v` 非 `1` 等协议错误 |
| `NOT_READY` | 尚未完成 `app.hello` 握手就调用其他命令 |
| `UNKNOWN_METHOD` | 不支持的方法名 |
| `INVALID_PARAMS` | 参数类型/范围/枚举值非法 |
| `NOT_FOUND` | 目标任务、窗口、样式、日志条目等不存在 |
| `FILE_NOT_FOUND` | 输入文件/字幕/视频不存在 |
| `BUSY` | 当前有活动任务或资源不可用，命令被拒绝（如批处理运行中清空队列） |
| `CANCELLED` | 操作被取消/终止导致未完成；用户取消对话框优先用正常响应里的 `cancelled:true` |
| `INTERNAL` | 未预期异常；完整 traceback 写 `stderr`，响应只给简短 message |
| `UNSUPPORTED_VERSION` | 协议版本不兼容（可由任一端在握手/解析时使用） |

> `CHILD_EXITED` 是 Rust 侧合成错误：子进程异常退出时用于失败所有未完成请求，不由 Python 发出。

## 2. 连接生命周期

### 2.1 启动与握手

1. Rust 启动 Python 子进程；Python 初始化 `QApplication`、加载配置、创建**不显示**的 `MainWindow` 与桥接适配层，然后阻塞读取 `stdin`。
2. Rust 发送第一条请求 `app.hello`（见示例）。在握手完成前，Python 对其他命令返回 `NOT_READY`；`app.ping` 可例外放行。
3. Python 在 `app.hello` 响应中返回协议版本、应用版本、平台、能力列表和当前 `State` 快照。
4. Rust 收到成功响应后进入可用状态；如需全量配置，再调用 `config.describe` 与 `config.get`。
5. 握手后 Python 可随时推送事件；首次状态以 `app.hello.result.state` 为准，之后通过 `state.changed` 更新。

### 2.2 请求与响应匹配

- Rust 按 `id` 匹配响应；Python 按请求顺序在主线程执行（见第 7 节串行化），允许响应因异步等待/对话框而延迟。
- Python 必须对每个可解析的请求恰好返回一个响应（除非进程在响应前退出）；事件与请求响应相互独立，不占用 `id`。
- Rust 可为每个请求设置自己的等待超时；超时后仍可能收到迟到响应，需按 `id` 丢弃或记录，不要复用未完成的 `id`。
- 长时间运行的操作（任务、下载、连接测试）应“启动即返回 `task_id`”，后续通过事件推进；需要模态对话框的命令会等到用户关闭对话框后才响应。

### 2.3 关闭流程

1. 正常关闭：Rust 先停止发送新命令，发送 `app.shutdown`（`params:{}`）。
2. Python 停止当前任务/线程（复用现有 `stop`/`stop_all` 等逻辑），关闭 Qt 弹窗/播放窗口，保存仍持有的配置，返回 `{"bye":true}`。
3. Python 刷新协议输出后退出，退出码 `0`；Rust 等待退出，超时（建议 3 秒）后强制结束子进程（Windows 下可结束进程树，避免 ffmpeg/youtube-dl 残留）。
4. Rust 也可直接关闭 `stdin` 模拟 EOF：Python 读到 EOF 视为关闭请求，执行与 `app.shutdown` 相同的清理后退出（此时无法返回响应）。

### 2.4 子进程异常退出

- Rust 读到 `stdout` EOF 或子进程退出后：
  - 将所有未完成请求以本地错误 `CHILD_EXITED` 失败；
  - 标记桥接断开，UI 显示“后台服务已断开”并提供重启入口；
  - 记录子进程退出码与最后一段 `stderr` 日志。
- Python 侧捕获未处理异常并写 `stderr`；若 Qt 主循环因异常退出，尽量先写一条 `toast`/`state.changed`（不保证送达），再以非 0 退出。
- 不在 demo 中做自动重连/恢复任务；重启子进程后重新 `app.hello` 即可。

## 3. 功能边界规则

### 3.1 Rust 主窗口负责

- 主窗口外壳、导航、页面切换、空状态、加载态、禁用态、键盘快捷键。
- 导入页表单、工作流步进展示、进度条、字幕编辑表格与行内编辑、样式表单、批量队列/状态表、LLM 日志筛选表格、配置页所有字段控件。
- 将用户操作翻译为第 5 节命令；把第 6 节事件映射到界面状态；显示 `toast`。
- 负责自己页面的本地 UI 状态（当前页、选中行、表单草稿等），不复制配置持久化、任务编排、输出命名、字幕/样式算法。

### 3.2 Qt 隐藏服务保留

- 现有核心逻辑、任务工厂、线程、ASR/翻译/字幕/合成/ffmpeg/VLC 能力、配置读写（`cfg`/`qconfig`）、样式 JSON、LLM 日志读写。
- 现有页面对象仍存在并作为适配器载体；命令通过**现有公开方法或薄适配函数**驱动，状态与配置保持单一来源（Python 侧 `cfg`）。
- 以下行为保留在 Qt 弹窗/独立窗口，不迁到 Rust：
  - `MyVideoWidget` 视频播放窗口（含字幕轨道、片段播放）；
  - `OverwriteConfirmDialog` 覆盖确认；
  - `LogWindow` 日志窗口；
  - `QFileDialog` 文件/目录/另存为选择；
  - `WhisperCppDownloadDialog`、`FasterWhisperDownloadDialog` 模型/程序管理下载；
  - `LanguageSettingDialog`、`PromptDialog`、`SubtitleSettingDialog`、`TranscriptionSettingDialog`；
  - `LogDetailDialog`、LLM 日志清空确认 `MessageBox`；
  - 其他后续原逻辑中通过 `show()`/`exec_()` 弹出的模态编辑/确认窗口。

### 3.3 禁止事项

- **不要用 UI 自动化模拟点击**：禁止 `QTest.mouseClick`、伪造键盘/鼠标事件、查找按钮文本后 `click()`、通过控件文本抓取数据、强行 `setText` 再触发槽等。
- 不要在两个进程各自维护一份任务状态/配置副本；以 Python `cfg` 与任务对象为准，Rust 通过查询/事件同步。
- 不为了“按钮对齐”把每个按钮都做成命令；命令按用户意图和模块能力划分。
- Rust 不直接读写 `AppData` 下配置/日志/样式文件（除用户通过文件对话框选择的业务文件外）；统一走桥接命令，避免并发写冲突。

## 4. 公共数据结构与约定

- 路径：JSON 字符串，使用 Windows 绝对路径（如 `C:\\media\\demo.mp4`）；禁止相对路径，除非表示目录建议值。
- 时间：`*_ms` 一律为整数毫秒；`percent` 为 0–100 整数；`time_ms` 为 Unix 毫秒时间戳。
- ID：`task_id` 为字符串（复用 `generate_task_id` 或批次内稳定标识）；窗口 `window_id` 由 Python 生成并在会话内稳定；`subtitle` 行 `id` 为字符串（对应现有 ASRData JSON 的 key）。
- `State`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `busy` | bool | 是否有下载/转录/字幕处理/合成等主流程活动 |
| `stage` | string | `idle` / `downloading` / `transcribing` / `transcribed` / `subtitle_processing` / `subtitle_ready` / `exporting` / `done` / `error` / `cancelled` |
| `task_id` | string \| null | 当前工作流 task_id |
| `source` | string \| null | 当前导入源（本地文件或 URL） |
| `video_path` | string \| null | 当前视频路径 |
| `subtitle_path` | string \| null | 当前字幕路径 |
| `subtitle_loaded` | bool | 当前是否已加载字幕到编辑模型 |
| `subtitle_processing` | bool | 字幕优化/翻译/重新翻译是否运行中 |
| `output_paths` | string[] | 当前阶段已知输出文件 |
| `workflow_mode` | string | `"review"` 或 `"auto"` |
| `batch_active` | bool | 批处理是否有等待/运行中任务 |

- `Segment`（字幕行）：`{id:string, start_ms:int, end_ms:int, original:string, translated:string}`。
- `Output`（输出文件）：`{kind:"transcript"|"subtitle"|"video"|"other", path:string}`。
- `Field`（配置描述）：`{key, title, group, type, default, value, options?, min?, max?, restart?}`；`type` 为 `bool` / `int` / `float` / `string` / `enum` / `folder` / `color` / `secret`；`options` 为 `[{value, label}]`。
- 配置键名直接使用现有 `cfg` 属性名（如 `output_dir`、`need_translate`、`target_language`、`transcribe_model`、`subtitle_layout`、`subtitle_render_mode`、`rounded_bg_font_size`）。枚举值使用现有 `Config` 项的序列化值（可能是中文显示值，如 `"简体中文"`）；`config.describe` 的 `options` 给出可接受值。
- 任务批次类型使用稳定 ASCII 值：`transcribe` / `subtitle` / `trans_sub` / `full_process`；状态使用 `waiting` / `running` / `completed` / `failed` / `cancelled`（由适配层与现有 `BatchTaskType`/`BatchTaskStatus` 映射）。

## 5. Demo 命令清单

> 所有 `params` / `result` 都是 JSON object；下表只列关键字段，未列出的字段可扩展但不要删除已有含义。`?` 表示可选。

### 5.1 基础 / 状态

| method | params | result | 说明 |
| --- | --- | --- | --- |
| `app.hello` | `{"client"?:string}` | `{protocol_version:1, app_version:string, platform:string, capabilities:string[], state:State}` | 首条请求，握手；未握手前其他命令返回 `NOT_READY` |
| `app.ping` | `{"nonce"?:string}` | `{pong:true, nonce?, time_ms:int}` | 存活检查 |
| `state.get` | `{}` | `{state:State}` | 主动拉取当前状态快照 |
| `app.shutdown` | `{}` | `{bye:true}` | 请求清理并退出；响应后子进程退出 |

### 5.2 配置

| method | params | result | 说明 |
| --- | --- | --- | --- |
| `config.describe` | `{}` | `{fields:Field[]}` | 返回可配置字段、分组、类型、选项、范围、是否需重启及当前值；字段来自现有 `cfg`（含可用识别模型等动态选项） |
| `config.get` | `{"keys"?:string[]}` | `{values:object, revision:int}` | 省略 `keys` 返回全部；`revision` 每次有效变更递增 |
| `config.set` | `{"values":object}` | `{values:object, changed:string[], revision:int, restart_required:bool}` | 校验并 `cfg.set`、持久化；触发 `config.changed`；`secret` 字段不得写入日志 |
| `config.test_connection` | `{"target":"llm"\|"whisper"}` | `{ok:bool, message:string, models?:string[]}` | 用当前配置执行现有 LLM/Whisper API 连接测试，可能耗时数秒；LLM 成功时返回可用模型列表 |

### 5.3 文件对话框与系统

| method | params | result | 说明 |
| --- | --- | --- | --- |
| `dialog.pick_file` | `{"title"?:string, "filters"?:string, "initial_dir"?:string, "default_path"?:string, "multiple"?:bool, "save"?:bool}` | `{paths:string[], cancelled:bool}` | 调用 Qt `QFileDialog`；`filters` 可直接用 Qt 过滤串（如 `"媒体文件 (*.mp4 *.mkv);;所有文件 (*.*)"`）；`save:true` 使用另存为对话框，`default_path` 作默认全路径/文件名；模态，响应在关闭后返回 |
| `dialog.pick_folder` | `{"title"?:string, "initial_dir"?:string}` | `{path:string\|null, cancelled:bool}` | 目录选择对话框；模态 |
| `shell.reveal_path` | `{"path":string}` | `{ok:bool}` | 在资源管理器中打开文件所在位置/文件夹（复用 `reveal_in_explorer` 或等价逻辑） |

### 5.4 工作流（导入 → 转录 → 字幕 → 导出）

| method | params | result | 说明 |
| --- | --- | --- | --- |
| `workflow.prepare` | `{"source":string}` | `{source:string, kind:"file"\|"url", exists:bool, is_audio?:bool, media?:{duration_ms:int, width:int, height:int, audio_tracks:[{index:int, title?:string, language?:string}], thumbnail_path?:string}, outputs:Output[], ready:bool, reason?:string}` | 校验本地文件或 `http(s)` URL，探测媒体信息（复用视频信息读取），用 `TaskFactory` 计算预期输出；不启动任务。音频源按现有逻辑将 `need_video` 置为 `false` 并触发 `config.changed` |
| `workflow.start` | `{"source"?:string, "audio_track_index"?:int}` | `{task_id:string, stage:"downloading"\|"transcribing", mode:"review"\|"auto"}` | 启动主流程：URL 先下载，本地文件直接转录（复用任务创建/转录页面逻辑）；进度与阶段用事件推送。`review` 转录完成后停在字幕阶段；`auto` 连续执行后续阶段 |
| `workflow.start_subtitle` | `{"path"?:string, "video_path"?:string}` | `{task_id:string}` | 对当前/指定字幕启动字幕处理（校正/断句/翻译，复用 `SubtitleInterface` 的 `SubtitleThread` 流程）；当 `workflow_mode=="auto"` 时按现有逻辑可继续自动导出，否则停在 `subtitle_ready` |
| `workflow.start_synthesis` | `{"video_path"?:string, "subtitle_path"?:string}` | `{started:bool, cancelled?:bool, task_id?:string, output_path:string, skipped?:bool}` | 启动视频合成/导出；若目标输出已存在，内部沿用 `_confirm_overwrite` 弹 Qt `OverwriteConfirmDialog`（取消则 `started:false, cancelled:true`）；`need_video=false` 时不生成视频并 `skipped:true` |
| `workflow.cancel` | `{"task_id"?:string}` | `{cancelled:bool, stage:string, reason?:string}` | 尽力取消当前下载/字幕处理等。当前部分线程无 `stop` 接口时返回 `cancelled:false` 并忽略迟到结果，不强行杀子进程 |

### 5.5 字幕编辑与处理

| method | params | result | 说明 |
| --- | --- | --- | --- |
| `subtitle.load` | `{"path":string}` | `{path:string, video_path?:string, layout:string, segments:Segment[], count:int}` | 读取字幕文件到现有字幕模型/表格（`ASRData.from_subtitle_file`）；清空旧任务关联，刷新状态 |
| `subtitle.get` | `{}` | `{path:string\|null, video_path?:string, processing:bool, segments:Segment[], count:int}` | 获取当前字幕模型全量数据 |
| `subtitle.update` | `{"segments":[{"id":string, "start_ms"?:int, "end_ms"?:int, "original"?:string, "translated"?:string}]}` | `{segments:Segment[], count:int}` | 更新指定行（复用表格模型 `setData`/`update_data` 语义）；触发视频窗口字幕刷新 |
| `subtitle.merge` | `{"ids":string[]}` | `{segments:Segment[], count:int}` | 合并选中行（至少 2 行；开始取最小、结束取最大，原文/译文空格拼接，复用 `merge_selected_rows`） |
| `subtitle.delete` | `{"ids":string[]}` | `{segments:Segment[], count:int}` | 删除选中行并重排 id（复用 `delete_selected_rows`） |
| `subtitle.retranslate` | `{"ids":string[]}` | `{task_id:string}` | 重新翻译选中行（`RetranslateThread`）；过程发 `task.progress`，增量发 `subtitle.updated` |
| `subtitle.process` | `{}` | `{task_id:string}` | 按当前配置对当前字幕模型执行校正/断句/翻译（复用 `SubtitleInterface.start_subtitle_optimization` / `SubtitleThread`）；增量发 `subtitle.updated` |
| `subtitle.cancel` | `{}` | `{cancelled:bool}` | 取消字幕优化/翻译（`cancel_optimization` / `SubtitleThread.stop`）；重新翻译线程若不可停返回 `false` |
| `subtitle.save` | `{"path":string, "format"?:"srt"\|"ass"\|"vtt"\|"json"\|"txt"}` | `{path:string}` | 将当前模型另存为指定路径；`format` 省略按扩展名推断；`.ass` 复用当前样式与排布 |

### 5.6 样式与预览

| method | params | result | 说明 |
| --- | --- | --- | --- |
| `style.list` | `{}` | `{mode:"ass"\|"rounded", current:string, styles:string[]}` | 按当前渲染模式列出可用样式（含默认 `default`） |
| `style.get` | `{"name"?:string}` | `{name:string, mode:"ass"\|"rounded", values:object, preview_image?:string}` | 读取样式值；省略 `name` 用当前样式；`values` 字段沿用现有 `SubtitleStyle` JSON / 圆角样式 JSON（如 `font_name/font_size/text_color/bg_color/corner_radius/padding_h/padding_v/margin_bottom/...` 或 ASS 的 `primary_color/outline_width/secondary` 等） |
| `style.save` | `{"name":string, "values":object, "mode"?:"ass"\|"rounded"}` | `{name:string, mode:string, preview_pending:bool}` | 新建或覆盖保存样式 JSON（替代 Qt 新建样式对话框的命名+保存路径），同时同步 `subtitle_style_name` 及圆角样式对应 `cfg` 字段；触发 `preview.ready` |
| `style.fonts` | `{}` | `{fonts:string[]}` | 返回内置字体与系统字体族（含已导入字体），供 Rust 字体下拉框使用 |
| `style.import_fonts` | `{"paths":string[]}` | `{families:string[], errors:string[]}` | 导入字体文件（复用 `import_fonts`，路径由 `dialog.pick_file` 获得） |
| `style.preview` | `{"name"?:string, "preview_text"?:string, "background_path"?:string}` | `{request_id:string, style_name:string}` | 触发样式预览渲染（复用现有 ASS/圆角预览线程）；完成后发 `preview.ready`；不传参数使用当前配置的文本/背景 |

### 5.7 批量处理

| method | params | result | 说明 |
| --- | --- | --- | --- |
| `batch.add` | `{"paths":string[], "task_type":"transcribe"\|"subtitle"\|"trans_sub"\|"full_process"}` | `{added:string[], skipped:[{path:string, reason:string}], tasks:BatchTask[]}` | 复用批量添加：展开目录（最多 3 层）、过滤扩展名、去重、首项为字幕时按现有逻辑切到字幕任务类型；`BatchTask` 字段见下 |
| `batch.list` | `{}` | `{tasks:BatchTask[]}` | 批次队列快照 |
| `batch.remove` | `{"file_path":string}` | `{removed:bool}` | 从队列移除（活动任务不可移除） |
| `batch.clear` | `{}` | `{cleared:bool}` | 清空队列；有活动任务时返回错误 `BUSY` |
| `batch.start` | `{"paths"?:string[]}` | `{started:string[], cancelled:bool}` | 省略 `paths` 启动全部等待项；启动前沿用 `confirm_overwrite` 检查输出冲突并弹 Qt 确认框，取消则 `started:[], cancelled:true` |
| `batch.cancel` | `{"file_path":string}` | `{cancelled:bool}` | 取消等待中的任务（现有 `stop_task` 只能撤回 `WAITING`；运行中返回 `false`） |
| `batch.stop_all` | `{}` | `{stopped:true}` | 停止批量线程与队列（复用 `stop_all`） |

`BatchTask`：`{file_path:string, task_type:string, status:"waiting"\|"running"\|"completed"\|"failed"\|"cancelled", progress:int, message?:string, outputs?:Output[], error?:string}`。

### 5.8 LLM 日志

| method | params | result | 说明 |
| --- | --- | --- | --- |
| `llm_logs.query` | `{"mode"?:"operations"\|"all", "keyword"?:string, "stage"?:string, "status"?:"success"\|"error"\|"running"\|"skipped"\|"incomplete", "page"?:int, "page_size"?:int}` | `{entries:LogEntry[], total:int, page:int, pages:int, summary:{count:int, duration_ms:int, total_tokens:int, errors:int}}` | 读取并筛选现有 `llm_requests.jsonl`；`mode` 默认 `operations`（复用 `function_records`/`log_metrics` 计算）；`LogEntry` 含 `id`、原始字段及 `stage_name/model/outcome/duration_ms/tokens` 展示字段 |
| `llm_logs.open_detail` | `{"id":string}` | `{opened:true}` | 弹出 Qt 现有 `LogDetailDialog`（模态），关闭后响应 |
| `llm_logs.clear` | `{}` | `{cleared:bool}` | 弹出 Qt 确认 `MessageBox`；确认后删除日志文件，取消则 `cleared:false` |

### 5.9 辅助窗口与 Qt 对话框

| method | params | result | 说明 |
| --- | --- | --- | --- |
| `log.open_window` | `{}` | `{window_id:string, opened:true}` | 打开/激活非模态 Qt `LogWindow`（读取 `app.log`）；用户关闭时发 `aux_window.closed` |
| `video.open` | `{"video_path"?:string, "subtitle_path"?:string, "autoplay"?:bool}` | `{window_id:string}` | 打开/复用 Qt `MyVideoWidget`；未给 `subtitle_path` 但当前有字幕模型时，按现有逻辑生成临时 ASS 并挂载；`autoplay` 默认 `true` |
| `video.play_segment` | `{"start_ms":int, "end_ms":int, "window_id"?:string}` | `{ok:true}` | 在已打开视频窗口播放区间片段（对应 `signalBus.play_video_segment`）；未打开窗口返回 `NOT_FOUND` |
| `video.control` | `{"action":"play"\|"pause"\|"stop"\|"seek", "position_ms"?:int, "window_id"?:string}` | `{ok:true}` | 播放/暂停/停止/跳转 |
| `video.close` | `{"window_id"?:string}` | `{closed:bool}` | 关闭视频窗口 |
| `dialog.confirm_overwrite` | `{"paths":string[]}` | `{confirmed:bool}` | 直接弹 Qt `OverwriteConfirmDialog`；`workflow.start_synthesis` 与 `batch.start` 内部已复用同一确认，正常流程不要重复调用 |
| `dialog.open_language` | `{"model"?:string}` | `{confirmed:bool, language?:string}` | 弹 Qt `LanguageSettingDialog` 编辑源语言；关闭后触发 `config.changed`（若有变更） |
| `dialog.open_prompt` | `{}` | `{confirmed:bool, prompt?:string}` | 弹 Qt `PromptDialog` 编辑 `custom_prompt_text`；关闭后触发 `config.changed` |
| `dialog.open_subtitle_settings` | `{}` | `{closed:true}` | 弹 Qt `SubtitleSettingDialog`（断句开关、中英最大字数）；修改即时写 `cfg` 并发 `config.changed` |
| `dialog.open_transcription_settings` | `{}` | `{closed:true}` | 弹 Qt `TranscriptionSettingDialog`（字幕输出格式）；修改即时发 `config.changed` |
| `dialog.open_model_manager` | `{"model":"whisper_cpp"\|"faster_whisper"}` | `{closed:true}` | 打开 Qt 模型/程序管理下载窗口（`WhisperCppDownloadDialog` / `FasterWhisperDownloadDialog`）；下载进度与结果由该 Qt 窗口展示，关闭后响应 |

## 6. 事件清单

事件均为 `{"v":1,"type":"evt","event":"<name>","data":{...}}`，由 Python 主线程串行写出。

| event | data 字段 | 说明 |
| --- | --- | --- |
| `state.changed` | `State` 的全部字段（扁平对象） | 主流程阶段/忙碌状态/当前文件/批处理活动变化时发送；变化后立即发送最新完整快照 |
| `task.progress` | `{task_id:string\|null, stage:"download"\|"transcribe"\|"subtitle"\|"synthesis"\|"batch", file_path?:string, percent:int, message:string, task_type?:string}` | 进度更新；批处理任务 `stage:"batch"` 并带 `file_path`、`task_type` |
| `task.finished` | `{task_id:string\|null, stage:string, file_path?:string, action?:"download"\|"transcribe"\|"subtitle"\|"retranslate"\|"synthesis"\|"batch", outputs:Output[], summary?:string}` | 某个阶段成功完成；批处理每个文件完成也会发（`stage:"batch"`） |
| `task.error` | `{task_id:string\|null, stage:string, file_path?:string, message:string, code?:string}` | 某阶段失败；`task_id` 可为 `null`（如导入/下载失败） |
| `task.cancelled` | `{task_id:string\|null, stage:string}` | 阶段被取消（与 `state.changed` 的 `cancelled` 配合） |
| `subtitle.updated` | `{task_id?:string, mode:"patch"\|"replace", updates?:[{id:string, original?:string, translated?:string}], segments?:Segment[]}` | 字幕优化/翻译/重新翻译的增量或全量更新；`patch` 用 `updates`，`replace` 用 `segments` |
| `config.changed` | `{values:object, changed:string[], source:"qt"\|"rust"\|"dialog", revision:int}` | 配置变更（Rust `config.set`、Qt 对话框编辑或原逻辑自动改配置都会发） |
| `toast` | `{level:"info"\|"success"\|"warning"\|"error", title:string, message:string, timeout_ms?:int}` | 需要 Rust 显示的轻提示；隐藏主窗口中 `InfoBar` 的替代通道 |
| `preview.ready` | `{request_id:string, style_name:string, mode:"ass"\|"rounded", image_path:string}` | 样式预览渲染完成，Rust 读取 `image_path` 显示 |
| `aux_window.closed` | `{window_id:string, kind:"video"\|"log"\|"dialog", name?:string}` | Qt 独立窗口/对话框关闭；非模态窗口用户自行关闭时必发 |
| `log.appended` | `{stream:"app"\|"llm", line:string, entry?:object}` | 可选/尽力而为：新增日志行（`llm` 时附解析后的 `entry`）；Qt `LogWindow` 仍自行轮询 `app.log`，Rust 可忽略 |

## 7. 关键约定与 demo 简化项

1. **Qt 主线程执行命令**：桥接读线程只负责从 `stdin` 读行并投递到 Qt 主线程（如 queued signal / `QTimer.singleShot` / 自定义事件）；命令处理、任务启动、模型/控件访问都在主线程。工作线程（`QThread`）通过信号回到主线程后，再由桥接写事件。
2. **命令串行化与模态阻塞**：
   - 建议 Rust 同一时刻只发一个会修改状态或打开对话框的命令，收到响应后再发下一个（`app.ping` 例外）。
   - Python 桥接用 FIFO 队列在主线程逐个执行；打开 `exec_()` 模态窗口的命令会阻塞到窗口关闭，期间到达的后续请求**排队不重入**，避免嵌套模态与状态错乱。
   - 有活动长任务时，启动类命令立即返回 `task_id`，不要同步等任务完成；取消命令走独立请求。
3. **InfoBar/通知隐藏问题**：`MainWindow` 隐藏后，挂在隐藏父控件上的 qfluentwidgets `InfoBar` 不可见。适配层应把主窗口可见通知转成 `toast` 事件（或由 Rust 根据命令响应自行提示），不要依赖隐藏窗口的 InfoBar；可见 Qt 对话框/播放窗口内部的 InfoBar 保留即可，注意避免同一消息既弹 Qt InfoBar 又发 `toast` 造成重复。
4. **日志与安全**：完整 traceback/第三方输出写 `stderr` 或日志文件；协议流禁止任何调试输出。`secret` 配置（API Key）仅在本机父子进程管道传输，不写日志、不发 `toast`/事件；Rust 端也不要展示在日志区。
5. **取消语义**：`workflow.cancel`/`subtitle.cancel`/`batch.cancel` 均为尽力而为，响应如实返回是否取消；现有转录/合成/下载线程若无停接口，不为此引入强杀子进程逻辑，demo 以“标记取消并忽略后续结果/等待当前步骤结束”为可接受简化。
6. **用户取消 vs 错误**：文件对话框/覆盖确认/清空确认等用户取消用正常响应中的 `cancelled:false/true` 或 `confirmed:false` 表达；只有异常才用 `ok:false`。
7. **样式修改即保存**：沿用现有样式页“修改即自动保存当前样式 JSON”的行为；`style.save` 负责持久化并触发预览，Rust 不必单独调用保存。
8. **批量队列边界**：`batch.start` 的输出冲突确认由 Qt 完成；批处理运行中禁止 `batch.clear`，返回 `BUSY`；`batch.cancel` 只能撤回等待项，运行项保持现有不可中断语义。
9. **Demo 简化项（暂不做）**：
   - 不做 i18n/多语言，中文硬编码可接受（错误、标题、Toast 直接用中文）。
   - 仅 Windows；不处理 macOS/Linux 平台差异（FasterWhisper 可用性等仍由 Python 现有逻辑判断）。
   - 不做跨平台打包、安装器、自动更新、服务发现、多客户端、鉴权/加密、断线重连与任务恢复。
   - 不追求像素级复刻原 Qt 界面；Rust 只保证功能边界与主流程可用。
   - 不为协议做 JSON Schema/代码生成/复杂版本协商；`v:1` + `app.hello` 足够。
   - 不做完整 UI 页面等价：未列出的细枝末节（快捷键、拖拽、右键菜单样式等）由 Rust 本地决定或后续迭代再补命令。

## 8. 最小示例序列

> 下面 `#` 行是阅读标注，不属于实际 JSON Lines 流；实际管道中每行只能是 JSON，且每行以 `\n` 结束。

```text
# 1) Rust -> Python：握手
{"v":1,"type":"req","id":"1","method":"app.hello","params":{"client":"rust-glass-demo/0.1"}}
# Python -> Rust：握手响应
{"v":1,"type":"res","id":"1","ok":true,"result":{"protocol_version":1,"app_version":"1.5.0","platform":"win32","capabilities":["config","workflow","subtitle","style","batch","llm_logs","video","dialogs"],"state":{"busy":false,"stage":"idle","task_id":null,"source":null,"video_path":null,"subtitle_path":null,"subtitle_loaded":false,"subtitle_processing":false,"output_paths":[],"workflow_mode":"review","batch_active":false}}}

# 2) Rust -> Python：改配置（如开启翻译）
{"v":1,"type":"req","id":"2","method":"config.set","params":{"values":{"need_translate":true,"target_language":"简体中文"}}}
# Python -> Rust：配置响应
{"v":1,"type":"res","id":"2","ok":true,"result":{"values":{"need_translate":true,"target_language":"简体中文"},"changed":["need_translate"],"revision":3,"restart_required":false}}
# Python -> Rust：配置变更事件（Qt 原逻辑或对话框修改时也会发）
{"v":1,"type":"evt","event":"config.changed","data":{"values":{"need_translate":true,"target_language":"简体中文"},"changed":["need_translate"],"source":"rust","revision":3}}

# 3) Rust -> Python：Qt 文件选择
{"v":1,"type":"req","id":"3","method":"dialog.pick_file","params":{"title":"选择媒体文件","filters":"媒体文件 (*.mp4 *.mkv *.mov *.mp3 *.wav);;所有文件 (*.*)"}}
# Python -> Rust：用户选择完成
{"v":1,"type":"res","id":"3","ok":true,"result":{"paths":["C:\\media\\demo.mp4"],"cancelled":false}}

# 4) Rust -> Python：准备素材（探测信息 + 计算输出）
{"v":1,"type":"req","id":"4","method":"workflow.prepare","params":{"source":"C:\\media\\demo.mp4"}}
{"v":1,"type":"res","id":"4","ok":true,"result":{"source":"C:\\media\\demo.mp4","kind":"file","exists":true,"is_audio":false,"media":{"duration_ms":124000,"width":1920,"height":1080,"audio_tracks":[{"index":0,"title":"default"}]},"outputs":[{"kind":"subtitle","path":"C:\\media\\outputs\\demo\\demo_字幕.ass"},{"kind":"transcript","path":"C:\\media\\outputs\\demo\\demo_转录原文.srt"}],"ready":true}}

# 5) Rust -> Python：开始流程（本地文件直接转录）
{"v":1,"type":"req","id":"5","method":"workflow.start","params":{"source":"C:\\media\\demo.mp4"}}
{"v":1,"type":"res","id":"5","ok":true,"result":{"task_id":"a1b2c3d4","stage":"transcribing","mode":"review"}}
# Python -> Rust：阶段/进度事件
{"v":1,"type":"evt","event":"state.changed","data":{"busy":true,"stage":"transcribing","task_id":"a1b2c3d4","source":"C:\\media\\demo.mp4","video_path":"C:\\media\\demo.mp4","subtitle_path":"C:\\media\\outputs\\demo\\demo_转录原文.srt","subtitle_loaded":false,"subtitle_processing":false,"output_paths":[],"workflow_mode":"review","batch_active":false}}
{"v":1,"type":"evt","event":"task.progress","data":{"task_id":"a1b2c3d4","stage":"transcribe","file_path":"C:\\media\\demo.mp4","percent":42,"message":"正在识别语音"}}
{"v":1,"type":"evt","event":"task.finished","data":{"task_id":"a1b2c3d4","stage":"transcribe","file_path":"C:\\media\\demo.mp4","action":"transcribe","outputs":[{"kind":"transcript","path":"C:\\media\\outputs\\demo\\demo_转录原文.srt"}],"summary":"转录完成"}}
{"v":1,"type":"evt","event":"state.changed","data":{"busy":false,"stage":"transcribed","task_id":"a1b2c3d4","source":"C:\\media\\demo.mp4","video_path":"C:\\media\\demo\\demo.mp4","subtitle_path":"C:\\media\\outputs\\demo\\demo_转录原文.srt","subtitle_loaded":false,"subtitle_processing":false,"output_paths":["C:\\media\\outputs\\demo\\demo_转录原文.srt"],"workflow_mode":"review","batch_active":false}}

# 6) Rust -> Python：迁移到字幕页后读取/编辑字幕
{"v":1,"type":"req","id":"6","method":"subtitle.get","params":{}}
{"v":1,"type":"res","id":"6","ok":true,"result":{"path":"C:\\media\\outputs\\demo\\demo_转录原文.srt","processing":false,"count":1,"segments":[{"id":"1","start_ms":0,"end_ms":2400,"original":"Hello world","translated":""}]}}
{"v":1,"type":"req","id":"7","method":"subtitle.update","params":{"segments":[{"id":"1","translated":"你好，世界"}]}}
{"v":1,"type":"res","id":"7","ok":true,"result":{"count":1,"segments":[{"id":"1","start_ms":0,"end_ms":2400,"original":"Hello world","translated":"你好，世界"}]}}

# 7) Rust -> Python：打开 Qt 视频窗口并播放片段
{"v":1,"type":"req","id":"8","method":"video.open","params":{"video_path":"C:\\media\\demo.mp4"}}
{"v":1,"type":"res","id":"8","ok":true,"result":{"window_id":"video-1"}}
{"v":1,"type":"req","id":"9","method":"video.play_segment","params":{"window_id":"video-1","start_ms":0,"end_ms":2350}}
{"v":1,"type":"res","id":"9","ok":true,"result":{"ok":true}}

# 8) Rust -> Python：启动导出（若输出已存在，Qt 弹 OverwriteConfirmDialog，响应等待用户选择）
{"v":1,"type":"req","id":"10","method":"workflow.start_synthesis","params":{}}
{"v":1,"type":"res","id":"10","ok":true,"result":{"started":true,"task_id":"a1b2c3d4","output_path":"C:\\media\\outputs\\demo\\demo_视频_压制字幕-圆角背景.mp4"}}
{"v":1,"type":"evt","event":"task.progress","data":{"task_id":"a1b2c3d4","stage":"synthesis","file_path":"C:\\media\\demo.mp4","percent":70,"message":"正在合成视频"}}
{"v":1,"type":"evt","event":"task.finished","data":{"task_id":"a1b2c3d4","stage":"synthesis","file_path":"C:\\media\\demo.mp4","action":"synthesis","outputs":[{"kind":"video","path":"C:\\media\\outputs\\demo\\demo_视频_压制字幕-圆角背景.mp4"}],"summary":"导出完成"}}
{"v":1,"type":"evt","event":"state.changed","data":{"busy":false,"stage":"done","task_id":null,"source":"C:\\media\\demo.mp4","video_path":"C:\\media\\demo\\demo.mp4","subtitle_path":"C:\\media\\outputs\\demo\\demo_字幕.ass","subtitle_loaded":false,"subtitle_processing":false,"output_paths":["C:\\media\\outputs\\demo\\demo_视频_压制字幕-圆角背景.mp4"],"workflow_mode":"review","batch_active":false}}

# 9) Rust -> Python：关闭
{"v":1,"type":"req","id":"11","method":"app.shutdown","params":{}}
{"v":1,"type":"res","id":"11","ok":true,"result":{"bye":true}}
```

# 智幕

智幕是一款视频字幕处理桌面工具，支持语音识别、字幕编辑、字幕优化、翻译和视频合成。本仓库用于软件工程课程中的研究与二次开发。

仓库目前包含两套桌面入口：

- **Rust 客户端**：使用 Rust 和 `rust-glass` 实现可见主窗口，是当前主要开发的新界面。
- **Python / Qt 客户端**：保留原有界面和业务功能，同时为 Rust 客户端提供隐藏的后台桥接服务。

Rust 客户端通过本地 JSON Lines 与 Python 桥接进程通信，复用识别、字幕处理、翻译和视频合成等后台能力。

## 主要功能

| 功能 | 说明 |
| --- | --- |
| 语音识别 | 将音视频中的语音转换为带时间轴的字幕，支持多种识别引擎 |
| 字幕编辑 | 预览视频，调整字幕文本和时间轴 |
| 字幕优化 | 使用大语言模型辅助纠错、断句和润色 |
| 多语言翻译 | 支持谷歌、MyMemory 和 OpenAI 兼容接口等翻译方式 |
| 字幕与视频合成 | 设置字幕样式，将字幕封装或烧录到视频 |
| 批量任务 | 添加多个处理任务，查看进度与处理结果 |
| 在线视频下载 | 支持下载工具兼容的视频平台 |
| 命令行处理 | 提供转录、翻译、合成和配音等命令 |

不同识别引擎和翻译服务的网络、模型及 API 配置要求不同，可在软件设置中选择。

## 从源码运行

需要 Git、uv，以及用于音视频处理的 FFmpeg。项目支持 Python 3.10–3.12，建议使用 Python 3.12。
如需构建 Rust 客户端，还需要 Rust 1.90+ 和可用的 C 链接器（MSVC Build Tools 或 MinGW）。

### 准备 Python 环境

```powershell
git clone --branch coursework https://github.com/willissonlimpo-hub/SoftwarePorject.git
cd SoftwarePorject
uv sync --frozen --python 3.12
```

Windows 可通过以下命令安装 FFmpeg，安装后重新打开终端：

```powershell
winget install --id Gyan.FFmpeg -e
```

### 运行 Rust 客户端

Rust 客户端依赖 [`rust-glass`](https://github.com/MasterKPG/rust-glass)。当前
[`rust-client/Cargo.toml`](rust-client/Cargo.toml) 使用相对路径
`../../rust-glass/crates/rust-glass`，因此 `rust-glass` 源码需要与 `SoftwarePorject`
仓库位于同一个父目录：

```text
<父目录>/
├─ SoftwarePorject/
└─ rust-glass/
```

若同级目录还没有 `rust-glass`，先在仓库根目录克隆：

```powershell
git clone https://github.com/MasterKPG/rust-glass.git ..\rust-glass
```

然后构建并运行 Rust 客户端：

```powershell
cd rust-client
cargo run --release --bin glass_gui
```

Windows 上若默认链接器不可用，可以使用 MinGW：

```powershell
cargo rustc --release --bin glass_gui -- -C linker=C:\mingw64\bin\gcc.exe
.\target\release\glass_gui.exe
```

构建产物位于 `rust-client\target\release\glass_gui.exe`。Rust 客户端启动后会自动运行
`.venv\Scripts\python.exe -m videocaptioner.ui.bridge`，所以运行前必须完成上面的
`uv sync`。当前 Rust 界面包含工作台（导入、转录、编辑、导出）、批量处理、运行记录和
偏好设置；字幕样式页仍在迁移中，目前为占位界面。

该可执行文件目前用于本地开发运行，依赖仓库中的 `.venv` 和 Python 源码，不是独立安装包。

### 运行原 Python / Qt 客户端

本地已经有源码时，在仓库根目录运行：

```powershell
uv run --frozen videocaptioner-gui
```

修改界面或功能代码后，关闭程序并重新运行即可查看效果。内部 Python 包名和命令仍使用
`videocaptioner`。

## 大语言模型配置

字幕优化和大模型翻译需要自行配置服务商的 API Base URL、API Key 和模型名称。可通过桌面端设置页面配置，也可使用命令行：

```powershell
uv run videocaptioner config set llm.api_base https://api.openai.com/v1
uv run videocaptioner config set llm.api_key "your-key"
uv run videocaptioner config set llm.model "model-name"
```

API Key、个人配置和处理产生的音视频文件应存放在本地。

## 命令行示例

```powershell
# 语音转字幕
uv run videocaptioner transcribe video.mp4 --asr bijian

# 翻译字幕
uv run videocaptioner subtitle input.srt --translator google --target-language en

# 将字幕合成到视频
uv run videocaptioner synthesize video.mp4 -s subtitle.srt

# 查看命令帮助
uv run videocaptioner --help
```

更多参数见 [命令行说明](docs/cli.md)。

## 开发与打包

当前开发分支为 `coursework`。

Python / Qt 客户端：

```powershell
# 代码检查
uv run ruff check .

# 字幕与语音识别相关测试
uv run pytest tests/test_asr/ tests/test_subtitle/ -q

# 构建当前平台的桌面程序
uv run --with pyinstaller --with static-ffmpeg python scripts/build_desktop.py
```

Python 构建产物位于 `dist/` 和 `artifacts/`。本仓库暂未发布“智幕”安装包，可先从源码运行。

Rust 客户端：

```powershell
cd rust-client
cargo fmt -- --check
cargo test
cargo build --release --bin glass_gui
```

完成 `uv sync` 后，还可以运行桥接冒烟检查：

```powershell
.\target\release\glass_gui.exe --bridge-smoke
```

问题反馈：[GitHub Issues](https://github.com/willissonlimpo-hub/SoftwarePorject/issues)。

## 开源来源与许可证

本项目基于 [VideoCaptioner](https://github.com/WEIFENG2333/VideoCaptioner)（原作者 Weifeng）进行二次开发，沿用 [GPL-3.0 许可证](LICENSE)。原始提交历史和相关版权声明予以保留。

界面使用 [HarmonyOS Sans Fonts](https://developer.harmonyos.com/cn/docs/design/des-guides/font-0000001157868583)，其版权与许可声明见 `resource/gui_fonts/HarmonyOS_Sans_SC/LICENSE.txt`。

Rust 客户端使用 [rust-glass](https://github.com/MasterKPG/rust-glass)，其许可为 MIT / Apache-2.0。

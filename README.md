# 智幕

智幕是一款视频字幕处理桌面工具，支持语音识别、字幕编辑、字幕优化、翻译和视频合成。本仓库用于软件工程课程中的研究与二次开发。

## 主要功能

| 功能 | 说明 |
| --- | --- |
| 语音识别 | 将音视频中的语音转换为带时间轴的字幕，支持多种识别引擎 |
| 字幕编辑 | 预览视频，调整字幕文本和时间轴 |
| 字幕优化 | 使用大语言模型辅助纠错、断句和润色 |
| 多语言翻译 | 支持谷歌、MyMemory 和 OpenAI 兼容接口等翻译方式 |
| 字幕与视频合成 | 设置字幕样式，将字幕封装或烧录到视频 |
| 批量任务 | 添加多个处理任务，查看进度与处理结果 |
| 账户与数据管理 | 服务端注册与身份验证、找回密码、个人项目、草稿与备份恢复 |
| 在线视频下载 | 支持下载工具兼容的视频平台 |
| 命令行处理 | 提供转录、翻译、合成和配音等命令 |

不同识别引擎和翻译服务的网络、模型及 API 配置要求不同，可在软件设置中选择。

## 从源码运行

**Windows 快速体验**：解压本分支的完整源码，双击 `scripts/run.bat`。首次运行需要联网安装依赖，完成后会打开登录窗口。选择“创建账户”即可使用，不需要另外部署服务器。

手动运行需要 Git、uv，以及用于音视频处理的 FFmpeg。项目支持 Python 3.10–3.12，建议使用 Python 3.12。

```powershell
git clone --branch feat/user-data-management-20261216 https://github.com/willissonlimpo-hub/SoftwarePorject.git
cd SoftwarePorject
uv sync --frozen --python 3.12
uv run --frozen videocaptioner-gui
```

Windows 可通过以下命令安装 FFmpeg，安装后重新打开终端：

```powershell
winget install --id Gyan.FFmpeg -e
```

本地已经有源码时，在项目目录运行：

```powershell
uv run --frozen videocaptioner-gui
```

修改界面或功能代码后，关闭程序并重新运行即可查看效果。内部 Python 包名和命令仍使用 `videocaptioner`。

## 账户与个人项目

桌面端默认会自动启动仅本机可访问的账户服务，无需手动另开终端，直接注册并登录即可。账号数据默认保存在 `~/.zhimu-server/accounts.sqlite3`，默认端口被占用时会自动选择可用端口。跨设备或多人共用账户时，可部署独立服务并将 `ZHIMU_SERVER` 指向该 HTTPS 地址；独立服务仍可通过 `python -m pip install -r server/requirements.txt` 和 `python -m server` 启动。

注册后请保存一次性恢复码。“我的项目”只保存视频项目：新建项目时仅允许导入有效视频，自动生成原视频封面，并把原视频与处理完成的视频分开显示；从字幕工作台导入视频并开始处理后也会自动创建项目，后续生成的字幕文件自动归入同一项目。双击项目会打开原视频所在目录，“继续编辑”才进入字幕工作台。“我的项目”同时保留任务详情和字幕版本入口。“账户与数据”可以管理个人资料、修改密码、导入导出备份及退出登录。账户服务保存账户、项目索引、草稿、设置和运行记录，原始媒体与导出文件保留在用户设备上。

数据库结构、数据位置、备份范围与模块代码分工见 [用户账户与数据管理说明](docs/用户账户与数据管理.md)。命令行处理继续沿用原有入口，不需要桌面账户登录。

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

```powershell
# 代码检查
uv run ruff check .

# 字幕与语音识别相关测试
uv run pytest tests/test_asr/ tests/test_subtitle/ -q

# 构建当前平台的桌面程序
uv run --with pyinstaller --with static-ffmpeg python scripts/build_desktop.py
```

Windows 建议将 Python 构建环境放在不含中文的路径中。构建需要 64 位 VLC 运行库（包含 `libvlc.dll`、`libvlccore.dll` 和 `plugins/`）。可安装 VLC 后构建，或指定解压后的目录：

```powershell
uv run --with pyinstaller --with static-ffmpeg python scripts/build_desktop.py --vlc-dir "C:\Program Files\VideoLAN\VLC"
uv run python scripts/smoke_desktop.py dist/VideoCaptioner
```

构建产物位于 `dist/VideoCaptioner/`，压缩包位于 `artifacts/`。Windows 程序包已包含 Python、FFmpeg、FFprobe、VLC 和默认字体。完整解压后双击 `VideoCaptioner.exe` 启动界面；`VideoCaptioner-CLI.exe` 用于命令行。请保留同目录下的 `_internal/`，不要只复制 EXE。

个人设置、导入字体、模型和日志保存在用户数据目录；在线识别、翻译等服务仍需按所选服务配置网络和 API，离线识别模型按需下载。

问题反馈：[GitHub Issues](https://github.com/willissonlimpo-hub/SoftwarePorject/issues)。

## 开源来源与许可证

本项目基于 [VideoCaptioner](https://github.com/WEIFENG2333/VideoCaptioner)（原作者 Weifeng）进行二次开发，沿用 [GPL-3.0 许可证](LICENSE)。原始提交历史和相关版权声明予以保留。

界面使用 [HarmonyOS Sans Fonts](https://developer.harmonyos.com/cn/docs/design/des-guides/font-0000001157868583)，其版权与许可声明见 `resource/gui_fonts/HarmonyOS_Sans_SC/LICENSE.txt`。

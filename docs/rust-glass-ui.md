# rust-glass 界面与构建

本版在已整合 stone292 功能的版本上，将背景、材质、强调色、圆角和控件状态统一到 rust-glass 的设计语言。保留原有布局、快捷键、配置及业务流程，包含转录、翻译、校正、断句、字幕编辑、字体导入、配音、软硬字幕导出、批处理和运行记录。

## 渲染结构

- `native/vendor/rust-glass/`：固定到上游 0.4.0，提交 `92ca11a5902f4804cac4dda4d287b0f44c18914d` 的引擎与 WGSL 着色器，保留原始源文件及双许可证。
- `native/rust-glass-bridge/`：持续运行的 Rust 子进程，通过上游 `Headless`、`Glass`、`Material::THICK/REGULAR` 绘制玻璃板。
- `videocaptioner/ui/common/rust_glass.py`：Qt 异步控制器，只传递原创背景 RGBA 和可见控件几何，文字、视频、文件内容与 API 密钥不进入玻璃渲染过程。
- `rust_glass_material.py`：银灰/石墨色背景、蓝色强调色和同风格原生备用材质。

主窗口、侧栏、工作流导航、卡片及输入控件使用实际 GPU 材质。功能控件仍由 PyQt5 承载，保留字幕表格和 VLC 预览；没有将业务程序重写为独立 Rust 应用。独立弹出菜单与对话框采用相同视觉规则的 Qt 材质，系统文件选择器保留原生交互。

## 本地构建

需要 Rust 1.90 或更新版本和平台链接器（Windows：Visual Studio C++ Build Tools；macOS：Xcode Command Line Tools）。

```powershell
python scripts/build_rust_glass.py
python -m videocaptioner
```

脚本使用 Cargo.lock 构建并复制文件到 resource/bin/，二进制不提交。也可在 native/rust-glass-bridge 中执行 `cargo build --locked --release`，源代码运行时自动查找生成的文件。

桌面打包脚本自动构建并捆绑渲染器与许可证，GitHub Actions 已配置 Rust 工具链及缓存。Python wheel 不自动附带原生引擎；可以通过环境变量 ZHIMU_GLASS_RENDERER 指定独立构建的文件。

## 性能与兼容

布局、尺寸或主题改变后合并请求，由 Rust 子进程异步渲染。滚动时使用共享背景，停止后刷新材质；空闲时无连续 GPU 渲染循环。文字、焦点、悬停及按下动画仍由 Qt 原生绘制。

首次初始化与着色器编译可能需要数秒，此时先显示备用材质。渲染器不存在、崩溃、超时或显卡不可用时自动降级，功能仍可操作。ZHIMU_GLASS_DISABLE=1 可强制启用备用材质。

## 验证

`tests/test_rust_glass.py` 覆盖滚动裁剪、隐藏控件、异常与分片协议、过期帧、真实 GPU 往返、DPI、深浅主题及空闲停止渲染。GPU 检查在没有构建原生程序时跳过，其余检查不依赖外部模型服务。

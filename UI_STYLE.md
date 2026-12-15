# Atrium visual migration

Visual reference: [Atrium Desktop](https://github.com/wynter-yaxley/atrium-desktop),
its DESIGN / CONTROLS documentation and official material / control-center examples.

- Original cream, coral, lilac and blue ribbon backdrop with light / dark variants.
- Shared 24 px glass panels, 20 px menus and height-based capsule controls.
- Background-only refraction, mild edge dispersion, directional highlights and shallow shadows.
- Single blue accent (`#0A84FF`); neutral hover/press surfaces and visible keyboard focus.
- Regional text/icon brightness uses the reference's 0.50 / 0.42 hysteresis.
- Existing pages, workflows, control positions, configuration bindings and media handling remain intact.

## Renderer scope

This is a native PyQt5 adaptation, not Atrium's Direct3D desktop compositor.
Glass samples an application-owned procedural background, never the user's desktop,
video frames or foreground text. Lens textures are cached per surface and invalidated
on movement, resize or theme changes; hover only repaints the state overlay.
Native OS file dialogs keep their operating-system appearance.

## Verification

`tests/test_atrium_material.py` covers material colors, lens caching/invalidation,
regional ink, native editing, workflow selection, popup paint and deleted-widget safety.
Use the existing feature tests to check file paths, fonts, exports and request history.

## 可读性与滚动优化

- 浅色控件使用半透明渐变中性底色、方向性高光与柔和细轮廓；选中、焦点保留同一蓝色强调。
- 显式注册本机字体，优先使用随应用分发的 HarmonyOS Sans SC 静态字体（Regular / Medium / Bold），加载失败时回退至 Microsoft YaHei UI / 微软雅黑、Noto Sans SC / MiSans，中文和拉丁字符优先使用同一家族；未安装的字体不强制指定。此变更不改变字幕字体设置。
- 运行记录禁用单元格换行，功能列按字体度量留足宽度，较长内容省略并保留悬浮详情。
- 滚轮使用 140 ms 可即时反向的短缓动；触控板像素输入直接响应，小幅角度累计而不丢弃，保留 Shift 横向滚动和 Ctrl 原生交互。
- 列表按像素滚动，边界输入传递到外层滚动区域。文本编辑器保留原生滚轮逻辑。
- 滚动时跳过逐控件折射，使用共享的预模糊背景；停止 150 ms 后恢复折射并刷新区域文字颜色。按钮和面板均不对整棵子控件树施加阴影缓冲，层次由玻璃边缘高光提供。
- 区域颜色缓存随位置、背景尺寸和主题失效，避免重复亮度采样与调色板反馈循环。

`tests/test_ui_polish.py` 覆盖以上交互和缓存行为。缓动参数和渲染调用次数有回归测试，尚未给出特定硬件的帧率性能承诺。

## 字体与浅色材质修正

- 正文和选项统一使用 14 px 常规字重；20 px 页面标题使用真实粗体。QSS 与 QFont 保持一致，避免 CSS 再次请求不存在的中等字重。
- 字体权重限定在实际安装的字形中；采用完整 hinting 与平台默认栅格化，不强制灰阶抗锯齿。保留 Auto DPI 和 Windows 缩放设置，字幕字体不受影响。
- 面板不再使用 QGraphicsDropShadowEffect，避免将前景文字和玻璃背景一起送入离屏效果缓冲。模糊仍只作用于应用背景。
- 按钮、选项和输入框共用渐变底板/方向性边缘高光，浅色减弱灰黑描边与不透明白底；选中蓝色、勾选标记与键盘焦点保持可辨。

## 浅色背景层次

- 左上角原有近白色背景改为低饱和冷灰蓝渐变，为浅色玻璃底板与白色边缘高光预留亮度差；右下彩色丝带保持原有构图。
- 浅色左上白色光晕从 alpha 80 收敛到 18，避免抹平导航、选项与输入框轮廓。不加粗控件边框，不改变布局和字体。
- 深色背景不变。测试覆盖多种窗口比例的左上亮度范围、真实未选中控件与背景的亮度差，以及深色渲染快照。


## 胶囊按钮与按压反馈

- 普通按钮、选项胶囊、导航按钮与工作台页签共用渐变玻璃反馈。主操作采用蓝色斜向渐变，选中项采用半透明蓝色渐变，保留勾选标记和键盘焦点。
- 悬停 140 ms、鼠标按下 80 ms、松开回弹 180 ms，均使用可中断的 OutCubic 缓动，从当前帧衔接。键盘按下与松开立即反馈；键盘焦点保留清晰焦点圈，鼠标点击仅显示渐变微光，避免叠加粗重轮廓。
- 边缘高光随悬停和按压改变亮度与渐变位置，叠加有限的半透明细描边形成微光；静止时不持续播放动画，不添加模糊或阴影效果缓冲。
- 按压仅让玻璃表面向内收缩最多 0.7 px，文字、图标、控件几何和点击区域保持原位，避免字体缩放模糊及布局跳动。
- 拖出、失焦、禁用和隐藏会复位按压反馈。事件处理仅绘制反馈，点击、菜单、配置绑定和原生键盘操作仍由 Qt 控件负责。

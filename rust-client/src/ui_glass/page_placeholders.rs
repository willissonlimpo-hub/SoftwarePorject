use crate::ui_glass::kit::UiKit;

pub fn draw_transcribe_stage(ui: &mut UiKit) {
    ui.heading("转录");
    ui.secondary("选择素材和识别设置，开始后将在这里查看媒体信息与处理进度。");
    ui.space(4.0);

    ui.card(|ui| {
        ui.subheading("识别设置");
        ui.label("选择素材 · 识别引擎 · 识别语言 · 字幕格式");
        ui.secondary("这些选项会沿用偏好设置中的当前值。");
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("媒体概览");
        ui.secondary("尚未开始转录");
        ui.label("分辨率 —   时长 —   音轨 —");
        ui.secondary("素材缩略图、文件大小和音轨选择将在下一阶段显示。");
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("处理状态");
        ui.horizontal(|ui| {
            ui.label("等待开始转录");
            ui.secondary("进度与取消将在下一阶段接入");
        });
    });
}

pub fn draw_edit_stage(ui: &mut UiKit) {
    ui.heading("编辑字幕");
    ui.secondary("校对识别结果、合并或删除片段，并在需要时做校正、断句与翻译。");
    ui.space(4.0);

    ui.card(|ui| {
        ui.horizontal(|ui| {
            ui.label("导入字幕");
            ui.label("另存为");
            ui.label("预览视频");
            ui.secondary("更多");
        });
        ui.secondary("字幕文件操作将在下一阶段接入。");
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("字幕处理");
        ui.label("字幕排布 · 译文语言");
        ui.secondary("字幕校正 · 自动断句 · 翻译");
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("还没有字幕");
        ui.secondary("导入字幕后会在这里显示片段列表，并在右侧编辑选中内容。");
        ui.space(3.0);
        ui.separator();
        ui.space(3.0);
        ui.label("时间");
        ui.secondary("00:00 → 00:00");
        ui.label("原文 / 译文");
        ui.secondary("选择左侧字幕后开始编辑");
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.horizontal(|ui| {
            ui.label("导入字幕后可编辑");
            ui.secondary("处理与保存将在下一阶段接入");
        });
    });
}

pub fn draw_export_stage(ui: &mut UiKit) {
    ui.heading("导出");
    ui.secondary("选择视频和字幕，确认字幕外观与输出方式后生成最终文件。");
    ui.space(4.0);

    ui.card(|ui| {
        ui.subheading("合成素材");
        ui.label("视频");
        ui.secondary("尚未选择视频文件");
        ui.space(2.0);
        ui.label("字幕");
        ui.secondary("尚未选择字幕文件");
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("导出选项");
        ui.label("输出内容 · 字幕方式 · 视频质量");
        ui.secondary("字幕外观可在“字幕样式”中调整。");
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("输出位置");
        ui.secondary("确认素材后会在这里显示预计输出路径。");
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.horizontal(|ui| {
            ui.label("等待选择导出素材");
            ui.secondary("导出视频将在下一阶段接入");
        });
    });
}

pub fn draw_batch_page(ui: &mut UiKit) {
    ui.secondary("把多个文件加入队列，统一安排转录、字幕处理或完整流程。");
    ui.space(4.0);

    ui.card(|ui| {
        ui.horizontal(|ui| {
            ui.label("全部处理");
            ui.label("添加文件");
            ui.label("清空列表");
            ui.secondary("开始处理将在下一阶段接入");
        });
        ui.secondary("字幕文件任务与音视频任务的队列规则会沿用原版逻辑。");
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("处理队列为空");
        ui.secondary("添加文件后，这里会显示文件名、进度、状态和输出文件。");
        ui.space(3.0);
        ui.separator();
        ui.space(3.0);
        ui.horizontal(|ui| {
            ui.label("文件名");
            ui.secondary("进度 · 状态 · 输出文件");
        });
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("结果位置");
        ui.secondary("选择队列中的任务后，可在这里查看完整输入与输出路径。");
    });
}

pub fn draw_style_page(ui: &mut UiKit) {
    ui.secondary("调整字体、配色和排布，并通过实时预览确认最终字幕效果。");
    ui.space(4.0);

    ui.card(|ui| {
        ui.subheading("实时预览");
        ui.space(3.0);
        ui.label("字幕预览尚未生成");
        ui.secondary("接入样式数据后，这里会显示 16:9 的画面预览。");
        ui.space(3.0);
        ui.separator();
        ui.space(2.0);
        ui.horizontal(|ui| {
            ui.label("当前样式");
            ui.secondary("默认样式");
            ui.secondary("新建样式 · 导入字体");
        });
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("字幕外观");
        ui.label("字幕排布");
        ui.secondary("原文 / 译文排布与显示模式");
        ui.space(2.0);
        ui.label("字体与颜色");
        ui.secondary("字体、字号、主文字颜色、描边与背景");
        ui.space(2.0);
        ui.label("预览设置");
        ui.secondary("预览文字、背景图片与方向");
    });

    ui.space(4.0);
    ui.secondary("样式加载、保存、字体导入和预览将在后续阶段接入。");
}

pub fn draw_logs_page(ui: &mut UiKit) {
    ui.secondary("查看各功能耗时、模型用量与请求详情。");
    ui.space(4.0);

    ui.card(|ui| {
        ui.horizontal(|ui| {
            ui.label("记录数 —");
            ui.secondary("累计耗时 —");
            ui.secondary("已返回 Token —");
            ui.secondary("异常记录 —");
        });
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.horizontal(|ui| {
            ui.label("功能记录");
            ui.secondary("搜索文件、任务或模型");
            ui.secondary("全部功能 · 全部状态");
            ui.secondary("刷新 · 清空");
        });
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("暂无运行记录");
        ui.secondary("执行转录、字幕处理或导出后，记录会自动显示在这里。");
        ui.space(3.0);
        ui.separator();
        ui.space(3.0);
        ui.horizontal(|ui| {
            ui.label("开始时间");
            ui.secondary("功能 · 文件 · 模型 · 状态 · 耗时 · Token");
        });
    });

    ui.space(4.0);
    ui.secondary("记录筛选、分页和详情窗口将在后续阶段接入。");
}

pub fn draw_settings_page(ui: &mut UiKit) {
    ui.secondary("管理识别模型、翻译服务、字幕输出与常用应用选项。");
    ui.space(4.0);

    ui.card(|ui| {
        ui.horizontal(|ui| {
            ui.label("模型服务");
            ui.secondary("处理规则");
            ui.secondary("应用设置");
        });
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("模型服务");
        ui.label("转录模型与 Whisper API");
        ui.secondary("选择语音识别服务，并配置对应模型与连接。");
        ui.space(3.0);
        ui.separator();
        ui.space(3.0);
        ui.label("LLM 服务");
        ui.secondary("用于字幕校正、断句和翻译。");
        ui.space(3.0);
        ui.separator();
        ui.space(3.0);
        ui.label("翻译服务");
        ui.secondary("选择翻译方式，并设置模型、批大小与并行选项。");
    });

    ui.space(4.0);
    ui.card(|ui| {
        ui.subheading("其他设置");
        ui.label("处理规则");
        ui.secondary("校正、翻译、字幕排布、视频合成与输出质量。");
        ui.space(2.0);
        ui.label("应用设置");
        ui.secondary("下载目录、结果目录、缓存与基础应用选项。");
    });

    ui.space(4.0);
    ui.secondary("表单编辑、连接测试和复杂弹窗将在后续阶段接入。");
}

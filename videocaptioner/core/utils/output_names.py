"""Readable names shared by output previews and file writers."""
import re
from pathlib import Path

from videocaptioner.core.entities import SubtitleLayoutEnum


def source_name(source):
    name = Path(source).stem
    # Remove only labels written by this application, preserving the user's title.
    name = re.sub(r"^(?:【(?:原始字幕|下载字幕|样式字幕|字幕|智幕)】)+", "", name)
    name = re.sub(r"_(?:转录原文|字幕_[^/\\]+|视频_(?:软字幕|压制字幕-ASS|压制字幕-圆角背景))$", "", name)
    return name or "未命名"


def subtitle_name(source, layout, language="", translated=False):
    if not translated or layout == SubtitleLayoutEnum.ONLY_ORIGINAL:
        kind = "原文"
    elif layout == SubtitleLayoutEnum.ONLY_TRANSLATE:
        kind = "译文"
    else:
        kind = "双语-" + layout.value
    if translated and layout != SubtitleLayoutEnum.ONLY_ORIGINAL and language:
        kind += "-" + str(getattr(language, "value", language))
    return source_name(source) + "_字幕_" + kind

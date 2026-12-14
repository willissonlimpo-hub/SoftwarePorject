"""
翻译模块

提供多种翻译服务: OpenAI LLM、Google、MyMemory、DeepLX
"""

from videocaptioner.core.entities import SubtitleProcessData
from videocaptioner.core.translate.base import BaseTranslator
from videocaptioner.core.translate.deeplx_translator import DeepLXTranslator
from videocaptioner.core.translate.factory import TranslatorFactory
from videocaptioner.core.translate.google_translator import GoogleTranslator
from videocaptioner.core.translate.llm_translator import LLMTranslator
from videocaptioner.core.translate.mymemory_translator import MyMemoryTranslator
from videocaptioner.core.translate.types import TargetLanguage, TranslatorType

__all__ = [
    "BaseTranslator",
    "SubtitleProcessData",
    "TranslatorFactory",
    "TranslatorType",
    "TargetLanguage",
    "DeepLXTranslator",
    "GoogleTranslator",
    "LLMTranslator",
    "MyMemoryTranslator",
]

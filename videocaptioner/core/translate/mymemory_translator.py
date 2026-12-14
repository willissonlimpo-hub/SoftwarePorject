"""MyMemory 翻译器"""

import html
import time
from typing import Callable, List, Optional

import requests

from videocaptioner.core.entities import SubtitleProcessData
from videocaptioner.core.translate.base import BaseTranslator
from videocaptioner.core.translate.types import TargetLanguage, get_language_code
from videocaptioner.core.utils.cache import generate_cache_key


class MyMemoryTranslator(BaseTranslator):
    """MyMemory 翻译器

    使用 MyMemory 免费公共接口，无需 API Key。
    匿名额度约 5000 字符/天，单次查询上限 500 字符，超出需分段。
    """

    ENDPOINT = "https://api.mymemory.translated.net/get"
    MAX_QUERY_CHARS = 500

    def __init__(
        self,
        thread_num: int,
        batch_num: int,
        target_language: TargetLanguage,
        timeout: int = 15,
        update_callback: Optional[Callable] = None,
    ):
        super().__init__(
            thread_num=thread_num,
            batch_num=batch_num,
            target_language=target_language,
            update_callback=update_callback,
        )
        self.timeout = timeout
        self.session = requests.Session()

    def _translate_chunk(
        self, subtitle_chunk: List[SubtitleProcessData]
    ) -> List[SubtitleProcessData]:
        """翻译字幕块"""
        target_lang = get_language_code(self.target_language, "mymemory")
        langpair = f"Autodetect|{target_lang}"

        for data in subtitle_chunk:
            data.translated_text = self._translate_text(data.original_text, langpair)

        return subtitle_chunk

    def _translate_text(self, text: str, langpair: str) -> str:
        """翻译单条文本，过长时按 500 字符分段后拼接"""
        parts = self._split_text(text)
        if not parts:
            return text
        translated = [
            self._request_translation(part, langpair) for part in parts
        ]
        return " ".join(translated).strip()

    def _request_translation(self, text: str, langpair: str) -> str:
        """请求单段文本，带有限重试"""
        last_error: Optional[Exception] = None
        for attempt in range(3):
            try:
                response = self.session.get(
                    self.ENDPOINT,
                    params={"q": text, "langpair": langpair},
                    timeout=self.timeout,
                )
                response.raise_for_status()
                payload = response.json()
                status = str(payload.get("responseStatus"))
                if status == "200":
                    translated = (payload.get("responseData") or {}).get(
                        "translatedText"
                    ) or ""
                    if translated.strip():
                        return html.unescape(translated)
                    raise RuntimeError("MyMemory returned empty translation")
                detail = payload.get("responseDetails") or (
                    f"MyMemory responseStatus={status}"
                )
                # 配额或参数错误重试无意义，直接抛出
                if status in ("403", "429"):
                    raise RuntimeError(detail)
                last_error = RuntimeError(detail)
            except requests.RequestException as e:
                last_error = e
            if attempt < 2:
                time.sleep(1 + attempt)
        raise last_error or RuntimeError("MyMemory translation failed")

    @classmethod
    def _split_text(cls, text: str) -> List[str]:
        """将文本按不超过 MAX_QUERY_CHARS 的长度切分"""
        text = (text or "").strip()
        if not text:
            return []
        if len(text) <= cls.MAX_QUERY_CHARS:
            return [text]

        parts: List[str] = []
        remaining = text
        while len(remaining) > cls.MAX_QUERY_CHARS:
            window = remaining[: cls.MAX_QUERY_CHARS]
            cut = max(window.rfind(ch) for ch in "。！？.!?;；\n ")
            cut = cut + 1 if cut > 0 else cls.MAX_QUERY_CHARS
            parts.append(remaining[:cut].strip())
            remaining = remaining[cut:].strip()
        if remaining:
            parts.append(remaining)
        return [p for p in parts if p]

    def _get_cache_key(self, chunk: List[SubtitleProcessData]) -> str:
        """生成缓存键"""
        class_name = self.__class__.__name__
        chunk_key = generate_cache_key(chunk)
        lang = self.target_language.value
        return f"{class_name}:{chunk_key}:{lang}"

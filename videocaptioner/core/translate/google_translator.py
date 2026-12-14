"""Google 翻译器"""

import html
import re
from typing import Callable, List, Optional

import requests

from videocaptioner.core.entities import SubtitleProcessData
from videocaptioner.core.translate.base import BaseTranslator
from videocaptioner.core.translate.types import TargetLanguage, get_language_code
from videocaptioner.core.utils.cache import generate_cache_key


class GoogleTranslator(BaseTranslator):
    """谷歌翻译器"""

    def __init__(
        self,
        thread_num: int,
        batch_num: int,
        target_language: TargetLanguage,
        timeout: int,
        update_callback: Optional[Callable],
    ):
        super().__init__(
            thread_num=thread_num,
            batch_num=batch_num,
            target_language=target_language,
            update_callback=update_callback,
        )
        self.timeout = timeout
        self.session = requests.Session()
        self.endpoint = "https://translate.google.com/m"
        self.headers = {
            "User-Agent": "Mozilla/4.0 (compatible;MSIE 6.0;Windows NT 5.1;SV1;.NET CLR 1.1.4322;.NET CLR 2.0.50727;.NET CLR 3.0.04506.30)"
        }

    def _translate_chunk(
        self, subtitle_chunk: List[SubtitleProcessData]
    ) -> List[SubtitleProcessData]:
        """翻译字幕块"""
        target_lang = get_language_code(self.target_language, "google")

        for data in subtitle_chunk:
            if not data.original_text.strip():
                data.translated_text = ""
                continue
            text = data.original_text[:5000]  # google translate max length
            response = self.session.get(
                self.endpoint,
                params={"tl": target_lang, "sl": "auto", "q": text},
                headers=self.headers,
                timeout=self.timeout,
            )

            if response.status_code == 400:
                snippet = response.text[:200].strip()
                raise RuntimeError(
                    f"Google Translate returned 400 error for segment {data.index}: {snippet}"
                )
            response.raise_for_status()
            re_result = re.findall(
                r'(?s)class="(?:t0|result-container)">(.*?)<', response.text
            )
            if not re_result:
                raise RuntimeError(
                    f"Cannot extract translation from Google response for segment {data.index}"
                )
            translated = html.unescape(re_result[0])
            if not translated.strip():
                raise RuntimeError(
                    f"Google Translate returned empty translation for segment {data.index}"
                )
            data.translated_text = translated

        return subtitle_chunk

    def _get_cache_key(self, chunk: List[SubtitleProcessData]) -> str:
        """生成缓存键"""
        class_name = self.__class__.__name__
        chunk_key = generate_cache_key(chunk)
        lang = self.target_language.value
        return f"{class_name}:{chunk_key}:{lang}"

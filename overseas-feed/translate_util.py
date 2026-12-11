"""Translate English text to Simplified Chinese with caching and fallbacks."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from translate_offline import ArgosEnglishChinese

CACHE_PATH = Path(__file__).resolve().parent / "data" / "translate_cache.json"

# CJK unified ideographs + common punctuation ranges
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _load_cache() -> dict:
    if CACHE_PATH.exists():
        try:
            return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_cache(cache: dict) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def mostly_chinese(text: str) -> bool:
    if not text or not text.strip():
        return True
    cjk = len(_CJK_RE.findall(text))
    letters = sum(1 for c in text if c.isalpha())
    if letters == 0:
        return True
    return cjk / max(letters, 1) > 0.3


def valid_translation(original: str, result: str | None) -> bool:
    """Reject unchanged echoes, missing Chinese, and error responses."""
    return (isinstance(result, str)
            and result.strip().casefold() != original.strip().casefold()
            and len(_CJK_RE.findall(result)) >= 2
            and not any(ord(c) < 32 and c not in "\r\n\t" for c in result)
            and "mymemory warning" not in result.lower())


def _key(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _mymemory(text: str, timeout: float = 20.0) -> str | None:
    # MyMemory free API; max ~500 chars per request
    chunk = text[:450]
    url = (
        "https://api.mymemory.translated.net/get?q="
        + urllib.parse.quote(chunk)
        + "&langpair=en|zh-CN"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "muzBot-feed/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    status = data.get("responseStatus")
    out = (data.get("responseData") or {}).get("translatedText")
    if status == 200 and out:
        # MyMemory sometimes returns the original on failure
        if out.strip().lower() == chunk.strip().lower() and not mostly_chinese(out):
            return None
        return out
    return None


def _google_gtx(text: str, timeout: float = 15.0) -> str | None:
    chunk = text[:450]
    url = (
        "https://translate.googleapis.com/translate_a/single"
        f"?client=gtx&sl=en&tl=zh-CN&dt=t&q={urllib.parse.quote(chunk)}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    parts = [p[0] for p in (data[0] or []) if p and p[0]]
    if parts:
        return "".join(parts)
    return None


class Translator:
    def __init__(self, min_interval: float = 0.35, *, require_offline: bool = False):
        model = os.environ.get("RSS_TRANSLATION_MODEL")
        if require_offline and not model:
            raise SystemExit("The validated aggregate build requires an offline translation model.")
        self.offline = bool(model)
        self.backends = (ArgosEnglishChinese(Path(model)),) if model else (_mymemory, _google_gtx)
        self.cache = {} if self.offline else _load_cache()
        self.min_interval = 0 if self.offline else min_interval
        self._last = 0.0
        self.ok = 0
        self.fail = 0
        self.skipped = 0

    def _throttle(self) -> None:
        now = time.time()
        wait = self.min_interval - (now - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()

    def translate(self, text: str | None) -> str:
        if not text:
            return ""
        text = text.strip()
        if not text:
            return ""
        if mostly_chinese(text):
            self.skipped += 1
            return text

        k = _key(text)
        if valid_translation(text, self.cache.get(k)):
            return self.cache[k]
        self.cache.pop(k, None)

        result = None
        for fn in self.backends:
            try:
                self._throttle()
                result = fn(text)
                if valid_translation(text, result):
                    break
                result = None
            except Exception:
                continue

        if result:
            self.cache[k] = result
            self.ok += 1
            if not self.offline and self.ok % 5 == 0:
                _save_cache(self.cache)
            return result

        self.fail += 1
        # Keep English but do not cache, so a later run can retry when APIs recover
        return text

    def flush(self) -> None:
        if not self.offline:
            _save_cache(self.cache)

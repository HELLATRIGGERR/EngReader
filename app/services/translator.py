from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import urllib.request
from typing import Optional

from app.config import CACHE_DIR
from app.models import TranslateResponse

TRANSLATION_CACHE_PATH = CACHE_DIR / "translations.json"
_cache: dict[str, str] | None = None
_BAD_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\xad\u200b\ufeff\ufffd]+")


def _load_cache() -> dict[str, str]:
    global _cache
    if _cache is not None:
        return _cache
    if TRANSLATION_CACHE_PATH.exists():
        try:
            _cache = json.loads(TRANSLATION_CACHE_PATH.read_text(encoding="utf-8"))
            return _cache
        except Exception:
            pass
    _cache = {}
    return _cache


def _save_cache() -> None:
    if _cache is None:
        return
    try:
        tmp = TRANSLATION_CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(_cache, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(TRANSLATION_CACHE_PATH)
    except Exception:
        pass


def translate_text(text: str, source: str = "en", target: str = "uk") -> TranslateResponse:
    sanitized = _BAD_CHARS_RE.sub(" ", text)
    cleaned = " ".join(sanitized.strip().split())
    if not cleaned:
        return TranslateResponse(text="", translation="", source=source, target=target)

    # Cap single lookup length to stay responsive
    clipped = cleaned[:2000]
    key = hashlib.sha1(f"{source}:{target}:{clipped}".encode("utf-8")).hexdigest()
    cache = _load_cache()
    if key in cache:
        return TranslateResponse(
            text=clipped,
            translation=cache[key],
            source=source,
            target=target,
            cached=True,
        )

    last_err: Optional[str] = None

    # Primary: Google Translate public endpoint
    try:
        params = urllib.parse.urlencode(
            {"client": "gtx", "sl": source, "tl": target, "dt": "t", "q": clipped}
        )
        url = f"https://translate.googleapis.com/translate_a/single?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=7) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        translated = "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
        if translated:
            cache[key] = translated
            _save_cache()
            return TranslateResponse(
                text=clipped, translation=translated, source=source, target=target, cached=False
            )
    except Exception as exc:
        last_err = str(exc)

    # Fallback: MyMemory public API (for phrases <= 500 chars)
    try:
        mm_query = clipped[:490]
        params = urllib.parse.urlencode({"q": mm_query, "langpair": f"{source}|{target}"})
        url = f"https://api.mymemory.translated.net/get?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=7) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        translated = (data.get("responseData") or {}).get("translatedText", "").strip()
        if translated:
            cache[key] = translated
            _save_cache()
            return TranslateResponse(
                text=clipped, translation=translated, source=source, target=target, cached=False
            )
    except Exception as exc:
        last_err = str(exc)

    return TranslateResponse(
        text=clipped,
        translation="",
        source=source,
        target=target,
        cached=False,
        error=f"Не вдалося перекласти онлайн: {last_err}",
    )

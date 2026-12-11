# app/nodes/language_translator.py

import json
import time
from concurrent.futures import ThreadPoolExecutor

import requests

GTX_URL = "https://translate.googleapis.com/translate_a/single"
GTX_CHUNK = 500        # keeps the request URL short
DEEP_CHUNK = 4000      # deep_translator limit is ~5000 chars
TIMEOUT = 15
RETRIES = 3
MAX_INPUT_CHARS = 20000
MAX_WORKERS = 4

_FALLBACK_LANGUAGES = {
    "english": "en", "hindi": "hi", "odia": "or", "telugu": "te", "tamil": "ta",
    "bengali": "bn", "marathi": "mr", "gujarati": "gu", "kannada": "kn",
    "malayalam": "ml", "punjabi": "pa", "urdu": "ur", "assamese": "as",
    "nepali": "ne", "sinhala": "si", "spanish": "es", "french": "fr",
    "german": "de", "italian": "it", "portuguese": "pt", "dutch": "nl",
    "russian": "ru", "ukrainian": "uk", "polish": "pl", "turkish": "tr",
    "greek": "el", "hebrew": "iw", "arabic": "ar", "persian": "fa",
    "japanese": "ja", "korean": "ko", "chinese (simplified)": "zh-CN",
    "chinese (traditional)": "zh-TW", "thai": "th", "vietnamese": "vi",
    "indonesian": "id", "malay": "ms", "swahili": "sw",
}

_lang_cache = None


class TranslateError(Exception):
    pass


# ───────────────────────── languages ─────────────────────────

def language_list():
    """[{'name': 'Hindi', 'code': 'hi'}, ...] sorted by name. Cached."""
    global _lang_cache
    if _lang_cache is None:
        try:
            from deep_translator import GoogleTranslator
            raw = GoogleTranslator().get_supported_languages(as_dict=True)
        except Exception:
            raw = _FALLBACK_LANGUAGES
        _lang_cache = sorted(
            ({"name": n.title(), "code": c} for n, c in raw.items()),
            key=lambda x: x["name"],
        )
    return _lang_cache


def _by_code():
    return {l["code"].lower(): l for l in language_list()}


def selected_codes(cfg):
    """Canonical, de-duplicated target codes from config (unknown codes are skipped)."""
    known = _by_code()
    out, seen = [], set()
    for item in (cfg or {}).get("target_languages") or []:
        raw = item.get("code") if isinstance(item, dict) else item
        lang = known.get(str(raw or "").strip().lower())
        if lang and lang["code"] not in seen:
            seen.add(lang["code"])
            out.append(lang["code"])
    return out


def language_name(code):
    lang = _by_code().get(str(code or "").lower())
    return lang["name"] if lang else (code or "Unknown")


# ───────────────────────── providers ─────────────────────────

def chunk_text(text, size):
    """Split into chunks <= size chars, preferring whitespace; order preserved, nothing dropped."""
    chunks = []
    while len(text) > size:
        cut = text.rfind(" ", 0, size)
        if cut <= 0:
            cut = size
        chunks.append(text[:cut])
        text = text[cut:].lstrip()
    if text:
        chunks.append(text)
    return chunks


def _retry(fn):
    delay = 1
    for attempt in range(RETRIES):
        try:
            return fn()
        except (requests.Timeout, requests.ConnectionError, _Transient):
            if attempt == RETRIES - 1:
                raise
            time.sleep(delay)
            delay *= 2


class _Transient(Exception):
    pass


def _gtx_chunk(chunk, code):
    resp = requests.get(
        GTX_URL,
        params={"client": "gtx", "sl": "auto", "tl": code, "dt": "t", "q": chunk},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=TIMEOUT,
    )
    if resp.status_code == 429 or resp.status_code >= 500:
        raise _Transient(f"HTTP {resp.status_code}")
    resp.raise_for_status()
    try:
        data = resp.json()
        text = "".join(seg[0] for seg in data[0] if seg and seg[0])
        detected = data[2] if len(data) > 2 and isinstance(data[2], str) else None
    except (ValueError, IndexError, KeyError, TypeError):
        raise TranslateError("malformed response from translation endpoint")
    return text, detected


def _translate_gtx(text, code):
    parts, detected = [], None
    for chunk in chunk_text(text, GTX_CHUNK):
        part, det = _retry(lambda c=chunk: _gtx_chunk(c, code))
        if not part:
            raise TranslateError("empty translation chunk")
        parts.append(part)
        detected = detected or det
    return " ".join(parts).strip(), detected


def _translate_deep(text, code):
    try:
        from deep_translator import GoogleTranslator
    except ImportError:
        raise TranslateError("deep-translator is not installed")
    parts = []
    for chunk in chunk_text(text, DEEP_CHUNK):
        def call(c=chunk):
            try:
                return GoogleTranslator(source="auto", target=code).translate(c)
            except Exception as exc:  # noqa: BLE001
                msg = str(exc).lower()
                if "too many requests" in msg or "429" in msg:
                    raise _Transient(str(exc))
                raise
        part = _retry(call)
        if not part:
            raise TranslateError("empty translation chunk")
        parts.append(part)
    return " ".join(parts).strip()


def translate_one(text, code):
    """(translated, detected_code|None). gtx first, deep_translator as fallback. Raises TranslateError."""
    errors = []
    try:
        return _translate_gtx(text, code)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"gtx: {type(exc).__name__}: {str(exc)[:120]}")
    try:
        return _translate_deep(text, code), None
    except Exception as exc:  # noqa: BLE001
        errors.append(f"deep_translator: {type(exc).__name__}: {str(exc)[:120]}")
    raise TranslateError("; ".join(errors))


def _detect_fallback(text):
    try:
        from langdetect import detect
        return detect(text)
    except Exception:  # noqa: BLE001
        return None


# ───────────────────────── node ─────────────────────────

def _empty(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def language_translator_node(state, config):
    cfg = config or {}
    name = "Language Translator"

    mode = str(cfg.get("config_mode") or "").strip().lower()
    runtime_value = state.get("current_value")
    static_value = cfg.get("input_value")

    if mode == "static":
        value = static_value
        if _empty(value):
            raise ValueError(f"{name}: input text is required in Static mode.")
    elif mode == "dynamic":
        value = runtime_value
        if _empty(value):
            raise ValueError(
                f"{name}: no runtime input resolved in Dynamic mode (map a variable or connect a node)."
            )
    else:
        value = runtime_value if not _empty(runtime_value) else static_value
        if _empty(value):
            raise ValueError(f"{name}: input text is required (connect a node, map a variable, or enter text).")

    text = _text(value)
    if len(text) > MAX_INPUT_CHARS:
        raise ValueError(f"{name}: input is {len(text)} characters; the limit is {MAX_INPUT_CHARS}.")

    raw_targets = cfg.get("target_languages")
    if not isinstance(raw_targets, list) or not raw_targets:
        raise ValueError(f"{name}: select at least one target language.")
    codes = selected_codes(cfg)
    if len(codes) != len({(t.get("code") if isinstance(t, dict) else t) for t in raw_targets}):
        raise ValueError(f"{name}: one or more selected target languages are not supported.")

    def work(code):
        try:
            return code, translate_one(text, code), None
        except TranslateError as exc:
            return code, None, str(exc)

    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(codes))) as pool:
        results = list(pool.map(work, codes))

    translations, errors, detected = {}, {}, None
    for code, res, err in results:
        if err:
            errors[code] = {"language": language_name(code), "message": err}
        else:
            translated, det = res
            translations[code] = {"language": language_name(code), "code": code, "text": translated}
            detected = detected or det

    if not translations:
        detail = "; ".join(f"{c}: {e['message']}" for c, e in errors.items())
        raise ValueError(f"{name}: all translations failed. {detail}")

    detected = detected or _detect_fallback(text)
    src_code = None
    if detected:
        known = _by_code()
        src_code = known[detected.lower()]["code"] if detected.lower() in known else detected
    out = {
        "original_text": text,
        "source_language": {
            "name": language_name(src_code) if src_code else "Unknown",
            "code": src_code,
        },
        "translations": translations,
        "errors": errors,
        "status": "partial" if errors else "success",
    }
    return {
        "current_value": out,
        "data": {**(state.get("data") or {}), "language_translator": out},
    }

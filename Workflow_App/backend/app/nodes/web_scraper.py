# app/nodes/web_scraper.py

from app.scraper.core import (
    Retryable, ScrapeError, apply_text_limit, save_result, validate_url,
)
from app.scraper.techniques import TECHNIQUES, run_technique

NAME = "Web Scraper"
DEFAULT_RETRIES, DEFAULT_TIMEOUT, DEFAULT_MAX_CHARS = 3, 30, 10000


def _int(value, default, lo, hi, label):
    if value is None or value == "":
        return default
    if isinstance(value, bool) or isinstance(value, float) and value != int(value):
        raise ValueError(f"{NAME}: {label} must be a whole number.")
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{NAME}: {label} must be a whole number.")
    if n < lo or (hi is not None and n > hi):
        raise ValueError(f"{NAME}: {label} must be between {lo} and {hi if hi is not None else 'unlimited'}.")
    return n


def web_scraper_node(state, config):
    cfg = config or {}

    # ── input (same Static/Dynamic contract as the Base64 node) ──
    mode = str(cfg.get("config_mode") or "").strip().lower()
    runtime_value, static_value = state.get("current_value"), cfg.get("input_value")
    empty = lambda v: v is None or (isinstance(v, str) and not v.strip())
    if mode == "static":
        value = static_value
        if empty(value):
            raise ValueError(f"{NAME}: URL is required in Static mode.")
    elif mode == "dynamic":
        value = runtime_value
        if empty(value):
            raise ValueError(f"{NAME}: no runtime URL resolved in Dynamic mode (map a variable or connect a node).")
    else:
        value = runtime_value if not empty(runtime_value) else static_value
        if empty(value):
            raise ValueError(f"{NAME}: URL is required (connect a node, map a variable, or enter a URL).")
    if not isinstance(value, str):
        raise ValueError(f"{NAME}: the URL input must be text, got {type(value).__name__}.")
    url = value.strip()

    # ── settings ──
    technique = str(cfg.get("technique") or "").strip().lower()
    if not technique:
        raise ValueError(f"{NAME}: select a scraping technique.")
    if technique not in TECHNIQUES:
        raise ValueError(f"{NAME}: unsupported scraping technique '{technique}'.")
    retries = _int(cfg.get("retry_value"), DEFAULT_RETRIES, 0, 10, "Retry Value")
    timeout = _int(cfg.get("timeout_seconds"), DEFAULT_TIMEOUT, 1, 300, "Timeout Seconds")
    max_chars = _int(cfg.get("max_characters"), DEFAULT_MAX_CHARS, 1, None, "Maximum Text Characters")
    save = cfg.get("save_download", True)
    save = True if save is None else bool(save)

    # ── scrape (only the selected technique runs; no fallback) ──
    try:
        validate_url(url)
        page = run_technique(technique, url, timeout, retries)
    except (ScrapeError, Retryable) as exc:
        raise ValueError(f"{NAME} ({TECHNIQUES[technique][0]}): {exc}")
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"{NAME} ({TECHNIQUES[technique][0]}): {type(exc).__name__}: {str(exc)[:200]}")

    raw_html = page.pop("raw_html", None)
    full_text = page.get("text") or ""
    limited = apply_text_limit(full_text, max_chars)

    out = {
        "url": url, "final_url": page["final_url"], "technique": technique,
        "retrieved_by": page["retrieved_by"], "status": "success",
        "status_code": page["status_code"], "content_type": page["content_type"],
        "title": page["title"], **limited,
        "html": page["html"], "metadata": page["metadata"],
        "links": page["links"], "images": page["images"],
        "saved_file": {"saved": False, "filename": None, "path": None, "error": None},
        "error": None,
    }
    if page.get("feed"):
        out["feed"] = page["feed"]

    if save:
        out["saved_file"] = save_result(out, raw_html, full_text)   # untruncated content
        if not out["saved_file"]["saved"]:
            out["status"] = "partial"
            out["error"] = f"Scrape succeeded but saving failed: {out['saved_file']['error']}"

    return {
        "current_value": out,
        "data": {**(state.get("data") or {}), "web_scraper": out},
    }
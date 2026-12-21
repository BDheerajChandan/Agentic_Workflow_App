# app/nodes/tesseract_ocr.py
# Tesseract OCR node. Images are read from PostgreSQL and processed entirely in memory.
# One or many images per run: each image is OCR'd independently and returned in `images`.

import hashlib
import json
import logging
import os
import re

from app import runtime
from app.database import image_repository
from app.ocr import engine

log = logging.getLogger(__name__)

NAME = "Tesseract OCR"
ASSET_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_IMAGES = int(os.getenv("OCR_MAX_IMAGES", "50"))
_ID_KEYS = ("image_asset_id", "asset_id", "file_id", "id")


def collect_ids(value, out: list, depth: int = 0) -> None:
    """Collects every image asset id found in a string / dict / list (order preserved, de-duplicated)."""
    if value is None or depth > 6:
        return
    if isinstance(value, str):
        s = value.strip()
        if s and s[0] in "{[":
            try:
                collect_ids(json.loads(s), out, depth + 1)
            except ValueError:
                pass
            return
        if ASSET_ID_RE.match(s) and s not in out:
            out.append(s)
        return
    if isinstance(value, dict):
        for key in ("image_assets", "images"):
            if value.get(key):
                collect_ids(value[key], out, depth + 1)
                return
        for key in _ID_KEYS:
            before = len(out)
            collect_ids(value.get(key), out, depth + 1)
            if len(out) > before:
                return
        for key in ("image_asset", "metadata"):
            collect_ids(value.get(key), out, depth + 1)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            collect_ids(item, out, depth + 1)


def ids_from(*sources) -> list[str]:
    """Ids from the first source that yields any."""
    for src in sources:
        found: list[str] = []
        collect_ids(src, found)
        if found:
            return found
    return []


class _ImageError(ValueError):
    def __init__(self, message, filename=None):
        super().__init__(message)
        self.filename = filename


def _ocr_one(asset_id: str, options: dict) -> dict:
    try:
        found = runtime.run_async(image_repository.get_image(asset_id), timeout=120)
    except Exception:  # noqa: BLE001
        raise _ImageError("could not read the image from the database.")
    if not found:
        raise _ImageError("image asset not found (it may have been deleted).")
    meta, data = found
    filename = meta["filename"]

    try:
        result, png = engine.run(data, options, want_processed_png=options["save_processed_image"])
    except engine.OcrError as exc:
        raise _ImageError(str(exc), filename)
    except Exception as exc:  # noqa: BLE001
        log.exception("Tesseract OCR failed for %s", asset_id)
        raise _ImageError(f"OCR failed unexpectedly ({type(exc).__name__}).", filename)
    finally:
        del data

    processed_id = None
    if png:
        try:
            stem = filename.rsplit(".", 1)[0] or "image"
            rec, _ = runtime.run_async(
                image_repository.create_image(
                    f"{stem}_processed.png", "image/png", "png", png, hashlib.sha256(png).hexdigest(),
                    result["processing"]["processed_width"], result["processing"]["processed_height"],
                ),
                timeout=120,
            )
            processed_id = rec["asset_id"]
        except Exception:  # noqa: BLE001
            log.exception("Could not store the processed image")
            result["processing"]["processed_image_warning"] = "The processed image could not be saved."

    entry = {
        "status": result["status"],
        "image_asset_id": asset_id,
        "filename": filename,
        "image": {k: meta.get(k) for k in ("content_type", "file_extension", "size_bytes", "width", "height")},
        "processed_image_asset_id": processed_id,
        "ocr": result["ocr"],
        "processing": result["processing"],
    }
    if result.get("pixel_analysis"):
        entry["pixel_analysis"] = result["pixel_analysis"]
    if result.get("message"):
        entry["message"] = result["message"]
    return entry

def _results_by_filename(entries: list) -> dict:
    """{filename: full per-image response}; duplicate names get ' (2)', ' (3)' suffixes."""
    results, seen = {}, {}
    for e in entries:
        base = e.get("filename") or f"image_{e['index']}"
        seen[base] = seen.get(base, 0) + 1
        key = base if seen[base] == 1 else f"{base} ({seen[base]})"
        results[key] = {k: v for k, v in e.items() if k != "index"}
    return results

def tesseract_ocr_node(state, config):
    cfg = config or {}
    mode = str(cfg.get("config_mode") or "").strip().lower()

    static_ids = ids_from(cfg.get("image_assets"), cfg.get("image_asset"))
    runtime_ids = ids_from(
        state.get("image_input"),                                  # Input Value Mapping
        state.get("current_value"),                                # connected node value
        state.get("image_assets"),                                 # Start / Playground images
        state.get("image_asset_id"),
        (state.get("data") or {}).get("start_image_assets"),
    )

    if mode == "static":
        ids = static_ids
        if not ids:
            raise ValueError(f"{NAME}: upload at least one image in Static mode.")
    elif mode == "dynamic":
        ids = runtime_ids
        if not ids:
            raise ValueError(f"{NAME}: no image reference resolved in Dynamic mode (map a variable, attach images to Start/Playground, or connect a node).")
    else:
        ids = runtime_ids or static_ids
        if not ids:
            raise ValueError(f"{NAME}: no image provided (upload an image, map a variable, or connect a node).")
    if len(ids) > MAX_IMAGES:
        raise ValueError(f"{NAME}: too many images ({len(ids)}); the limit is {MAX_IMAGES} per run.")

    try:
        options = engine.normalize_options(cfg)
    except engine.OcrError as exc:
        raise ValueError(f"{NAME}: {exc}")

    entries = []
    for index, asset_id in enumerate(ids, 1):
        try:
            entry = _ocr_one(asset_id, options)
        except _ImageError as exc:
            if len(ids) == 1:
                raise ValueError(f"{NAME}: {exc}")
            entry = {"status": "failed", "image_asset_id": asset_id, "filename": exc.filename, "error": str(exc)}
        entry = {"index": index, **entry}
        entries.append(entry)

    ok = [e for e in entries if e["status"] != "failed"]
    if not ok:
        raise ValueError(f"{NAME}: every image failed. First error: {entries[0].get('error')}")

    first = ok[0]
    common = {
        "image_count": len(entries),
        "success_count": len(ok),
        "failed_count": len(entries) - len(ok),
        "image_asset_ids": [e["image_asset_id"] for e in entries],
        "filenames": [e["filename"] for e in entries],
        "texts": [e["ocr"]["text"] if e["status"] != "failed" else "" for e in entries],
    }

    if len(entries) == 1:
        out = {k: v for k, v in first.items() if k != "index"}
        out.update(common)
        out["images"] = [{
            "index": 1, "image_asset_id": first["image_asset_id"], "filename": first["filename"],
            "status": first["status"], "text": first["ocr"]["text"],
            "average_confidence": first["ocr"]["average_confidence"],
        }]
        out["results"] = _results_by_filename(entries)
    else:
        confs = [e["ocr"]["average_confidence"] for e in ok if e["ocr"]["average_confidence"] is not None]
        combined = "\n\n".join(
            f"--- {e['filename']} ---\n{e['ocr']['text']}" for e in ok
        )
        if len(ok) < len(entries):
            status = "partial"
        elif all(e["status"] == "empty" for e in ok):
            status = "empty"
        else:
            status = "success"
        out = {
            "status": status,
            **common,
            "image_asset_id": first["image_asset_id"],
            "filename": None,
            "ocr": {
                "text": combined,
                "language": first["ocr"]["language"],
                "psm": first["ocr"]["psm"],
                "average_confidence": round(sum(confs) / len(confs), 1) if confs else None,
                "orientation": None,
                "regions": [],
                "lines": [],
                "note": "Combined text of all images. Full per-image responses are in `results`, keyed by filename."
            },
            "images": [{
                "index": e["index"], "image_asset_id": e["image_asset_id"], "filename": e["filename"],
                "status": e["status"],
                **({"error": e["error"]} if e["status"] == "failed" else {
                    "text": e["ocr"]["text"], "average_confidence": e["ocr"]["average_confidence"]}),
            } for e in entries],
            "results": _results_by_filename(entries),
        }
        if status == "partial":
            out["message"] = f"{len(entries) - len(ok)} of {len(entries)} images failed; see `results.<filename>.error`"

    return {
        "current_value": out,
        "data": {**(state.get("data") or {}), "tesseract_ocr": out},
    }
# app/nodes/tesseract_ocr.py
# Tesseract OCR node. The image is read from PostgreSQL and processed entirely in memory.

import json
import logging
import re

from app import runtime
from app.database import image_repository
from app.ocr import engine

log = logging.getLogger(__name__)

NAME = "Tesseract OCR"
ASSET_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def asset_id_from(value, depth=0):
    if value is None or depth > 6:
        return None
    if isinstance(value, str):
        s = value.strip()
        if s[:1] in ("{", "["):
            try:
                return asset_id_from(json.loads(s), depth + 1)
            except ValueError:
                return None
        return s if ASSET_ID_RE.match(s) else None
    if isinstance(value, dict):
        for key in ("image_asset_id", "asset_id", "file_id", "id"):
            found = asset_id_from(value.get(key), depth + 1)
            if found:
                return found
        for key in ("image_asset", "image_assets", "metadata"):
            found = asset_id_from(value.get(key), depth + 1)
            if found:
                return found
        return None
    if isinstance(value, (list, tuple)):
        for item in value:
            found = asset_id_from(item, depth + 1)
            if found:
                return found
    return None


def tesseract_ocr_node(state, config):
    cfg = config or {}
    mode = str(cfg.get("config_mode") or "").strip().lower()

    static_id = asset_id_from(cfg.get("image_asset"))
    runtime_id = (
        asset_id_from(state.get("image_input"))                          # Input Value Mapping
        or asset_id_from(state.get("current_value"))                     # connected node value
        or asset_id_from(state.get("image_asset_id"))                    # Start / Playground image
        or asset_id_from(state.get("image_assets"))
        or asset_id_from((state.get("data") or {}).get("start_image_assets"))
    )

    if mode == "static":
        asset_id = static_id
        if not asset_id:
            raise ValueError(f"{NAME}: upload an image in Static mode.")
    elif mode == "dynamic":
        asset_id = runtime_id
        if not asset_id:
            raise ValueError(f"{NAME}: no image reference resolved in Dynamic mode (map a variable, attach an image to Start/Playground, or connect a node).")
    else:
        asset_id = runtime_id or static_id
        if not asset_id:
            raise ValueError(f"{NAME}: no image provided (upload an image, map a variable, or connect a node).")

    try:
        options = engine.normalize_options(cfg)
    except engine.OcrError as exc:
        raise ValueError(f"{NAME}: {exc}")

    try:
        found = runtime.run_async(image_repository.get_image(asset_id), timeout=120)
    except Exception:  # noqa: BLE001
        raise ValueError(f"{NAME}: could not read the image from the database.")
    if not found:
        raise ValueError(f"{NAME}: image asset not found (it may have been deleted).")
    meta, data = found

    try:
        result, png = engine.run(data, options, want_processed_png=options["save_processed_image"])
    except engine.OcrError as exc:
        raise ValueError(f"{NAME}: {exc}")
    except Exception as exc:  # noqa: BLE001
        log.exception("Tesseract OCR node failed")
        raise ValueError(f"{NAME}: OCR failed unexpectedly ({type(exc).__name__}).")
    finally:
        del data

    processed_id = None
    if png:
        try:
            import hashlib
            stem = meta["filename"].rsplit(".", 1)[0] or "image"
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

    out = {
        "status": result["status"],
        "image_asset_id": asset_id,
        "filename": meta["filename"],
        "processed_image_asset_id": processed_id,
        "ocr": result["ocr"],
        "processing": result["processing"],
    }
    if result.get("pixel_analysis"):
        out["pixel_analysis"] = result["pixel_analysis"]
    if result.get("message"):
        out["message"] = result["message"]
    return {
        "current_value": out,
        "data": {**(state.get("data") or {}), "tesseract_ocr": out},
    }

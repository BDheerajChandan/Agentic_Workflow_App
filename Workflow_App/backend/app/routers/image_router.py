# app/routers/image_router.py
# Image upload/serve endpoints (PostgreSQL-backed) + processed-image preview for the OCR node.

import asyncio
import io
import logging
import os
import re
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel

from app.database import image_repository
from app.ocr import engine

log = logging.getLogger(__name__)
router = APIRouter(prefix="/image", tags=["image"])

ASSET_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_IMAGE_BYTES = int(float(os.getenv("IMAGE_MAX_MB", "25")) * 1024 * 1024)
CHUNK = 1024 * 1024
CONTENT_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".bmp": "image/bmp",
    ".tif": "image/tiff", ".tiff": "image/tiff", ".webp": "image/webp",
}
PIL_FORMATS = {
    ".png": {"PNG"}, ".jpg": {"JPEG"}, ".jpeg": {"JPEG"}, ".bmp": {"BMP"},
    ".tif": {"TIFF"}, ".tiff": {"TIFF"}, ".webp": {"WEBP"},
}


def _safe_name(name: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r"[^\w.\- ]+", "_", base).strip(". ")
    return base[:150] or "image"


def _inspect(ext: str, data: bytes) -> tuple[int, int]:
    """Validates the real image content (not just the extension). Returns (width, height)."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt, (w, h) = im.format, im.size
            im.verify()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "The file is not a valid or readable image.")
    if fmt not in PIL_FORMATS[ext]:
        raise HTTPException(400, f"File content does not match its '{ext}' extension.")
    if w < engine.MIN_SIDE or h < engine.MIN_SIDE:
        raise HTTPException(400, f"Image is too small ({w}x{h}).")
    if w * h > engine.MAX_PIXELS:
        raise HTTPException(400, f"Image is too large ({w}x{h}); the limit is {engine.MAX_PIXELS // 1_000_000} megapixels.")
    return w, h


@router.get("/formats")
async def formats():
    return {"extensions": sorted(CONTENT_TYPES), "max_bytes": MAX_IMAGE_BYTES}


@router.post("/upload")
async def upload(file: UploadFile = File(...)):
    name = _safe_name(file.filename)
    ext = Path(name).suffix.lower()
    if ext not in CONTENT_TYPES:
        raise HTTPException(400, f"Unsupported image type '{ext or name}'. Allowed: {', '.join(sorted(CONTENT_TYPES))}.")
    try:
        buf, hasher = bytearray(), image_repository.new_hasher()
        while True:
            chunk = await file.read(CHUNK)
            if not chunk:
                break
            buf += chunk
            hasher.update(chunk)
            if len(buf) > MAX_IMAGE_BYTES:
                raise HTTPException(400, f"Image exceeds the {MAX_IMAGE_BYTES // (1024 * 1024)} MB limit.")
        if not buf:
            raise HTTPException(400, "File is empty.")
        data = bytes(buf)
        width, height = await asyncio.to_thread(_inspect, ext, data)
        record, reused = await image_repository.create_image(
            name, CONTENT_TYPES[ext], ext.lstrip("."), data, hasher.hexdigest(), width, height
        )
        return {**record, "filename": name, "reused": reused}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        log.exception("Image upload failed")
        raise HTTPException(500, "Image upload failed.")
    finally:
        await file.close()


class PreviewRequest(BaseModel):
    asset_id: str
    config: dict = {}
    view: str = "processed"


@router.post("/preview")
async def preview(body: PreviewRequest):
    """Processed copy of a stored image (PNG, in memory). The stored original is never modified."""
    if not ASSET_ID_RE.match(body.asset_id):
        raise HTTPException(404, "Image asset not found.")
    found = await image_repository.get_image(body.asset_id)
    if not found:
        raise HTTPException(404, "Image asset not found.")
    try:
        opts = engine.normalize_options(body.config)
        png = await asyncio.to_thread(engine.preview, found[1], opts, "overlay" if body.view == "overlay" else "processed")
    except engine.OcrError as exc:
        raise HTTPException(400, str(exc))
    except Exception:  # noqa: BLE001
        log.exception("Image preview failed")
        raise HTTPException(500, "Could not generate the processed image preview.")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})

@router.post("/pixel-csv")
async def pixel_csv(body: PreviewRequest):
    """Pixel-box analysis of the oriented image as CSV (in memory)."""
    found = await image_repository.get_image(body.asset_id) if ASSET_ID_RE.match(body.asset_id) else None
    if not found:
        raise HTTPException(404, "Image asset not found.")
    try:
        opts = engine.normalize_options(body.config)
        text = await asyncio.to_thread(engine.pixel_csv, found[1], opts)
    except engine.OcrError as exc:
        raise HTTPException(400, str(exc))
    except Exception:  # noqa: BLE001
        log.exception("Pixel CSV export failed")
        raise HTTPException(500, "Could not export the pixel analysis.")
    return Response(content=("\ufeff" + text).encode("utf-8"), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="pixel_analysis.csv"'})

@router.post("/cleanup")
async def cleanup(older_than_hours: int = 24):
    return {"deleted": await image_repository.cleanup_orphans(max(1, older_than_hours))}


@router.get("/{asset_id}")
async def get_image_meta(asset_id: str):
    meta = await image_repository.get_meta(asset_id) if ASSET_ID_RE.match(asset_id) else None
    if not meta:
        raise HTTPException(404, "Image asset not found.")
    return meta


def _tiff_to_png(data: bytes) -> bytes:
    """Same pixels as the stored TIFF, re-encoded for browser display only (nothing is stored)."""
    with Image.open(io.BytesIO(data)) as im:
        im.seek(0)
        im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
        out = io.BytesIO()
        im.save(out, "PNG")
        return out.getvalue()


@router.get("/{asset_id}/content")
async def get_image_content(asset_id: str, download: bool = False, display: bool = False):
    found = await image_repository.get_image(asset_id) if ASSET_ID_RE.match(asset_id) else None
    if not found:
        raise HTTPException(404, "Image asset not found.")
    meta, data = found
    headers = {"Cache-Control": "private, max-age=3600"}
    if display and not download and meta["file_extension"] in ("tif", "tiff"):
        try:
            return Response(content=await asyncio.to_thread(_tiff_to_png, data), media_type="image/png", headers=headers)
        except Exception:  # noqa: BLE001
            raise HTTPException(415, "This image cannot be displayed in the browser.")
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{meta["filename"]}"'
    return Response(content=data, media_type=meta["content_type"] or "application/octet-stream", headers=headers)


@router.delete("/{asset_id}")
async def delete_image(asset_id: str):
    if not ASSET_ID_RE.match(asset_id):
        raise HTTPException(404, "Image asset not found.")
    status = await image_repository.delete_image(asset_id)
    if status == "in_use":
        raise HTTPException(409, "Image asset is still referenced by a saved workflow.")
    if status == "missing":
        raise HTTPException(404, "Image asset not found.")
    return {"message": "Image asset deleted."}

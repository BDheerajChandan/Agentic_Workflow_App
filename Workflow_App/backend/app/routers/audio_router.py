# app/routers/audio_router.py

import logging
import os
import re
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.database import audio_repository

log = logging.getLogger(__name__)
router = APIRouter(prefix="/audio", tags=["audio"])

ASSET_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_AUDIO_BYTES = int(float(os.getenv("AUDIO_MAX_MB", "100")) * 1024 * 1024)
CHUNK = 1024 * 1024
CONTENT_TYPES = {
    ".mp3": "audio/mpeg", ".mpeg": "audio/mpeg", ".mpga": "audio/mpeg",
    ".wav": "audio/wav", ".m4a": "audio/mp4",
}


def _safe_name(name: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r"[^\w.\- ]+", "_", base).strip(". ")
    return base[:150] or "audio"


def _signature_ok(ext: str, head: bytes) -> bool:
    if ext == ".wav":
        return head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if ext == ".m4a":
        return head[4:8] == b"ftyp"
    # mp3 / mpeg audio: ID3 tag or MPEG frame sync
    return head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)


@router.get("/formats")
async def formats():
    return {"extensions": sorted(CONTENT_TYPES), "max_bytes": MAX_AUDIO_BYTES}


@router.post("/upload")
async def upload(file: UploadFile = File(...)):
    name = _safe_name(file.filename)
    ext = Path(name).suffix.lower()
    if ext not in CONTENT_TYPES:
        raise HTTPException(400, f"Unsupported audio type '{ext or name}'. Allowed: {', '.join(sorted(CONTENT_TYPES))}.")
    try:
        buf, hasher = bytearray(), audio_repository.new_hasher()
        while True:
            chunk = await file.read(CHUNK)
            if not chunk:
                break
            buf += chunk
            hasher.update(chunk)
            if len(buf) > MAX_AUDIO_BYTES:
                raise HTTPException(400, f"Audio exceeds the {MAX_AUDIO_BYTES // (1024 * 1024)} MB limit.")
        if not buf:
            raise HTTPException(400, "File is empty.")
        if not _signature_ok(ext, bytes(buf[:16])):
            raise HTTPException(400, f"File content does not match its '{ext}' extension.")
        record, reused = await audio_repository.create_audio(
            name, CONTENT_TYPES[ext], ext.lstrip("."), buf, hasher.hexdigest()
        )
        return {**record, "filename": name, "reused": reused}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        log.exception("Audio upload failed")
        raise HTTPException(500, "Audio upload failed.")
    finally:
        await file.close()


@router.post("/cleanup")
async def cleanup(older_than_hours: int = 24):
    return {"deleted": await audio_repository.cleanup_orphans(max(1, older_than_hours))}


@router.get("/{asset_id}")
async def get_audio_meta(asset_id: str):
    meta = await audio_repository.get_meta(asset_id) if ASSET_ID_RE.match(asset_id) else None
    if not meta:
        raise HTTPException(404, "Audio asset not found.")
    return meta


@router.delete("/{asset_id}")
async def delete_audio(asset_id: str):
    if not ASSET_ID_RE.match(asset_id):
        raise HTTPException(404, "Audio asset not found.")
    status = await audio_repository.delete_audio(asset_id)
    if status == "in_use":
        raise HTTPException(409, "Audio asset is still referenced by a saved workflow.")
    if status == "missing":
        raise HTTPException(404, "Audio asset not found.")
    return {"message": "Audio asset deleted."}
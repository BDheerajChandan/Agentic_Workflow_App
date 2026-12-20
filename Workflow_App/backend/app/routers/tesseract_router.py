# app/routers/tesseract_router.py
# Installed-language discovery from the real Tesseract executable (`tesseract --list-langs`).

import asyncio
import logging

from fastapi import APIRouter

from app.ocr import engine

log = logging.getLogger(__name__)
router = APIRouter(prefix="/tesseract", tags=["tesseract"])


@router.get("/languages")
async def languages():
    try:
        langs = await asyncio.to_thread(engine.available_languages)
    except engine.OcrError as exc:
        return {"status": "error", "message": str(exc), "languages": []}
    except Exception:  # noqa: BLE001
        log.exception("Tesseract language detection failed")
        return {"status": "error", "message": "Could not detect the installed Tesseract languages.", "languages": []}
    out = {"status": "success", "languages": langs}
    if len(langs) <= 1:
        out["hint"] = (
            "Only one language is installed. Additional languages need their .traineddata files. "
            + engine.INSTALL_HELP
        )
    return out

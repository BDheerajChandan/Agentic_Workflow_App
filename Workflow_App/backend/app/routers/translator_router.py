# app/routers/translator_router.py

import asyncio

from fastapi import APIRouter

from app.nodes.language_translator import language_list

router = APIRouter(prefix="/translator", tags=["translator"])


@router.get("/languages")
async def languages():
    return {"languages": await asyncio.to_thread(language_list)}

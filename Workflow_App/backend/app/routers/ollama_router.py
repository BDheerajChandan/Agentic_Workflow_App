# app/routers/ollama_router.py

from __future__ import annotations

import asyncio

from fastapi import APIRouter

from app.ollama_client import list_models

router = APIRouter(prefix="/ollama", tags=["ollama"])


@router.get("/models")
@router.post("/models")
async def ollama_models(engine: str = "server"):
    """engine=server -> `ollama list` / HTTP API | engine=local -> `ollama` python package."""
    return await asyncio.to_thread(list_models, engine)
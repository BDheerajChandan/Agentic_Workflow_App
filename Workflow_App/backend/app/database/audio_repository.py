# app/database/audio_repository.py
# Audio binaries live in PostgreSQL (BYTEA). Nothing is written to the filesystem.

import hashlib
import uuid

from app.database.connection import get_pool


async def ensure_tables() -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS audio_assets (
                asset_id       TEXT PRIMARY KEY,
                filename       TEXT NOT NULL,
                content_type   TEXT,
                file_extension TEXT NOT NULL,
                file_size      BIGINT NOT NULL,
                sha256         TEXT NOT NULL UNIQUE,
                audio_data     BYTEA NOT NULL,
                created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
        """)


def _public(row) -> dict:
    return {
        "asset_id": row["asset_id"],
        "filename": row["filename"],
        "content_type": row["content_type"],
        "file_extension": row["file_extension"],
        "size_bytes": row["file_size"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
    }


async def create_audio(filename, content_type, extension, data, digest) -> tuple[dict, bool]:
    """Returns (public_record, reused). Identical content (sha256) is stored once."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT asset_id, filename, content_type, file_extension, file_size, created_at "
            "FROM audio_assets WHERE sha256=$1", digest,
        )
        if row:
            return _public(row), True
        row = await conn.fetchrow(
            """
            INSERT INTO audio_assets
                (asset_id, filename, content_type, file_extension, file_size, sha256, audio_data)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (sha256) DO UPDATE SET updated_at = NOW()
            RETURNING asset_id, filename, content_type, file_extension, file_size, created_at
            """,
            uuid.uuid4().hex, filename, content_type, extension, len(data), digest, data,
        )
    return _public(row), False


async def get_meta(asset_id: str) -> dict | None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT asset_id, filename, content_type, file_extension, file_size, created_at "
            "FROM audio_assets WHERE asset_id=$1", asset_id,
        )
    return _public(row) if row else None


async def get_audio(asset_id: str):
    """Returns (meta, bytes) or None. Bytes never leave the backend."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT asset_id, filename, content_type, file_extension, file_size, created_at, audio_data "
            "FROM audio_assets WHERE asset_id=$1", asset_id,
        )
    return (_public(row), bytes(row["audio_data"])) if row else None


async def is_referenced(asset_id: str) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return bool(await conn.fetchval(
            "SELECT 1 FROM flows WHERE nodes::text LIKE '%' || $1 || '%' LIMIT 1", asset_id
        ))


async def delete_audio(asset_id: str) -> str:
    """'deleted' | 'missing' | 'in_use'"""
    if await is_referenced(asset_id):
        return "in_use"
    pool = await get_pool()
    async with pool.acquire() as conn:
        res = await conn.execute("DELETE FROM audio_assets WHERE asset_id=$1", asset_id)
    return "deleted" if res.endswith("1") else "missing"


async def cleanup_orphans(older_than_hours: int = 24) -> int:
    pool = await get_pool()
    async with pool.acquire() as conn:
        res = await conn.execute(
            """
            DELETE FROM audio_assets a
            WHERE a.created_at < NOW() - make_interval(hours => $1)
              AND NOT EXISTS (SELECT 1 FROM flows f WHERE f.nodes::text LIKE '%' || a.asset_id || '%')
            """,
            older_than_hours,
        )
    return int(res.split()[-1])


def new_hasher():
    return hashlib.sha256()
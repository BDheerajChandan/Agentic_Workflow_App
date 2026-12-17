# app/database/file_repository.py

import uuid

from app.database.connection import get_pool
from app.files.refs import normalize_refs
from app.files.registry import STORAGE_DIR, FileError

_COLS = (
    "file_id, original_name, storage_key, file_type, mime_type, size_bytes, status, error, "
    "flow_id, bot_id, session_id, created_at, processed_at"
)


async def _pool():
    return await get_pool()


async def ensure_tables() -> None:
    pool = await _pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS uploaded_files (
                file_id       TEXT PRIMARY KEY,
                original_name TEXT NOT NULL,
                storage_key   TEXT NOT NULL UNIQUE,
                file_type     TEXT NOT NULL,
                mime_type     TEXT,
                size_bytes    BIGINT NOT NULL DEFAULT 0,
                status        TEXT NOT NULL DEFAULT 'uploaded',
                error         TEXT,
                flow_id       INTEGER,
                bot_id        TEXT,
                session_id    TEXT,
                created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                processed_at  TIMESTAMPTZ
            );
        """)
        await conn.execute("ALTER TABLE uploaded_files ADD COLUMN IF NOT EXISTS file_data BYTEA;")
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_uploaded_files_session ON uploaded_files(session_id);"
        )
        await conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_uploaded_files_flow ON uploaded_files(flow_id);"
        )


def _public(row) -> dict:
    return {
        "file_id": row["file_id"],
        "file_name": row["original_name"],
        "file_type": row["file_type"],
        "mime_type": row["mime_type"],
        "size_bytes": row["size_bytes"],
        "status": row["status"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
    }


async def create_file(
    original_name, storage_key, file_type, mime_type, size_bytes, data,
    flow_id=None, bot_id=None, session_id=None,
) -> dict:
    pool = await _pool()
    file_id = uuid.uuid4().hex
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"""
            INSERT INTO uploaded_files
                (file_id, original_name, storage_key, file_type, mime_type, size_bytes,
                 flow_id, bot_id, session_id, file_data)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
            RETURNING {_COLS}
            """,
            file_id, original_name, storage_key, file_type, mime_type, size_bytes,
            flow_id, bot_id, session_id, data,
        )
    return _public(row)


async def get_file_internal(file_id: str) -> dict | None:
    """Metadata incl. storage_key (no binary). Never return this to API clients."""
    pool = await _pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(f"SELECT {_COLS} FROM uploaded_files WHERE file_id=$1", file_id)
    return dict(row) if row else None


async def get_file_data(file_id: str):
    """(record, bytes|None). Bytes come from PostgreSQL; legacy rows fall back to the old file_store blob."""
    pool = await _pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(f"SELECT {_COLS}, file_data FROM uploaded_files WHERE file_id=$1", file_id)
    if not row:
        return None, None
    rec = {k: row[k] for k in row.keys() if k != "file_data"}
    if row["file_data"] is not None:
        return rec, bytes(row["file_data"])
    legacy = STORAGE_DIR / row["storage_key"]
    return rec, (legacy.read_bytes() if legacy.is_file() else None)


async def get_file(file_id: str) -> dict | None:
    row = await get_file_internal(file_id)
    return _public(row) if row else None


async def resolve_public(raw) -> list[dict]:
    ids = normalize_refs(raw)
    if not ids:
        return []
    pool = await _pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {_COLS} FROM uploaded_files WHERE file_id = ANY($1::text[])", ids
        )
    by_id = {r["file_id"]: r for r in rows}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise FileError(f"Unknown file reference: {missing[0]}")
    return [_public(by_id[i]) for i in ids]


async def set_status(file_id: str, status: str, error: str | None = None) -> None:
    pool = await _pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE uploaded_files SET status=$1, error=$2, processed_at=NOW() WHERE file_id=$3",
            status, error, file_id,
        )


async def delete_file(file_id: str) -> str | None:
    pool = await _pool()
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "DELETE FROM uploaded_files WHERE file_id=$1 RETURNING storage_key", file_id
        )
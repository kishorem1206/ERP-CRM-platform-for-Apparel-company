"""Per-company limit on files kept in the database.

Attachments and style pictures are stored in Postgres (STORAGE_BACKEND=db),
which every company shares, so one company must not be able to fill it for
everyone. COMPANY_STORAGE_LIMIT_MB caps each company's total; 0 turns the
limit off.
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings


async def used_bytes(db: AsyncSession, company_id) -> int:
    return int((await db.execute(text("""
        SELECT coalesce((SELECT sum(octet_length(data)) FROM file_attachments WHERE company_id = :c), 0)
             + coalesce((SELECT sum(octet_length(data)) FROM style_images WHERE company_id = :c), 0)
    """), {"c": company_id})).scalar() or 0)


async def ensure_room(db: AsyncSession, company_id, incoming: int) -> None:
    """413 when storing `incoming` more bytes would pass the company's limit."""
    limit_mb = settings.COMPANY_STORAGE_LIMIT_MB
    if limit_mb <= 0:
        return
    used = await used_bytes(db, company_id)
    if used + incoming > limit_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail={
            "code": "STORAGE_LIMIT",
            "message": f"Your company has used {used / 1048576:.0f} MB of its {limit_mb} MB file storage. "
                       "Remove old files or ask the platform owner for more space.",
        })

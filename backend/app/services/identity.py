"""Who is signed in, and are they still allowed in.

Every authenticated request, login, 2FA verify, refresh and the notifications
WebSocket go through load_active_identity(): the user must exist and be
active, must belong to the company named in the token, and that company must
be active. A deactivated user or a suspended company is refused at once,
not when their 15-minute access token expires.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.company import Company
from app.models.user import RefreshToken, User

COMPANY_ACTIVE = "active"
COMPANY_SUSPENDED = "suspended"


@dataclass(frozen=True)
class Identity:
    user_id: uuid.UUID
    company_id: uuid.UUID
    email: str
    company_name: str
    company_status: str
    must_change_password: bool = False


async def load_identity(db: AsyncSession, user_id) -> Identity | None:
    """The user and their company, whatever their status (None if no such user)."""
    try:
        uid = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
    except (ValueError, TypeError):
        return None
    row = (await db.execute(
        select(User.id, User.company_id, User.email, User.is_active, User.must_change_password,
               Company.name, Company.status)
        .join(Company, Company.id == User.company_id)
        .where(User.id == uid)
    )).first()
    if row is None or not row.is_active:
        return None
    return Identity(row.id, row.company_id, row.email, row.name, row.status, bool(row.must_change_password))


async def load_active_identity(db: AsyncSession, user_id, company_id=None) -> Identity | None:
    """The identity if the user is active, matches company_id (when given) and
    the company is active; otherwise None."""
    ident = await load_identity(db, user_id)
    if ident is None or ident.company_status != COMPANY_ACTIVE:
        return None
    if company_id is not None and str(ident.company_id) != str(company_id):
        return None
    return ident


async def revoke_all_refresh_tokens(db: AsyncSession, user_id, *, except_hash: str | None = None) -> None:
    """Sign the user out of every session (optionally keeping one)."""
    q = update(RefreshToken).where(
        RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
    )
    if except_hash:
        q = q.where(RefreshToken.token_hash != except_hash)
    await db.execute(q.values(revoked_at=datetime.now(timezone.utc)))

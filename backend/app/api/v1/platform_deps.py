"""Who may use /api/v1/platform/*: only a signed-in, active Platform Admin
with a live (not logged-out, not expired) session. Company tokens are refused."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import bind_request_owner
from app.core.security import decode_token
from app.db.session import get_db
from app.models.platform import PlatformAdmin, PlatformSession

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentPlatformAdmin:
    admin_id: UUID
    session_id: UUID
    email: str
    full_name: str | None


def _refused() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "UNAUTHORIZED", "message": "Platform sign-in required"},
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_platform_admin(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CurrentPlatformAdmin:
    payload = decode_token(credentials.credentials) if credentials else None
    if not payload or payload.get("type") != "platform":
        raise _refused()
    try:
        admin_id, session_id = UUID(payload["sub"]), UUID(payload["sid"])
    except (KeyError, ValueError, TypeError):
        raise _refused()
    row = (await db.execute(
        select(PlatformAdmin.email, PlatformAdmin.full_name)
        .join(PlatformSession, PlatformSession.admin_id == PlatformAdmin.id)
        .where(
            PlatformSession.id == session_id,
            PlatformAdmin.id == admin_id,
            PlatformAdmin.is_active.is_(True),
            PlatformSession.revoked_at.is_(None),
            PlatformSession.expires_at > datetime.now(timezone.utc),
        )
    )).first()
    if row is None:
        raise _refused()
    bind_request_owner(platform_admin_id=admin_id)
    return CurrentPlatformAdmin(admin_id, session_id, row.email, row.full_name)


PlatformAdminUser = Annotated[CurrentPlatformAdmin, Depends(get_platform_admin)]

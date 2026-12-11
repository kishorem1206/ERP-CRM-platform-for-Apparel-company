from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_token
from app.db.session import get_db
from app.services.identity import Identity, load_active_identity

bearer_scheme = HTTPBearer()


class CurrentUser:
    def __init__(self, user_id: UUID, company_id: UUID, permissions: list[str], email: str | None = None):
        self.user_id = user_id
        self.company_id = company_id
        self.permissions = permissions
        self.email = email

    def require(self, permission: str) -> None:
        if permission not in self.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "FORBIDDEN", "message": f"Permission required: {permission}"},
            )

    def has_permission(self, permission: str) -> bool:
        """Boolean check for conditional field-level redaction (e.g. Stock
        Value admin-only visibility) - never a substitute for require()'s
        hard endpoint-level block."""
        return permission in self.permissions


def _unauthorized(message: str = "Invalid or expired token") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "UNAUTHORIZED", "message": message},
        headers={"WWW-Authenticate": "Bearer"},
    )


async def active_identity_for(request: Request | None, db: AsyncSession, payload: dict) -> Identity | None:
    """Check the token's user and company are still active (one query per
    request: the result is kept on request.state for later dependencies)."""
    sub, company_id = payload.get("sub"), payload.get("company_id")
    if not sub or not company_id:
        return None
    if request is not None:
        cached = getattr(request.state, "identity", None)
        if cached is not None and str(cached.user_id) == sub and str(cached.company_id) == company_id:
            return cached
    ident = await load_active_identity(db, sub, company_id)
    if request is not None and ident is not None:
        request.state.identity = ident
    return ident


# While a user must replace a temporary password, only these stay open.
PASSWORD_CHANGE_OPEN = {"/api/v1/auth/me", "/api/v1/auth/change-password", "/api/v1/auth/logout"}


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> CurrentUser:
    payload = decode_token(credentials.credentials)
    if not payload or payload.get("type") != "access":
        raise _unauthorized()

    ident = await active_identity_for(request, db, payload)
    if ident is None:
        raise _unauthorized("Session ended. Please sign in again.")
    if ident.must_change_password and request.url.path not in PASSWORD_CHANGE_OPEN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "PASSWORD_CHANGE_REQUIRED", "message": "Please set your own password to continue."},
        )

    return CurrentUser(
        user_id=ident.user_id,
        company_id=ident.company_id,
        permissions=payload.get("permissions", []),
        email=ident.email,
    )


DBSession = Annotated[AsyncSession, Depends(get_db)]
AuthUser = Annotated[CurrentUser, Depends(get_current_user)]

"""Platform Admin API (/api/v1/platform/*), for the Platform Owner only.

Uses its own login and token type ("platform"); company tokens are refused
here, and platform tokens are refused by every company endpoint.
"""
import uuid
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request

import segno
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select, update

from app.api.v1.deps import DBSession
from app.api.v1.endpoints.auth import LOCKED_MESSAGE, MAX_PASSWORD, TOO_MANY_WRONG, _spend_password_check
from app.api.v1.platform_deps import PlatformAdminUser
from app.core.config import settings
from app.core.security import (
    failure_count,
    hash_password,
    record_failure,
    PENDING_2FA_MAX_FAILURES,
    check_rate_limit,
    clear_pending_2fa,
    create_platform_token,
    generate_totp_secret,
    get_pending_2fa,
    get_totp_provisioning_uri,
    normalize_email,
    record_failed_2fa,
    store_pending_2fa,
    verify_password,
    verify_totp,
)
from app.models.platform import PlatformAdmin, PlatformSession
from app.schemas.base import ApiResponse
from app.schemas.company_details import CompanyDetails
from app.services.identity import COMPANY_ACTIVE, COMPANY_SUSPENDED
from app.services.platform import PlatformError, PlatformService, audit

router = APIRouter(prefix="/platform")

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
_2FA_PREFIX = "platform-"  # keeps platform 2FA sessions apart from company ones


def _invalid() -> HTTPException:
    return HTTPException(status_code=401, detail={"code": "UNAUTHORIZED", "message": "Invalid credentials"})


def _raise(e: PlatformError):
    raise HTTPException(status_code=e.status, detail={"code": e.code, "message": e.message})


# ─── Auth ────────────────────────────────────────────────────────────────────

class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(max_length=MAX_PASSWORD)


class Verify2FABody(BaseModel):
    session_id: str
    code: str


class CodeBody(BaseModel):
    code: str


class PasswordBody(BaseModel):
    password: str = Field(max_length=MAX_PASSWORD)


class Disable2FABody(BaseModel):
    password: str = Field(max_length=MAX_PASSWORD)
    code: str = Field(pattern=r"^\d{6}$")


class ChangePasswordBody(BaseModel):
    current_password: str = Field(max_length=MAX_PASSWORD)
    new_password: str = Field(min_length=12, max_length=MAX_PASSWORD)


async def _confirm_password(admin: PlatformAdmin, password: str) -> None:
    """Re-check the Platform Owner's password before a sensitive change. Wrong ones are
    limited (5 in 15 minutes → 429), so an open session can't be used to guess it."""
    key = f"platform-password:{admin.id}"
    if await failure_count(key) >= MAX_FAILED_ATTEMPTS:
        raise HTTPException(status_code=429, detail=TOO_MANY_WRONG)
    if not verify_password(password, admin.hashed_password):
        if await record_failure(key, LOCKOUT_MINUTES * 60) >= MAX_FAILED_ATTEMPTS:
            raise HTTPException(status_code=429, detail=TOO_MANY_WRONG)
        raise HTTPException(status_code=400, detail="Current password is incorrect.")


async def _start_session(db, admin: PlatformAdmin) -> dict:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=settings.PLATFORM_SESSION_HOURS)
    sess = PlatformSession(id=uuid.uuid4(), admin_id=admin.id, expires_at=expires, created_at=now)
    db.add(sess)
    admin.failed_login_count = 0
    admin.locked_until = None
    admin.last_login_at = now
    await audit(db, admin.id, "platform.login")
    await db.commit()
    return {"access_token": create_platform_token(admin.id, sess.id, expires), "token_type": "bearer",
            "expires_at": expires.isoformat()}


@router.post("/auth/login")
async def platform_login(body: LoginBody, request: Request, db: DBSession):
    ip = request.client.host if request.client else "anon"
    if not await check_rate_limit(f"platform-login:{ip}", limit=10, window=60):
        raise HTTPException(status_code=429, detail="Too many login attempts. Wait 1 minute.")
    admin = (await db.execute(
        select(PlatformAdmin).where(func.lower(PlatformAdmin.email) == normalize_email(body.email))
    )).scalar_one_or_none()
    if not admin or not admin.is_active:
        _spend_password_check(body.password)  # an unknown email takes as long as a known one
        raise _invalid()
    now = datetime.now(timezone.utc)
    if admin.locked_until and admin.locked_until > now:
        raise HTTPException(status_code=401, detail={"code": "ACCOUNT_LOCKED", "message": LOCKED_MESSAGE})
    if not verify_password(body.password, admin.hashed_password):
        # A lock that has run out starts the count again.
        expired = bool(admin.locked_until and admin.locked_until <= now)
        admin.failed_login_count = (0 if expired else (admin.failed_login_count or 0)) + 1
        if expired:
            admin.locked_until = None
        if admin.failed_login_count >= MAX_FAILED_ATTEMPTS:
            admin.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
        await db.commit()
        if admin.failed_login_count >= MAX_FAILED_ATTEMPTS:
            raise HTTPException(status_code=401, detail={"code": "ACCOUNT_LOCKED", "message": LOCKED_MESSAGE})
        raise _invalid()
    if admin.totp_enabled and admin.totp_secret:
        session_id = _2FA_PREFIX + str(uuid.uuid4())
        await store_pending_2fa(session_id, str(admin.id))
        return ApiResponse(success=True, data={"requires_2fa": True, "session_id": session_id})
    return ApiResponse(success=True, data=await _start_session(db, admin))


@router.post("/auth/login/verify-2fa")
async def platform_verify_2fa(body: Verify2FABody, db: DBSession):
    if not body.session_id.startswith(_2FA_PREFIX):
        raise HTTPException(status_code=401, detail="2FA session expired. Please sign in again.")
    admin_id = await get_pending_2fa(body.session_id)
    if not admin_id:
        raise HTTPException(status_code=401, detail="2FA session expired. Please sign in again.")
    admin = (await db.execute(select(PlatformAdmin).where(PlatformAdmin.id == UUID(admin_id)))).scalar_one_or_none()
    if not admin or not admin.is_active or not admin.totp_secret:
        raise _invalid()
    if not verify_totp(admin.totp_secret, body.code):
        if await record_failed_2fa(body.session_id) >= PENDING_2FA_MAX_FAILURES:
            await clear_pending_2fa(body.session_id)
            raise HTTPException(status_code=401, detail="Too many incorrect codes. Please sign in again.")
        raise HTTPException(status_code=401, detail="Invalid 2FA code.")
    await clear_pending_2fa(body.session_id)
    return ApiResponse(success=True, data=await _start_session(db, admin))


@router.post("/auth/logout")
async def platform_logout(me: PlatformAdminUser, db: DBSession):
    await db.execute(update(PlatformSession).where(PlatformSession.id == me.session_id)
                     .values(revoked_at=datetime.now(timezone.utc)))
    await db.commit()
    return ApiResponse(success=True, message="Signed out")


@router.get("/auth/me")
async def platform_me(me: PlatformAdminUser, db: DBSession):
    totp = (await db.execute(select(PlatformAdmin.totp_enabled).where(PlatformAdmin.id == me.admin_id))).scalar()
    return ApiResponse(success=True, data={"email": me.email, "full_name": me.full_name, "totp_enabled": bool(totp)})


@router.post("/auth/change-password")
async def platform_change_password(body: ChangePasswordBody, me: PlatformAdminUser, db: DBSession):
    """The Platform Owner's own password. Every other platform session is signed out."""
    admin = (await db.execute(select(PlatformAdmin).where(PlatformAdmin.id == me.admin_id))).scalar_one()
    await _confirm_password(admin, body.current_password)
    if verify_password(body.new_password, admin.hashed_password):
        raise HTTPException(status_code=400, detail="Choose a password different from the current one.")
    now = datetime.now(timezone.utc)
    admin.hashed_password = hash_password(body.new_password)
    admin.updated_at = now
    await db.execute(update(PlatformSession).where(
        PlatformSession.admin_id == admin.id, PlatformSession.id != me.session_id, PlatformSession.revoked_at.is_(None),
    ).values(revoked_at=now))
    await audit(db, admin.id, "platform.password_changed")
    await db.commit()
    return ApiResponse(success=True, message="Password changed. Other sessions have been signed out.")


@router.post("/auth/2fa/setup")
async def platform_2fa_setup(body: PasswordBody, me: PlatformAdminUser, db: DBSession):
    admin = (await db.execute(select(PlatformAdmin).where(PlatformAdmin.id == me.admin_id))).scalar_one()
    await _confirm_password(admin, body.password)
    if admin.totp_enabled:
        raise HTTPException(status_code=400, detail="2FA is already enabled.")
    admin.totp_secret = generate_totp_secret()
    await db.commit()
    return ApiResponse(success=True, data={
        "secret": admin.totp_secret,
        "uri": get_totp_provisioning_uri(admin.totp_secret, f"platform:{admin.email}"),
        # Drawn here: the secret never goes to an outside service.
        "qr": segno.make(get_totp_provisioning_uri(admin.totp_secret, f"platform:{admin.email}"), error="m")
              .svg_data_uri(scale=5, border=2),
    })


@router.post("/auth/2fa/enable")
async def platform_2fa_enable(body: CodeBody, me: PlatformAdminUser, db: DBSession):
    admin = (await db.execute(select(PlatformAdmin).where(PlatformAdmin.id == me.admin_id))).scalar_one()
    if not admin.totp_secret or not verify_totp(admin.totp_secret, body.code):
        raise HTTPException(status_code=400, detail="Invalid code.")
    admin.totp_enabled = True
    await audit(db, admin.id, "platform.2fa_enabled")
    await db.commit()
    return ApiResponse(success=True, message="2FA enabled.")


@router.post("/auth/2fa/disable")
async def platform_2fa_disable(body: Disable2FABody, me: PlatformAdminUser, db: DBSession):
    admin = (await db.execute(select(PlatformAdmin).where(PlatformAdmin.id == me.admin_id))).scalar_one()
    await _confirm_password(admin, body.password)
    if not admin.totp_enabled or not admin.totp_secret:
        raise HTTPException(status_code=400, detail="2FA is not turned on.")
    if not verify_totp(admin.totp_secret, body.code):
        raise HTTPException(status_code=400, detail="That code is wrong. Use the current code from your authenticator app.")
    admin.totp_enabled = False
    admin.totp_secret = None
    await audit(db, admin.id, "platform.2fa_disabled")
    await db.commit()
    return ApiResponse(success=True, message="2FA disabled.")


# ─── Companies ───────────────────────────────────────────────────────────────

# Shared with the company's own Company Settings (admin): one set of rules.
CompanyFields = CompanyDetails


class CompanyCreate(CompanyFields):
    name: str = Field(max_length=200)
    admin_email: EmailStr
    admin_full_name: str | None = Field(None, max_length=200)


@router.get("/companies")
async def list_companies(me: PlatformAdminUser, db: DBSession,
                         search: str | None = Query(None), status: str | None = Query(None)):
    if status and status not in (COMPANY_ACTIVE, COMPANY_SUSPENDED):
        raise HTTPException(status_code=422, detail={"code": "VALIDATION", "message": "Unknown status"})
    return ApiResponse(success=True, data=await PlatformService(db).list_companies(search, status))


@router.post("/companies", status_code=201)
async def create_company(body: CompanyCreate, me: PlatformAdminUser, db: DBSession):
    try:
        company, password = await PlatformService(db).create_company(
            body.model_dump(exclude={"admin_email", "admin_full_name"}), body.admin_email, body.admin_full_name,
            me.admin_id)
    except PlatformError as e:
        await db.rollback()
        _raise(e)
    await db.commit()
    # The temporary password is returned this once and stored only as a hash.
    return ApiResponse(success=True, data={"company": company, "admin_email": normalize_email(body.admin_email),
                                           "temporary_password": password}, message="Company created")


@router.get("/companies/{company_id}")
async def get_company(company_id: UUID, me: PlatformAdminUser, db: DBSession):
    try:
        return ApiResponse(success=True, data=await PlatformService(db).get_company(company_id))
    except PlatformError as e:
        _raise(e)


@router.patch("/companies/{company_id}")
async def update_company(company_id: UUID, body: CompanyFields, me: PlatformAdminUser, db: DBSession):
    try:
        data = await PlatformService(db).update_company(company_id, body.model_dump(exclude_unset=True), me.admin_id)
    except PlatformError as e:
        await db.rollback()
        _raise(e)
    await db.commit()
    return ApiResponse(success=True, data=data)


@router.post("/companies/{company_id}/initialize")
async def apply_starter_setup(company_id: UUID, me: PlatformAdminUser, db: DBSession):
    try:
        added = await PlatformService(db).apply_starter_setup(company_id, me.admin_id)
    except PlatformError as e:
        await db.rollback()
        _raise(e)
    await db.commit()
    total = sum(added.values())
    return ApiResponse(success=True, data={"added": added, "total_added": total},
                       message="Starter setup already complete" if total == 0 else f"Added {total} missing setup rows")


@router.post("/companies/{company_id}/users/{user_id}/temporary-password")
async def issue_temporary_password(company_id: UUID, user_id: UUID, me: PlatformAdminUser, db: DBSession):
    """A new temporary password for a company user who can't sign in (shown once)."""
    try:
        password = await PlatformService(db).issue_temporary_password(company_id, user_id, me.admin_id)
        data = await PlatformService(db).get_company(company_id)
    except PlatformError as e:
        await db.rollback()
        _raise(e)
    await db.commit()
    return ApiResponse(success=True, data={"company": data, "temporary_password": password},
                       message="New temporary password issued")


@router.post("/companies/{company_id}/users/{user_id}/turn-off-2fa")
async def turn_off_user_2fa(company_id: UUID, user_id: UUID, me: PlatformAdminUser, db: DBSession):
    try:
        data = await PlatformService(db).turn_off_2fa(company_id, user_id, me.admin_id)
    except PlatformError as e:
        await db.rollback()
        _raise(e)
    await db.commit()
    return ApiResponse(success=True, data=data, message="2FA turned off")


@router.post("/companies/{company_id}/suspend")
async def suspend_company(company_id: UUID, me: PlatformAdminUser, db: DBSession):
    try:
        data = await PlatformService(db).set_status(company_id, COMPANY_SUSPENDED, me.admin_id)
    except PlatformError as e:
        _raise(e)
    await db.commit()
    return ApiResponse(success=True, data=data, message="Company suspended")


@router.post("/companies/{company_id}/activate")
async def activate_company(company_id: UUID, me: PlatformAdminUser, db: DBSession):
    try:
        data = await PlatformService(db).set_status(company_id, COMPANY_ACTIVE, me.admin_id)
    except PlatformError as e:
        _raise(e)
    await db.commit()
    return ApiResponse(success=True, data=data, message="Company activated")

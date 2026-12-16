import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pyotp
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

OTP_TTL = 600        # 10 minutes
TOTP_ISSUER = "Apparel ERP"


def normalize_email(email: str) -> str:
    """One email = one login across the platform, whatever its case or spacing."""
    return (email or "").strip().lower()


def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(payload: dict) -> str:
    data = payload.copy()
    data["exp"] = datetime.now(timezone.utc) + timedelta(
        minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES
    )
    data["type"] = "access"
    return jwt.encode(data, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(user_id: UUID) -> str:
    data = {
        "sub": str(user_id),
        "type": "refresh",
        # jti makes each token unique, so two refreshes in the same second
        # cannot produce identical tokens (which violate refresh_tokens.token_hash).
        "jti": str(uuid.uuid4()),
        "exp": datetime.now(timezone.utc) + timedelta(
            days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS
        ),
    }
    return jwt.encode(data, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> dict | None:
    try:
        return jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
    except JWTError:
        return None


# ─── TOTP (2FA) ───────────────────────────────────────────────────────────────

def generate_totp_secret() -> str:
    return pyotp.random_base32()


def get_totp_provisioning_uri(secret: str, email: str) -> str:
    totp = pyotp.TOTP(secret)
    return totp.provisioning_uri(name=email, issuer_name=TOTP_ISSUER)


def verify_totp(secret: str, code: str) -> bool:
    totp = pyotp.TOTP(secret)
    return totp.verify(code, valid_window=1)


# ─── Password-reset OTP (Redis-backed) ───────────────────────────────────────

OTP_MAX_FAILURES = 5  # wrong codes for one email before its code is void


def generate_otp() -> str:
    """A 6-digit reset code from a secure random source."""
    return f"{secrets.randbelow(1_000_000):06d}"


async def store_otp(email: str, otp: str) -> None:
    import redis.asyncio as aioredis
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await r.setex(f"erp:otp:{email.lower()}", OTP_TTL, otp)
        await r.delete(f"erp:otp-fail:{email.lower()}")
    finally:
        await r.aclose()


async def verify_and_consume_otp(email: str, code: str) -> bool:
    import redis.asyncio as aioredis
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        key, fails = f"erp:otp:{email.lower()}", f"erp:otp-fail:{email.lower()}"
        stored = await r.get(key)
        if not stored:
            return False
        if hmac.compare_digest(stored, code or ""):
            await r.delete(key, fails)
            return True
        # Too many wrong codes: this code is void and a new one must be requested.
        count = await r.incr(fails)
        if count == 1:
            await r.expire(fails, OTP_TTL)
        if count >= OTP_MAX_FAILURES:
            await r.delete(key, fails)
        return False
    finally:
        await r.aclose()


# ─── Rate-limit helper (Redis sliding-window) ────────────────────────────────

async def check_rate_limit(key: str, limit: int, window: int) -> bool:
    """Returns True if the request is allowed, False if rate-limited."""
    import redis.asyncio as aioredis
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        count = await r.incr(f"erp:rl:{key}")
        if count == 1:
            await r.expire(f"erp:rl:{key}", window)
        return count <= limit
    finally:
        await r.aclose()


async def failure_count(key: str) -> int:
    """How many failures are recorded under `key` (see record_failure)."""
    import redis.asyncio as aioredis
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        return int(await r.get(f"erp:fail:{key}") or 0)
    finally:
        await r.aclose()


async def record_failure(key: str, window: int) -> int:
    """Count one failure under `key`; the count lasts `window` seconds from the first."""
    import redis.asyncio as aioredis
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        n = await r.incr(f"erp:fail:{key}")
        if n == 1:
            await r.expire(f"erp:fail:{key}", window)
        return n
    finally:
        await r.aclose()


# ─── 2FA pending-session (Redis) ─────────────────────────────────────────────

async def store_pending_2fa(session_id: str, user_id: str) -> None:
    import redis.asyncio as aioredis
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await r.setex(f"erp:2fa:{session_id}", 300, user_id)  # 5 min
    finally:
        await r.aclose()


async def consume_pending_2fa(session_id: str) -> str | None:
    import redis.asyncio as aioredis
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        user_id = await r.get(f"erp:2fa:{session_id}")
        if user_id:
            await r.delete(f"erp:2fa:{session_id}")
        return user_id
    finally:
        await r.aclose()


PENDING_2FA_MAX_FAILURES = 5


async def get_pending_2fa(session_id: str) -> str | None:
    """Look up the user for a 2FA session without consuming it, so a wrong code can be retried."""
    import redis.asyncio as aioredis
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        return await r.get(f"erp:2fa:{session_id}")
    finally:
        await r.aclose()


async def record_failed_2fa(session_id: str) -> int:
    """Count a wrong code against the session; returns the failure count so far."""
    import redis.asyncio as aioredis
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        key = f"erp:2fa:{session_id}:fails"
        count = await r.incr(key)
        await r.expire(key, 300)
        return count
    finally:
        await r.aclose()


async def clear_pending_2fa(session_id: str) -> None:
    """Remove a 2FA session after success, or after too many wrong codes."""
    import redis.asyncio as aioredis
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await r.delete(f"erp:2fa:{session_id}", f"erp:2fa:{session_id}:fails")
    finally:
        await r.aclose()


# ─── Platform Owner tokens ───────────────────────────────────────────────────
# A different token type from company users ("access"), so neither side's
# token is ever accepted by the other side's endpoints.

def create_platform_token(admin_id, session_id, expires_at: datetime) -> str:
    data = {"sub": str(admin_id), "sid": str(session_id), "type": "platform", "exp": expires_at}
    return jwt.encode(data, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)

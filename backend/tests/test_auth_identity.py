"""Sign-in identity: one email = one login, and a switched-off company or user
is locked out at once.

Two companies (A and B) and their users are created inside one outer
transaction that is rolled back, so nothing is left behind. Requests go
through the real app (httpx ASGI transport); each test uses its own client
address so the login rate limit never trips.

Run one test at a time: python -m pytest tests/test_auth_identity.py::<test> -q
"""
import asyncio
import random
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.notifications import ws_identity
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.db.session import engine, get_db
from app.main import app
from app.models.user import RefreshToken

API = "/api/v1"
PASSWORD = "Phase2-pass-123"


async def _world(conn):
    db = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
    perms = [r[0] for r in (await db.execute(text("SELECT code FROM permissions"))).all()]
    pwd = hash_password(PASSWORD)
    tag = uuid4().hex[:8]
    w = SimpleNamespace(db=db, perms=perms, tag=tag)
    for key in ("a", "b"):
        cid = uuid4()
        await db.execute(text("INSERT INTO companies (id, name, currency, created_at, updated_at) "
                              "VALUES (:i, :n, 'INR', now(), now())"), {"i": cid, "n": f"Identity Test {key.upper()}"})
        setattr(w, f"{key}_company", cid)
        for who in ("admin", "member"):
            uid = uuid4()
            email = f"{who}-{key}-{tag}@apparel-erp-test.com"
            await db.execute(text(
                "INSERT INTO users (id, company_id, email, hashed_password, is_active, is_owner, created_at, updated_at) "
                "VALUES (:i, :c, :e, :p, true, :o, now(), now())"),
                {"i": uid, "c": cid, "e": email, "p": pwd, "o": who == "admin"})
            setattr(w, f"{key}_{who}", uid)
            setattr(w, f"{key}_{who}_email", email)
    await db.commit()  # releases the savepoint; the outer transaction still rolls back
    return w


def _token(w, user, company):
    return {"Authorization": "Bearer " + create_access_token(
        {"sub": str(user), "company_id": str(company), "email": "t", "permissions": w.perms})}


async def _login(client, email, password=PASSWORD):
    """Returns (response, access headers or None, refresh cookie or None)."""
    client.cookies.clear()
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    refresh = r.cookies.get("refresh_token")
    client.cookies.clear()
    access = r.json().get("data", {}).get("access_token") if r.status_code == 200 else None
    return r, ({"Authorization": f"Bearer {access}"} if access else None), refresh


async def _refresh(client, raw):
    client.cookies.clear()
    client.cookies.set("refresh_token", raw)
    r = await client.post(f"{API}/auth/refresh")
    client.cookies.clear()
    return r


async def _set_status(w, status):
    await w.db.execute(text("UPDATE companies SET status = :s WHERE id = :c"), {"s": status, "c": w.a_company})
    await w.db.commit()


def _run(check):
    async def go():
        conn = await engine.connect()
        outer = await conn.begin()
        try:
            w = await _world(conn)

            async def _db():
                s = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
                try:
                    yield s
                    await s.commit()
                except Exception:
                    await s.rollback()
                    raise
                finally:
                    await s.close()
            app.dependency_overrides[get_db] = _db
            ip = f"10.{random.randint(0, 255)}.{random.randint(0, 255)}.{random.randint(1, 254)}"
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False, client=(ip, 1234))
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await check(client, w)
        finally:
            app.dependency_overrides.clear()
            await outer.rollback()
            await conn.close()
    asyncio.run(go())


def test_login_ignores_email_case():
    async def check(client, w):
        r, access, _ = await _login(client, w.a_member_email.upper())
        assert r.status_code == 200, r.text
        me = (await client.get(f"{API}/auth/me", headers=access)).json()["data"]
        assert me["email"] == w.a_member_email
        assert me["company_id"] == str(w.a_company)
        assert me["company_name"] == "Identity Test A" and me["company_status"] == "active"
        r, _, _ = await _login(client, w.a_member_email, "wrong-password")
        assert r.status_code == 401
    _run(check)


def test_email_is_unique_across_companies():
    async def check(client, w):
        admin_a = _token(w, w.a_admin, w.a_company)
        # B's email, in any case, cannot be reused in company A.
        r = await client.post(f"{API}/admin/users", headers=admin_a,
                              json={"email": w.b_member_email.upper(), "password": PASSWORD})
        assert r.status_code == 409, r.text
        # A new email is stored lowercase and can sign in in any case.
        new = f"New-Person-{w.tag}@Apparel-ERP-Test.com"
        r = await client.post(f"{API}/admin/users", headers=admin_a, json={"email": new, "password": PASSWORD})
        assert r.status_code == 201, r.text
        assert r.json()["data"]["email"] == new.lower()
        assert (await _login(client, new))[0].status_code == 200
        # The database itself refuses a second user with the same email.
        with pytest.raises(IntegrityError):
            async with w.db.begin_nested():
                await w.db.execute(text(
                    "INSERT INTO users (id, company_id, email, hashed_password, is_active, is_owner, created_at, updated_at) "
                    "VALUES (:i, :c, :e, 'x', true, false, now(), now())"),
                    {"i": uuid4(), "c": w.a_company, "e": w.b_member_email.upper()})
    _run(check)


def test_suspended_company_is_locked_out():
    async def check(client, w):
        r, access, refresh = await _login(client, w.a_member_email)
        assert r.status_code == 200
        admin = _token(w, w.a_admin, w.a_company)  # all permissions
        assert (await client.get(f"{API}/auth/me", headers=access)).status_code == 200
        assert (await client.get(f"{API}/production/lots", headers=admin)).status_code == 200
        await _set_status(w, "suspended")

        # Sessions already open stop working at once.
        assert (await client.get(f"{API}/auth/me", headers=access)).status_code == 401
        assert (await client.get(f"{API}/production/lots", headers=admin)).status_code == 401
        assert (await _refresh(client, refresh)).status_code == 401
        assert await ws_identity(w.db, access["Authorization"][7:]) is None

        # Signing in again is refused, but only after the right password.
        r, _, _ = await _login(client, w.a_member_email)
        assert r.status_code == 403 and r.json()["error"]["code"] == "COMPANY_SUSPENDED", r.text
        r, _, _ = await _login(client, w.a_member_email, "wrong-password")
        assert r.status_code == 401

        # Company B is unaffected; reactivating A lets its users back in.
        assert (await _login(client, w.b_member_email))[0].status_code == 200
        await _set_status(w, "active")
        assert (await _login(client, w.a_member_email))[0].status_code == 200
    _run(check)


def test_deactivated_user_is_locked_out():
    async def check(client, w):
        _, access, refresh = await _login(client, w.a_member_email)
        _, _, refresh2 = await _login(client, w.a_member_email)  # a second device
        r = await client.patch(f"{API}/admin/users/{w.a_member}", headers=_token(w, w.a_admin, w.a_company),
                               json={"is_active": False})
        assert r.status_code == 200, r.text
        assert (await client.get(f"{API}/auth/me", headers=access)).status_code == 401
        assert (await client.get(f"{API}/production/lots", headers=access)).status_code == 401
        assert (await _refresh(client, refresh)).status_code == 401
        assert (await _refresh(client, refresh2)).status_code == 401
        open_sessions = (await w.db.execute(select(RefreshToken).where(
            RefreshToken.user_id == w.a_member, RefreshToken.revoked_at.is_(None)))).scalars().all()
        assert open_sessions == []
        assert (await _login(client, w.a_member_email))[0].status_code == 401
    _run(check)


def test_token_for_another_company_is_refused():
    async def check(client, w):
        forged = _token(w, w.a_member, w.b_company)  # A's user, B's company
        assert (await client.get(f"{API}/auth/me", headers=forged)).status_code == 401
        assert (await client.get(f"{API}/production/lots", headers=forged)).status_code == 401
        assert await ws_identity(w.db, forged["Authorization"][7:]) is None
        assert (await client.get(f"{API}/auth/me", headers=_token(w, w.a_member, w.a_company))).status_code == 200
    _run(check)


def test_password_reset_ends_old_sessions():
    async def check(client, w):
        _, _, old1 = await _login(client, w.a_member_email)
        _, _, old2 = await _login(client, w.a_member_email)
        r = await client.post(f"{API}/auth/forgot-password", json={"email": w.a_member_email.upper()})
        assert r.status_code == 200
        import redis.asyncio as aioredis
        red = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        try:
            otp = await red.get(f"erp:otp:{w.a_member_email}")
        finally:
            await red.aclose()
        assert otp
        r = await client.post(f"{API}/auth/reset-password",
                              json={"email": w.a_member_email.upper(), "otp": otp, "new_password": "Brand-new-456"})
        assert r.status_code == 200, r.text
        assert (await _refresh(client, old1)).status_code == 401
        assert (await _refresh(client, old2)).status_code == 401
        assert (await _login(client, w.a_member_email))[0].status_code == 401
        assert (await _login(client, w.a_member_email, "Brand-new-456"))[0].status_code == 200
    _run(check)


def test_password_change_signs_out_other_devices():
    async def check(client, w):
        _, access, here = await _login(client, w.a_member_email)
        _, _, other = await _login(client, w.a_member_email)
        client.cookies.set("refresh_token", here)
        r = await client.post(f"{API}/auth/change-password", headers=access,
                              json={"current_password": PASSWORD, "new_password": "Changed-789"})
        client.cookies.clear()
        assert r.status_code == 200, r.text
        assert (await _refresh(client, other)).status_code == 401
        assert (await _refresh(client, here)).status_code == 200
    _run(check)


def test_websocket_needs_an_active_access_token():
    async def check(client, w):
        _, access, refresh = await _login(client, w.a_member_email)
        ident = await ws_identity(w.db, access["Authorization"][7:])
        assert ident is not None and ident.company_id == w.a_company
        assert await ws_identity(w.db, refresh) is None  # a refresh token is not a session
        assert await ws_identity(w.db, "not-a-token") is None
    _run(check)

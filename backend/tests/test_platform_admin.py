"""Platform Admin: a separate identity that creates, views, suspends and
reactivates companies, and the forced first-login password change.

Everything runs in one outer transaction that is rolled back. Run one test at
a time: python -m pytest tests/test_platform_admin.py::<test> -q
"""
import asyncio
import random
from types import SimpleNamespace
from uuid import uuid4

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.db.seed import seed_platform_admin
from app.db.session import engine, get_db
from app.main import app
from app.models.company import Company
from app.models.platform import PlatformAuditLog
from app.models.user import Permission, Role, RolePermission, User

API = "/api/v1"
PASSWORD = "Platform-pass-123"


async def _world(conn):
    db = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
    tag = uuid4().hex[:8]
    admin_id = uuid4()
    await db.execute(text("INSERT INTO platform_admins (id, email, hashed_password, is_active) VALUES (:i, :e, :p, true)"),
                     {"i": admin_id, "e": f"owner-{tag}@apparel-erp-test.com", "p": hash_password(PASSWORD)})
    # An existing company with a user, to show other companies are untouched.
    perms = [r[0] for r in (await db.execute(text("SELECT code FROM permissions"))).all()]
    other_c, other_u = uuid4(), uuid4()
    await db.execute(text("INSERT INTO companies (id, name, currency, created_at, updated_at) VALUES (:i, 'Other Co', 'INR', now(), now())"),
                     {"i": other_c})
    await db.execute(text("INSERT INTO users (id, company_id, email, hashed_password, is_active, is_owner, created_at, updated_at) "
                          "VALUES (:i, :c, :e, :p, true, true, now(), now())"),
                     {"i": other_u, "c": other_c, "e": f"other-{tag}@apparel-erp-test.com", "p": hash_password(PASSWORD)})
    await db.commit()
    return SimpleNamespace(
        db=db, tag=tag, admin_id=admin_id, admin_email=f"owner-{tag}@apparel-erp-test.com",
        other_company=other_c, other_email=f"other-{tag}@apparel-erp-test.com",
        other_token={"Authorization": "Bearer " + create_access_token(
            {"sub": str(other_u), "company_id": str(other_c), "email": "t", "permissions": perms})},
    )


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


async def _platform(client, w):
    r = await client.post(f"{API}/platform/auth/login", json={"email": w.admin_email.upper(), "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["data"]["access_token"]}


async def _login(client, email, password):
    client.cookies.clear()
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    client.cookies.clear()
    token = r.json().get("data", {}).get("access_token") if r.status_code == 200 else None
    return r, ({"Authorization": f"Bearer {token}"} if token else None)


async def _new_company(client, p, w, name="Client Knits"):
    email = f"Client-Admin-{uuid4().hex[:6]}-{w.tag}@Apparel-ERP-Test.com"
    r = await client.post(f"{API}/platform/companies", headers=p, json={
        "name": name, "city": "Tiruppur", "gstin": "33ABCDE1234F1Z5", "admin_email": email, "admin_full_name": "Client Admin"})
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    return d["company"]["id"], d["admin_email"], d["temporary_password"]


def test_platform_and_company_tokens_are_kept_apart():
    async def check(client, w):
        p = await _platform(client, w)
        assert (await client.get(f"{API}/platform/companies", headers=p)).status_code == 200
        me = (await client.get(f"{API}/platform/auth/me", headers=p)).json()["data"]
        assert me["email"] == w.admin_email
        # Neither side's token works on the other side.
        assert (await client.get(f"{API}/platform/companies", headers=w.other_token)).status_code == 401
        assert (await client.get(f"{API}/production/lots", headers=p)).status_code == 401
        assert (await client.get(f"{API}/auth/me", headers=p)).status_code == 401
        assert (await client.get(f"{API}/platform/companies")).status_code == 401
        # A company user's password does not open the platform login.
        r = await client.post(f"{API}/platform/auth/login", json={"email": w.other_email, "password": PASSWORD})
        assert r.status_code == 401
        # Logout ends the session; a deactivated admin is refused.
        assert (await client.post(f"{API}/platform/auth/logout", headers=p)).status_code == 200
        assert (await client.get(f"{API}/platform/companies", headers=p)).status_code == 401
        p2 = await _platform(client, w)
        await w.db.execute(text("UPDATE platform_admins SET is_active = false WHERE id = :i"), {"i": w.admin_id})
        await w.db.commit()
        assert (await client.get(f"{API}/platform/companies", headers=p2)).status_code == 401
    _run(check)


def test_create_company_with_its_first_admin():
    async def check(client, w):
        p = await _platform(client, w)
        cid, admin_email, temp = await _new_company(client, p, w)
        assert len(temp) == 12 and admin_email == admin_email.lower()

        company = (await w.db.execute(select(Company).where(Company.id == cid))).scalar_one()
        assert company.status == "active" and company.state_code == 33
        assert str(company.created_by_platform_admin_id) == str(w.admin_id)
        roles = (await w.db.execute(select(Role).where(Role.company_id == cid))).scalars().all()
        assert [r.name for r in roles] == ["Administrator"]
        n_perms = (await w.db.execute(select(func.count()).select_from(Permission))).scalar()
        assert (await w.db.execute(select(func.count()).select_from(RolePermission)
                                   .where(RolePermission.role_id == roles[0].id))).scalar() == n_perms
        users = (await w.db.execute(select(User).where(User.company_id == cid))).scalars().all()
        assert len(users) == 1 and users[0].is_owner and users[0].must_change_password
        assert users[0].hashed_password != temp  # stored only as a hash

        # Listed and viewable, with no business data in the response.
        listed = (await client.get(f"{API}/platform/companies", headers=p, params={"search": "client knits"})).json()["data"]
        assert [c["id"] for c in listed] == [cid] and listed[0]["users_total"] == 1 and listed[0]["admin_email"] == admin_email
        detail = (await client.get(f"{API}/platform/companies/{cid}", headers=p)).json()["data"]
        assert detail["users"][0]["email"] == admin_email and detail["users"][0]["roles"] == ["Administrator"]

        # The same admin email again (any case) is refused and creates nothing.
        before = (await w.db.execute(select(func.count()).select_from(Company))).scalar()
        r = await client.post(f"{API}/platform/companies", headers=p,
                              json={"name": "Second", "admin_email": admin_email.upper()})
        assert r.status_code == 409, r.text
        r = await client.post(f"{API}/platform/companies", headers=p,
                              json={"name": "Third", "admin_email": w.other_email})
        assert r.status_code == 409
        assert (await w.db.execute(select(func.count()).select_from(Company))).scalar() == before

        # Editing is recorded.
        r = await client.patch(f"{API}/platform/companies/{cid}", headers=p, json={"name": "Client Knits Pvt Ltd"})
        assert r.status_code == 200 and r.json()["data"]["name"] == "Client Knits Pvt Ltd"
        actions = (await w.db.execute(select(PlatformAuditLog.action).where(PlatformAuditLog.company_id == cid))).scalars().all()
        assert set(actions) == {"company.created", "company.updated"}
    _run(check)


def test_new_admin_must_set_own_password_and_starts_empty():
    async def check(client, w):
        p = await _platform(client, w)
        _, email, temp = await _new_company(client, p, w)
        r, h = await _login(client, email, temp)
        assert r.status_code == 200 and r.json()["data"]["must_change_password"] is True
        r = await client.get(f"{API}/production/lots", headers=h)
        assert r.status_code == 403 and r.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
        assert (await client.get(f"{API}/auth/me", headers=h)).json()["data"]["must_change_password"] is True
        r = await client.post(f"{API}/auth/change-password", headers=h,
                              json={"current_password": temp, "new_password": temp})
        assert r.status_code == 400
        r = await client.post(f"{API}/auth/change-password", headers=h,
                              json={"current_password": temp, "new_password": "Own-password-9"})
        assert r.status_code == 200, r.text
        r = await client.get(f"{API}/production/lots", headers=h)
        assert r.status_code == 200
        body = r.json()["data"]
        items = body["items"] if isinstance(body, dict) else body
        assert items == []  # a clean workspace: nothing from other companies
        assert (await _login(client, email, "Own-password-9"))[0].json()["data"]["must_change_password"] is False
    _run(check)


def test_suspend_and_reactivate_a_company():
    async def check(client, w):
        p = await _platform(client, w)
        cid, email, temp = await _new_company(client, p, w)
        await w.db.execute(text("UPDATE users SET must_change_password = false WHERE company_id = :c"), {"c": cid})
        await w.db.commit()
        client.cookies.clear()
        r = await client.post(f"{API}/auth/login", json={"email": email, "password": temp})
        refresh = r.cookies.get("refresh_token")
        h = {"Authorization": "Bearer " + r.json()["data"]["access_token"]}
        client.cookies.clear()
        assert (await client.get(f"{API}/auth/me", headers=h)).status_code == 200

        r = await client.post(f"{API}/platform/companies/{cid}/suspend", headers=p)
        assert r.status_code == 200 and r.json()["data"]["status"] == "suspended"
        assert (await client.get(f"{API}/auth/me", headers=h)).status_code == 401
        client.cookies.set("refresh_token", refresh)
        assert (await client.post(f"{API}/auth/refresh")).status_code == 401
        client.cookies.clear()
        r, _ = await _login(client, email, temp)
        assert r.status_code == 403 and r.json()["error"]["code"] == "COMPANY_SUSPENDED"
        # Another company is unaffected.
        assert (await client.get(f"{API}/auth/me", headers=w.other_token)).status_code == 200
        listed = (await client.get(f"{API}/platform/companies", headers=p, params={"status": "suspended"})).json()["data"]
        assert cid in [c["id"] for c in listed]

        r = await client.post(f"{API}/platform/companies/{cid}/activate", headers=p)
        assert r.status_code == 200 and r.json()["data"]["status"] == "active"
        assert (await _login(client, email, temp))[0].status_code == 200
        actions = (await w.db.execute(select(PlatformAuditLog.action).where(PlatformAuditLog.company_id == cid)
                                      .order_by(PlatformAuditLog.created_at))).scalars().all()
        assert "company.suspended" in actions and "company.activated" in actions
        assert (await client.post(f"{API}/platform/companies/{uuid4()}/suspend", headers=p)).status_code == 404
    _run(check)


def test_seed_creates_the_platform_owner_once():
    async def check(client, w):
        old = settings.PLATFORM_ADMIN_EMAIL, settings.PLATFORM_ADMIN_PASSWORD
        email = f"Seeded-Owner-{w.tag}@Apparel-ERP-Test.com"
        try:
            settings.PLATFORM_ADMIN_EMAIL, settings.PLATFORM_ADMIN_PASSWORD = email, "Seeded-pass-1"
            assert await seed_platform_admin(w.db) is True
            first = (await w.db.execute(text("SELECT hashed_password FROM platform_admins WHERE email = :e"),
                                        {"e": email.lower()})).scalar()
            settings.PLATFORM_ADMIN_PASSWORD = "Different-pass-2"
            assert await seed_platform_admin(w.db) is False  # never overwritten
            again = (await w.db.execute(text("SELECT hashed_password FROM platform_admins WHERE email = :e"),
                                        {"e": email.lower()})).scalar()
            assert again == first
            settings.PLATFORM_ADMIN_EMAIL = ""
            assert await seed_platform_admin(w.db) is False  # not configured: nothing happens
        finally:
            settings.PLATFORM_ADMIN_EMAIL, settings.PLATFORM_ADMIN_PASSWORD = old
    _run(check)

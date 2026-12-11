"""Database row-level security (migration 084_tenant_rls).

In tenant mode a session runs as the role erp_app with app.company_id set,
and Postgres itself hides and refuses other companies' rows, even for raw SQL
without a company filter. Sessions outside tenant mode (cron, workers, login,
Platform Admin) keep seeing everything.

Everything runs in one outer transaction that is rolled back.
Run one test at a time: python -m pytest tests/test_tenant_rls.py::<test> -q
"""
import asyncio
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.session import engine, get_db
from app.db.tenant_context import enter_tenant_mode, tenant_company
from app.main import app
from tests.test_tenant_isolation import _world

API = "/api/v1"


@pytest.fixture(autouse=True)
def _rls_on(monkeypatch):
    monkeypatch.setattr(settings, "DB_TENANT_RLS", True)


def _session(conn):
    return AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


def _run(check, http=False):
    async def go():
        conn = await engine.connect()
        outer = await conn.begin()
        try:
            w = await _world(conn)
            # Company A gets a vendor of its own (made as the owner).
            w.a_vendor = uuid4()
            await conn.execute(text("INSERT INTO vendors (id, company_id, code, name, created_at, updated_at) "
                                    "VALUES (:i, :c, :code, 'A vendor', now(), now())"),
                               {"i": w.a_vendor, "c": w.a_company, "code": f"RLS{w.a_vendor.hex[:6]}"})
            if not http:
                await check(conn, w)
                return

            async def _db():
                s = _session(conn)
                try:
                    yield s
                    await s.commit()
                except Exception:
                    await s.rollback()
                    raise
                finally:
                    await s.close()
            app.dependency_overrides[get_db] = _db
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await check(client, conn, w)
        finally:
            app.dependency_overrides.clear()
            await outer.rollback()
            await conn.close()
    asyncio.run(go())


async def _vendor_companies(db) -> set:
    return {r[0] for r in (await db.execute(text("SELECT DISTINCT company_id FROM vendors"))).all()}


def test_every_company_table_has_row_security():
    """A new table with company_id must get the policy too (add it in a migration)."""
    async def check(conn, w):
        missing = (await conn.execute(text("""
            SELECT c.table_name FROM information_schema.columns c
            JOIN pg_class k ON k.relname = c.table_name AND k.relkind = 'r'
            JOIN pg_namespace n ON n.oid = k.relnamespace AND n.nspname = c.table_schema
            WHERE c.table_schema = current_schema() AND c.column_name = 'company_id'
              AND c.table_name <> 'platform_audit_log'
              AND NOT (k.relrowsecurity AND EXISTS (
                  SELECT 1 FROM pg_policies p WHERE p.tablename = c.table_name AND p.policyname = 'tenant_isolation'))
        """))).scalars().all()
        assert missing == []
        role = (await conn.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'erp_app'"))).one()
        assert tuple(role) == (False, False)
    _run(check)


def test_raw_sql_without_company_filter_sees_only_own_rows():
    async def check(conn, w):
        db = _session(conn)
        await enter_tenant_mode(db, w.a_company)
        assert tenant_company(db) == str(w.a_company)
        assert await _vendor_companies(db) == {w.a_company}
        assert (await db.execute(text("SELECT count(*) FROM production_lots WHERE id = :i"), {"i": w.lot})).scalar() == 0
        assert (await db.execute(text("SELECT count(*) FROM file_attachments WHERE id = :i"), {"i": w.attachment})).scalar() == 0
        await db.close()

        db = _session(conn)
        await enter_tenant_mode(db, w.b.company)
        assert await _vendor_companies(db) == {w.b.company}
        assert (await db.execute(text("SELECT count(*) FROM production_lots WHERE id = :i"), {"i": w.lot})).scalar() == 1
        await db.close()
    _run(check)


def test_other_company_rows_cannot_be_written():
    async def check(conn, w):
        db = _session(conn)
        await enter_tenant_mode(db, w.a_company)
        r = await db.execute(text("UPDATE vendors SET name = 'Taken over' WHERE id = :i"), {"i": w.b.vendor})
        assert r.rowcount == 0
        r = await db.execute(text("DELETE FROM vendors WHERE id = :i"), {"i": w.b.vendor})
        assert r.rowcount == 0
        with pytest.raises(DBAPIError, match="row-level security"):
            await db.execute(text("INSERT INTO vendors (id, company_id, code, name, created_at, updated_at) "
                                  "VALUES (:i, :c, 'RLSX', 'Planted', now(), now())"),
                             {"i": uuid4(), "c": w.b.company})
        await db.rollback()
        await enter_tenant_mode(db, w.a_company)  # same company: no-op, still in tenant mode
        with pytest.raises(DBAPIError, match="row-level security"):
            await db.execute(text("UPDATE vendors SET company_id = :b WHERE id = :i"), {"b": w.b.company, "i": w.a_vendor})
        await db.rollback()
        await db.close()
        # Owner view: B's vendor untouched, nothing planted.
        name = (await conn.execute(text("SELECT name FROM vendors WHERE id = :i"), {"i": w.b.vendor})).scalar()
        assert name != "Taken over"
        assert (await conn.execute(text("SELECT company_id FROM vendors WHERE id = :i"), {"i": w.a_vendor})).scalar() == w.a_company
    _run(check)


def test_owner_sessions_still_see_every_company():
    async def check(conn, w):
        db = _session(conn)  # cron, workers, login, Platform Admin: never put in tenant mode
        assert {w.a_company, w.b.company} <= await _vendor_companies(db)
        await db.close()
    _run(check)


def test_tenant_mode_survives_commits_and_ends_with_the_session():
    async def check(conn, w):
        db = _session(conn)
        await enter_tenant_mode(db, w.a_company)
        await db.commit()                       # many endpoints commit mid-request
        assert await _vendor_companies(db) == {w.a_company}
        await db.rollback()
        assert await _vendor_companies(db) == {w.a_company}
        await db.commit()
        await db.close()
        # The connection is back to the owner afterwards: settings don't leak.
        assert (await conn.execute(text("SELECT current_user"))).scalar() != "erp_app"
        assert {w.a_company, w.b.company} <= await _vendor_companies(conn)
    _run(check)


def test_company_requests_work_with_row_security_on():
    async def check(c, conn, w):
        r = await c.get(f"{API}/purchase/vendors", headers=w.A)
        assert r.status_code == 200
        assert str(w.a_vendor) in r.text and str(w.b.vendor) not in r.text
        r = await c.post(f"{API}/purchase/vendors", headers=w.A, json={
            "code": f"RLS{uuid4().hex[:6]}", "name": "Made under RLS",
            "contacts": [{"name": "Contact", "phone": "9000000000"}]})
        assert r.status_code == 201, r.text
        assert (await c.get(f"{API}/purchase/vendors/{w.b.vendor}", headers=w.A)).status_code == 404
        r = await c.get(f"{API}/production/lots/{w.lot}", headers=w.B)
        assert r.status_code == 200
        assert (await c.get(f"{API}/auth/me", headers=w.A)).status_code == 200
        # Requests leave the shared test connection as the owner.
        assert (await conn.execute(text("SELECT current_user"))).scalar() != "erp_app"
    _run(check, http=True)


def test_unscoped_query_in_a_request_is_contained():
    """Mutation check: an endpoint that forgets its company filter (and with
    the app-level id guard switched off) still gets only its own company's
    rows from Postgres."""
    import app.api.v1.tenant_guard as guard
    from fastapi import Depends
    from fastapi.routing import APIRoute

    async def nothing_foreign(*a, **k):
        return []
    path = f"{API}/rls-probe-{uuid4().hex[:6]}"

    async def careless(db=Depends(get_db)):
        rows = (await db.execute(text("SELECT id, company_id FROM vendors"))).all()
        return {"companies": sorted({str(r.company_id) for r in rows}), "ids": [str(r.id) for r in rows]}
    app.add_api_route(path, careless, dependencies=[Depends(guard.tenant_guard)])
    original = guard.foreign_ids
    guard.foreign_ids = nothing_foreign
    seen = {}
    try:
        async def check(c, conn, w):
            seen["A"] = (await c.get(path, headers=w.A, params={"vendor_id": str(w.b.vendor)})).json()
            seen["B"] = (await c.get(path, headers=w.B)).json()
            seen["w"] = w
        _run(check, http=True)
    finally:
        guard.foreign_ids = original
        app.router.routes[:] = [r for r in app.router.routes if not (isinstance(r, APIRoute) and r.path == path)]
    w = seen["w"]
    assert seen["A"]["companies"] == [str(w.a_company)]
    assert str(w.b.vendor) not in seen["A"]["ids"]
    assert seen["B"]["companies"] == [str(w.b.company)]


def test_ownership_checks_still_work_in_tenant_mode():
    """Service-level checks (foreign_ids/check_refs) run after the request is
    in tenant mode, where B's rows are invisible: an unseen id must still
    count as not A's, including a child row whose parent is hidden."""
    from app.services.tenant import foreign_ids

    async def check(conn, w):
        db = _session(conn)
        await enter_tenant_mode(db, w.a_company)
        assert await foreign_ids(db, w.a_company, [("vendor_id", w.a_vendor)]) == []
        assert await foreign_ids(db, w.a_company, [("vendor_id", w.b.vendor)]) == ["vendor_id"]
        assert await foreign_ids(db, w.a_company, [("production_id", w.prod)]) == ["production_id"]
        assert await foreign_ids(db, w.a_company, [("stage_id", w.stage)]) == ["stage_id"]
        await db.close()
    _run(check)

"""Company onboarding: a new company gets the starter setup and nothing else,
setup is safe to repeat, a failure leaves nothing behind, and the leftover
cleanup only ever removes truly empty companies.

Everything runs in one outer transaction that is rolled back. Run one test at
a time: python -m pytest tests/test_company_onboarding.py::<test> -q
"""
from uuid import UUID, uuid4

from sqlalchemy import func, select, text

import app.services.platform as platform_service
from app.models.platform import PlatformAuditLog
from app.services import company_defaults as D
from app.services.company_defaults import initialize_company
from app.services.production import ProductionService
from scripts.cleanup_empty_companies import delete_companies, find_empty_companies
from tests.test_platform_admin import _login, _new_company, _platform, _run

API = "/api/v1"

EXPECTED = {
    "units": 9, "warehouses": 7, "process_masters": 13, "document_sequences": 14,
    "categories": 19, "sub_categories": 12, "colours": 10, "sizes": 13,
    "crm_pipelines": 1, "crm_lead_sources": 12, "crm_lead_types": 4,
    "crm_follow_up_types": 12, "crm_lead_scoring_rules": 19, "retail_settings": 1,
    "company_bank_accounts": 1,   # its Cash account
}
# Tables a brand-new company may have rows in: its setup, its admin and role.
ALLOWED = set(EXPECTED) | {"users", "roles"}


async def _counts(db, company_id) -> dict[str, int]:
    tables = [r[0] for r in await db.execute(text(
        "SELECT table_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND column_name = 'company_id' ORDER BY 1"))]
    out = {}
    for t in tables:
        if t == "platform_audit_log":
            continue  # the Platform Owner's own record, not company data
        n = (await db.execute(text(f'SELECT count(*) FROM "{t}" WHERE company_id = CAST(:c AS uuid)'),
                              {"c": str(company_id)})).scalar()
        if n:
            out[t] = n
    return out


async def _stages(db, company_id) -> list[str]:
    return [r[0] for r in await db.execute(text(
        "SELECT s.code FROM crm_pipeline_stages s JOIN crm_pipelines p ON p.id = s.pipeline_id "
        "WHERE p.company_id = CAST(:c AS uuid) ORDER BY s.sort_order"), {"c": str(company_id)})]


def test_new_company_gets_the_starter_setup_and_nothing_else():
    async def check(client, w):
        p = await _platform(client, w)
        cid, email, temp = await _new_company(client, p, w)
        counts = await _counts(w.db, cid)
        for table, n in EXPECTED.items():
            assert counts.get(table) == n, (table, counts.get(table), n)
        assert counts["users"] == 1 and counts["roles"] == 1
        # No business data at all: every other company table is empty for it.
        assert set(counts) <= ALLOWED, set(counts) - ALLOWED
        assert await _stages(w.db, cid) == ["new", "qualified", "proposal", "negotiation", "won", "lost"]
        wh = (await w.db.execute(text(
            "SELECT w.code FROM retail_settings r JOIN warehouses w ON w.id = r.warehouse_id "
            "WHERE r.company_id = CAST(:c AS uuid)"), {"c": cid})).scalar()
        assert wh == "WH-FG"
        uses = dict((await w.db.execute(text(
            "SELECT name, used_for FROM process_masters WHERE company_id = CAST(:c AS uuid)"), {"c": cid})).all())
        assert uses["Knitting"] == "both" and uses["Stitching"] == "garment" and uses["Finishing"] == "fabric"

        # The new admin sees the defaults and can work with them.
        r, h = await _login(client, email, temp)
        await client.post(f"{API}/auth/change-password", headers=h,
                          json={"current_password": temp, "new_password": "Own-password-9"})
        units = (await client.get(f"{API}/master/units", headers=h)).json()["data"]
        assert {u["abbreviation"] for u in units} == {u[0] for u in D.UNITS}
        whs = (await client.get(f"{API}/master/warehouses", headers=h)).json()["data"]
        assert len(whs) == 7
        pipelines = (await client.get(f"{API}/crm/pipelines", headers=h)).json()["data"]
        assert [pl["name"] for pl in pipelines] == ["Sales Pipeline"]
        r = await client.post(f"{API}/crm/leads", headers=h, json={"title": "First enquiry"})
        assert r.status_code == 201, r.text
        lot_no = await ProductionService(w.db)._next_lot_number(UUID(cid))
        assert lot_no.startswith("LOT/") and lot_no.endswith("0001"), lot_no  # from document numbering
    _run(check)


def test_starter_setup_is_safe_to_repeat():
    async def check(client, w):
        p = await _platform(client, w)
        cid, _, _ = await _new_company(client, p, w)
        before = await _counts(w.db, cid)
        assert sum((await initialize_company(w.db, cid)).values()) == 0
        assert await _counts(w.db, cid) == before

        r = await client.post(f"{API}/platform/companies/{cid}/initialize", headers=p)
        assert r.status_code == 200 and r.json()["data"]["total_added"] == 0

        # Something the company removed (or never had) is filled in; nothing else changes.
        await w.db.execute(text("DELETE FROM retail_settings WHERE company_id = CAST(:c AS uuid)"), {"c": cid})
        await w.db.execute(text("DELETE FROM colours WHERE company_id = CAST(:c AS uuid) AND name = 'Red'"), {"c": cid})
        await w.db.execute(text("UPDATE units SET name = 'Kilos' WHERE company_id = CAST(:c AS uuid) AND abbreviation = 'kg'"), {"c": cid})
        await w.db.commit()
        r = await client.post(f"{API}/platform/companies/{cid}/initialize", headers=p)
        added = {k: v for k, v in r.json()["data"]["added"].items() if v}
        assert added == {"colours": 1, "retail_settings": 1}, added
        assert (await w.db.execute(text(
            "SELECT name FROM units WHERE company_id = CAST(:c AS uuid) AND abbreviation = 'kg'"), {"c": cid})).scalar() == "Kilos"
        assert await _counts(w.db, cid) == before
        actions = (await w.db.execute(select(PlatformAuditLog.action).where(PlatformAuditLog.company_id == UUID(cid)))).scalars().all()
        assert actions.count("company.starter_setup") == 2

        # Platform only.
        assert (await client.post(f"{API}/platform/companies/{cid}/initialize", headers=w.other_token)).status_code == 401
    _run(check)


def test_a_failure_during_setup_leaves_nothing_behind():
    async def check(client, w):
        p = await _platform(client, w)
        real = platform_service.initialize_company

        async def half_then_fail(db, company_id, *a, **kw):
            await real(db, company_id, {"units", "warehouses"})
            raise RuntimeError("simulated failure part-way through setup")

        platform_service.initialize_company = half_then_fail
        try:
            email = f"half-made-{w.tag}@apparel-erp-test.com"
            r = await client.post(f"{API}/platform/companies", headers=p,
                                  json={"name": "Half Made Knits", "admin_email": email})
            assert r.status_code == 500
        finally:
            platform_service.initialize_company = real
        assert (await w.db.execute(text("SELECT count(*) FROM companies WHERE name = 'Half Made Knits'"))).scalar() == 0
        assert (await w.db.execute(text("SELECT count(*) FROM users WHERE email = :e"), {"e": email})).scalar() == 0
        # Retrying after the failure works normally.
        r = await client.post(f"{API}/platform/companies", headers=p,
                              json={"name": "Half Made Knits", "admin_email": email})
        assert r.status_code == 201, r.text
    _run(check)


def test_creating_the_same_company_twice_makes_one():
    async def check(client, w):
        p = await _platform(client, w)
        body = {"name": "Twice Clicked Apparel", "admin_email": f"twice-{w.tag}@apparel-erp-test.com"}
        first = await client.post(f"{API}/platform/companies", headers=p, json=body)
        second = await client.post(f"{API}/platform/companies", headers=p, json=body)
        assert (first.status_code, second.status_code) == (201, 409)
        assert (await w.db.execute(text("SELECT count(*) FROM companies WHERE name = :n"), {"n": body["name"]})).scalar() == 1
    _run(check)


def test_cleanup_removes_only_truly_empty_companies():
    async def check(client, w):
        conn = await w.db.connection()
        ids = {}
        for key in ("empty", "with_user", "with_vendor", "used_numbering", "from_platform"):
            ids[key] = uuid4()
            await conn.execute(text("INSERT INTO companies (id, name, currency, created_at, updated_at) "
                                    "VALUES (:i, :n, 'INR', now(), now())"), {"i": ids[key], "n": f"Cleanup {key}"})
            # The kind of default rows the leftovers hold.
            await conn.execute(text("INSERT INTO categories (id, company_id, name) VALUES (:i, :c, 'Button')"),
                               {"i": uuid4(), "c": ids[key]})
            await conn.execute(text("INSERT INTO document_sequences (company_id, document_type, prefix, separator, "
                                    "year_format, next_number, padding) VALUES (:c, 'job_work_challan', 'JWC', '/', 'YY', 1, 4)"),
                               {"c": ids[key]})
        await conn.execute(text("INSERT INTO users (id, company_id, email, hashed_password, is_active, is_owner, created_at, updated_at) "
                                "VALUES (:i, :c, :e, 'x', false, false, now(), now())"),
                           {"i": uuid4(), "c": ids["with_user"], "e": f"cleanup-{w.tag}@apparel-erp-test.com"})
        await conn.execute(text("INSERT INTO vendors (id, company_id, code, name, created_at, updated_at) VALUES (:i, :c, 'V1', 'One Vendor', now(), now())"),
                           {"i": uuid4(), "c": ids["with_vendor"]})
        await conn.execute(text("UPDATE document_sequences SET next_number = 2 WHERE company_id = :c"), {"c": ids["used_numbering"]})
        await conn.execute(text("UPDATE companies SET created_by_platform_admin_id = :a WHERE id = :c"),
                           {"a": w.admin_id, "c": ids["from_platform"]})

        mine = {str(v) for v in ids.values()}
        found = {c["id"] for c in await find_empty_companies(conn, mine)}
        assert found == {str(ids["empty"])}

        # Dry run (just finding) deletes nothing; deleting removes only the empty one.
        assert (await conn.execute(text("SELECT count(*) FROM companies WHERE id = ANY(:i)"),
                                   {"i": list(ids.values())})).scalar() == 5
        deleted = await delete_companies(conn, await find_empty_companies(conn, mine))
        assert deleted == [str(ids["empty"])]
        left = {str(r[0]) for r in await conn.execute(text("SELECT id FROM companies WHERE id = ANY(:i)"),
                                                      {"i": list(ids.values())})}
        assert left == mine - {str(ids["empty"])}

        # A company that gains data after the listing is skipped at delete time.
        late = uuid4()
        await conn.execute(text("INSERT INTO companies (id, name, currency, created_at, updated_at) VALUES (:i, 'Late', 'INR', now(), now())"),
                           {"i": late})
        listed = await find_empty_companies(conn, {str(late)})
        await conn.execute(text("INSERT INTO vendors (id, company_id, code, name, created_at, updated_at) VALUES (:i, :c, 'V2', 'Late Vendor', now(), now())"),
                           {"i": uuid4(), "c": late})
        assert await delete_companies(conn, listed) == []
    _run(check)

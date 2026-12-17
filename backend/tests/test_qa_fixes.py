"""Fixes from the QA audit of the Inventory pages (docs/QA audit plan.md, D-001..D-022).

Runs over HTTP with two companies and row-level security on (tests.test_tenant_rls._run).
Run one test at a time: python -m pytest tests/test_qa_fixes.py::<test> -q
"""
from uuid import uuid4

from sqlalchemy import text

from tests.test_tenant_rls import API, _run


async def _product(c, h, code, kind="trim", **extra):
    r = await c.post(f"{API}/products", headers=h, json={"code": code, "name": f"{code} name", "product_type": kind, **extra})
    assert r.status_code == 201, r.text
    return r.json()["data"]["id"]


def test_shared_hsn_codes_are_read_only_for_companies():
    """D-013: one company can't change or delete an HSN code another company relies on."""
    async def check(c, conn, w):
        code = f"9{uuid4().int % 10**7:07d}"   # 8 digits: a real HSN length (2/4/6/8, D-306)
        r = await c.post(f"{API}/master/hsn", headers=w.A, json={"hsn": code, "description": "QA", "gst_rate": 5})
        assert r.status_code == 201, r.text
        hsn = r.json()["data"]
        assert hsn["editable"] is True                      # A added it, nobody else uses it

        # B sees the code (the list is shared) but may not change or delete it.
        listed = {h["id"]: h for h in (await c.get(f"{API}/master/hsn?q={code}", headers=w.B)).json()["data"]}
        assert listed[hsn["id"]]["editable"] is False
        assert (await c.patch(f"{API}/master/hsn/{hsn['id']}", headers=w.B, json={"gst_rate": 28})).status_code == 403
        assert (await c.delete(f"{API}/master/hsn/{hsn['id']}", headers=w.B)).status_code == 403

        # A may change it while only A uses it...
        assert (await c.patch(f"{API}/master/hsn/{hsn['id']}", headers=w.A, json={"gst_rate": 12})).status_code == 200
        # ...but not once B's products use it (the check sees B's products even with RLS on).
        await _product(c, w.B, f"QB{uuid4().hex[:5]}", hsn_id=hsn["id"])
        r = await c.patch(f"{API}/master/hsn/{hsn['id']}", headers=w.A, json={"gst_rate": 28})
        assert r.status_code == 403 and "Another company" in r.text
        rate = (await conn.execute(text("SELECT gst_rate FROM hsn_codes WHERE id = :i"), {"i": hsn["id"]})).scalar_one()
        assert float(rate) == 12.0

        # A code nobody added (the shared starting list) is read-only for everyone.
        seeded = (await conn.execute(text("SELECT id FROM hsn_codes WHERE added_by_company_id IS NULL LIMIT 1"))).scalar_one()
        assert (await c.patch(f"{API}/master/hsn/{seeded}", headers=w.A, json={"gst_rate": 28})).status_code == 403
    _run(check, http=True)


def test_merge_only_between_products_of_the_same_kind():
    """D-002: a yarn's history must never be merged onto a fabric."""
    async def check(c, conn, w):
        yarn = await _product(c, w.A, f"QY{uuid4().hex[:5]}", "yarn")
        fabric = await _product(c, w.A, f"QF{uuid4().hex[:5]}", "fabric")
        r = await c.post(f"{API}/products/{yarn}/merge", headers=w.A, json={"target_product_id": fabric})
        assert r.status_code == 400 and "different kinds" in r.text
        other_yarn = await _product(c, w.A, f"QY{uuid4().hex[:5]}", "yarn")
        assert (await c.post(f"{API}/products/{yarn}/merge", headers=w.A, json={"target_product_id": other_yarn})).status_code == 201
    _run(check, http=True)


def test_sku_is_unique_ignoring_case_and_spaces():
    """D-004 / D-007."""
    async def check(c, conn, w):
        code = f"QS-{uuid4().hex[:5].upper()}"
        await _product(c, w.A, code)
        for clash in (code.lower(), f"  {code} "):
            r = await c.post(f"{API}/products", headers=w.A, json={"code": clash, "name": "x", "product_type": "trim"})
            assert r.status_code == 409 and f"SKU '{code}' already exists" in r.text
        # Spaces around a new SKU are dropped.
        r = await c.post(f"{API}/products", headers=w.A, json={"code": f" {code}-2 ", "name": " Padded ", "product_type": "trim"})
        assert r.status_code == 201 and r.json()["data"]["code"] == f"{code}-2" and r.json()["data"]["name"] == "Padded"
        # Another company may use the same SKU.
        await _product(c, w.B, code)
    _run(check, http=True)


def test_search_treats_percent_and_underscore_literally():
    """D-006."""
    async def check(c, conn, w):
        await _product(c, w.A, f"QP{uuid4().hex[:5]}")
        for q in ("%", "_"):
            r = await c.get(f"{API}/products", headers=w.A, params={"search": q, "status": "all"})
            assert r.json()["data"] == [], q
        pct = await _product(c, w.A, f"QP%{uuid4().hex[:4]}")
        found = [p["id"] for p in (await c.get(f"{API}/products", headers=w.A, params={"search": "QP%"})).json()["data"]]
        assert found == [pct]
    _run(check, http=True)


def test_inactive_products_can_be_listed():
    """D-001: a switched-off product can be found (and switched back on)."""
    async def check(c, conn, w):
        pid = await _product(c, w.A, f"QI{uuid4().hex[:5]}")
        assert (await c.patch(f"{API}/products/{pid}", headers=w.A, json={"is_active": False})).status_code == 200
        ids = lambda r: {p["id"] for p in r.json()["data"]}
        assert pid not in ids(await c.get(f"{API}/products", headers=w.A, params={"page_size": 1000}))
        assert pid in ids(await c.get(f"{API}/products", headers=w.A, params={"status": "inactive", "page_size": 1000}))
        assert pid in ids(await c.get(f"{API}/products", headers=w.A, params={"status": "all", "page_size": 1000}))
        active = ids(await c.get(f"{API}/products", headers=w.A, params={"status": "active", "page_size": 1000}))
        assert pid not in active
    _run(check, http=True)


def test_product_changes_are_audited():
    """D-012: create, edit and switch-off leave an audit trail with who and what."""
    async def check(c, conn, w):
        pid = await _product(c, w.A, f"QA{uuid4().hex[:5]}", cost_price=10)
        await c.patch(f"{API}/products/{pid}", headers=w.A, json={"name": "Renamed", "cost_price": 12})
        await c.patch(f"{API}/products/{pid}", headers=w.A, json={"name": "Renamed"})       # no change, no entry
        await c.delete(f"{API}/products/{pid}", headers=w.A)
        rows = (await conn.execute(text(
            "SELECT action, changed_fields, new_value, company_id, user_id FROM audit_logs "
            "WHERE entity_type = 'product' AND entity_id = :i"), {"i": pid})).all()
        assert sorted(r.action for r in rows) == ["create", "deactivate", "update"]   # one each; the no-op edit adds none
        upd = next(r for r in rows if r.action == "update")
        assert sorted(upd.changed_fields) == ["cost_price", "name"] and upd.new_value["name"] == "Renamed"
        assert all(r.company_id == w.a_company and r.user_id is not None for r in rows)
    _run(check, http=True)


def test_me_returns_the_users_name_and_company():
    """D-010: the sidebar shows the signed-in user, not a fixed placeholder."""
    async def check(c, conn, w):
        me = (await c.get(f"{API}/auth/me", headers=w.A)).json()["data"]
        assert "full_name" in me and me["company_name"] and me["email"]
    _run(check, http=True)


def test_new_companies_get_default_categories_with_a_kind():
    """D-015: the five default categories belong to one kind each."""
    from app.services.company_defaults import CATEGORIES
    assert dict(CATEGORIES) == {"Yarn": "yarn", "Fabric": "fabric", "Trim": "trim",
                                "Packing Material": "packing", "Finished Goods": "finished_good"}


def test_transaction_log_pages_searches_and_names_its_documents():
    """D-023 / D-025 / D-026 / D-027 / D-028: the Transaction Log API."""
    from datetime import date
    async def check(c, conn, w):
        today = date.today().isoformat()
        po = (await c.post(f"{API}/purchase/orders", headers=w.B, json={
            "vendor_id": str(w.b.vendor), "warehouse_id": str(w.b.wh), "order_date": today,
            "items": [{"product_id": str(w.b.yarn), "unit_id": str(w.b.kg), "ordered_qty": 9, "unit_price": 10}]})).json()["data"]
        await c.post(f"{API}/purchase/orders/{po['id']}/approve", headers=w.B)
        tag = f"QA%_{uuid4().hex[:6]}"
        grn = (await c.post(f"{API}/purchase/entries", headers=w.B, json={
            "purchase_order_id": po["id"], "vendor_id": str(w.b.vendor), "warehouse_id": str(w.b.wh), "entry_date": today,
            "items": [{"po_item_id": po["items"][0]["id"], "product_id": str(w.b.yarn), "unit_id": str(w.b.kg),
                       "received_qty": 9, "accepted_qty": 9, "unit_price": 10}]})).json()["data"]
        for i in range(3):
            r = await c.post(f"{API}/inventory/stock-in", headers=w.B, json={
                "product_id": str(w.b.yarn), "warehouse_id": str(w.b.wh), "quantity": 1, "unit_id": str(w.b.kg),
                "transaction_date": today, "notes": f"{tag} {i}"})
            assert r.status_code == 201, r.text

        # The true total, and pages that together hold every row exactly once.
        everything = (await c.get(f"{API}/inventory/transactions?page_size=500", headers=w.B)).json()
        total = everything["meta"]["total"]
        assert total == len(everything["data"]) >= 4
        seen = []
        for page in range(1, total // 2 + 2):
            seen += [r["id"] for r in (await c.get(f"{API}/inventory/transactions?page={page}&page_size=2", headers=w.B)).json()["data"]]
        assert sorted(seen) == sorted(r["id"] for r in everything["data"])

        # Search: literal % and _, matching notes; the total follows the search.
        found = (await c.get(f"{API}/inventory/transactions", params={"q": tag}, headers=w.B)).json()
        assert found["meta"]["total"] == 3 and all(tag in r["notes"] for r in found["data"])
        assert (await c.get(f"{API}/inventory/transactions", params={"q": "QA%_zzz-none"}, headers=w.B)).json()["meta"]["total"] == 0

        # The GRN row names its document and links to it, with the unit.
        row = next(r for r in everything["data"] if r["reference_type"] == "purchase_entry" and r["reference_id"] == grn["id"])
        assert row["reference_number"] == grn["entry_number"] and row["reference_link"] == f"/purchase/grn/{grn['id']}"
        assert row["unit_name"]

        # Every kind of movement the company has is listed for the tabs; A sees none of B's.
        kinds = (await c.get(f"{API}/inventory/transaction-types", headers=w.B)).json()["data"]
        assert set(kinds) == {r["transaction_type"] for r in everything["data"]}
        a_rows = (await c.get(f"{API}/inventory/transactions", params={"q": tag}, headers=w.A)).json()
        assert a_rows["meta"]["total"] == 0
    _run(check, http=True)

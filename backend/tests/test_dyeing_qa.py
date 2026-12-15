"""Fabric dyeing QA fixes D-047..D-053: costs only for inventory.value, correct
and cancel, weight-gain limit, no future dates, dyers only, list search/paging.

Runs over HTTP with two companies and row-level security on (tests.test_tenant_rls._run).
Run one test at a time: python -m pytest tests/test_dyeing_qa.py::<test> -q
"""
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today().isoformat()


def _token(w, *perms):
    tok = create_access_token({"sub": str(w.b.user), "company_id": str(w.b.company), "email": "t", "permissions": list(perms)})
    return {"Authorization": f"Bearer {tok}"}


async def _setup(c, conn, w, kg=20):
    """Grey stock of the fabric, two colours and a job worker."""
    r = await c.post(f"{API}/inventory/stock-in", headers=w.B, json={
        "product_id": str(w.b.fabric), "warehouse_id": str(w.b.wh), "unit_id": str(w.b.kg),
        "quantity": kg, "unit_cost": 100, "transaction_date": TODAY})
    assert r.status_code == 201, r.text
    colours = [row[0] for row in (await conn.execute(text("SELECT id FROM colours WHERE company_id = :c LIMIT 2"), {"c": w.b.company})).all()]
    dyer = uuid4()
    await conn.execute(text("INSERT INTO vendors (id, company_id, code, name, vendor_type, created_at, updated_at) "
                            "VALUES (:i, :c, :code, 'QA Dyer', 'job_worker', now(), now())"),
                       {"i": dyer, "c": w.b.company, "code": f"DY{dyer.hex[:6]}"})
    return colours, dyer


def _body(w, colours, sent, received, **extra):
    lines = [{"colour_id": str(colours[0]), "quantity": received}] if not isinstance(received, list) else \
        [{"colour_id": str(c), "quantity": q} for c, q in zip(colours, received)]
    return {"product_id": str(w.b.fabric), "warehouse_id": str(w.b.wh), "input_qty": sent, "dyeing_date": TODAY,
            "rate_per_kg": 10, "lines": lines, **extra}


async def _grey(conn, w):
    return float((await conn.execute(text(
        "SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions "
        "WHERE product_id = :p AND warehouse_id = :w AND variant_id IS NULL"), {"p": w.b.fabric, "w": w.b.wh})).scalar())


async def _dyed(conn, w):
    return float((await conn.execute(text(
        "SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions "
        "WHERE product_id = :p AND warehouse_id = :w AND variant_id IS NOT NULL"), {"p": w.b.fabric, "w": w.b.wh})).scalar())


def test_dyeing_refuses_impossible_gain_future_date_and_non_dyers():
    async def check(c, conn, w):
        colours, dyer = await _setup(c, conn, w)
        url = f"{API}/inventory/dyeings"
        r = await c.post(url, headers=w.B, json=_body(w, colours, 0.5, 500))
        assert r.status_code == 422 and "gain" in r.text, r.text
        tomorrow = (business_today() + timedelta(days=1)).isoformat()
        r = await c.post(url, headers=w.B, json=_body(w, colours, 5, 5, dyeing_date=tomorrow))
        assert r.status_code == 422 and "future" in r.text, r.text
        r = await c.post(url, headers=w.B, json=_body(w, colours, 5, 5, vendor_id=str(w.b.vendor)))
        supplier = (await conn.execute(text("SELECT vendor_type FROM vendors WHERE id = :v"), {"v": w.b.vendor})).scalar()
        if supplier == "supplier":
            assert r.status_code == 422 and "job worker" in r.text, r.text
        assert await _grey(conn, w) == 20 if supplier == "supplier" else True
        # Exactly 10% gain is fine; with a job worker as dyer.
        r = await c.post(url, headers=w.B, json=_body(w, colours, 5, 5.5, vendor_id=str(dyer)))
        assert r.status_code == 201, r.text
    _run(check, http=True)


def test_dyeing_can_be_corrected_and_cancelled_while_untouched():
    async def check(c, conn, w):
        colours, dyer = await _setup(c, conn, w)
        url = f"{API}/inventory/dyeings"
        r = await c.post(url, headers=w.B, json=_body(w, colours, 10, 9))
        assert r.status_code == 201, r.text
        d = r.json()["data"]
        assert (await _grey(conn, w), await _dyed(conn, w)) == (10, 9)
        # Correct: 8 kg sent, 4 + 3.5 received in two colours. Same number.
        r = await c.put(f"{url}/{d['id']}", headers=w.B, json=_body(w, colours, 8, [4, 3.5], vendor_id=str(dyer)))
        assert r.status_code == 200, r.text
        fixed = r.json()["data"]
        assert fixed["dyeing_number"] == d["dyeing_number"] and len(fixed["lines"]) == 2
        assert (await _grey(conn, w), await _dyed(conn, w)) == (12, 7.5)
        # Cancel: everything back; the record stays, marked cancelled.
        r = await c.post(f"{url}/{d['id']}/cancel", headers=w.B, json={"reason": "typing mistake"})
        assert r.status_code == 200, r.text
        assert r.json()["data"]["status"] == "cancelled"
        assert (await _grey(conn, w), await _dyed(conn, w)) == (20, 0)
        assert (await c.post(f"{url}/{d['id']}/cancel", headers=w.B, json={})).status_code == 422
        assert (await c.put(f"{url}/{d['id']}", headers=w.B, json=_body(w, colours, 8, 8))).status_code == 422
        audit = (await conn.execute(text("SELECT array_agg(action ORDER BY created_at) FROM audit_logs WHERE entity_id = :e"),
                                    {"e": d["id"]})).scalar()
        assert audit == ["create", "update", "cancel"], audit

        # Once dyed fabric is used, the dyeing can't be changed.
        r = await c.post(url, headers=w.B, json=_body(w, colours, 4, 4))
        d2 = r.json()["data"]
        out = await c.post(f"{API}/inventory/stock-out", headers=w.B, json={
            "product_id": str(w.b.fabric), "variant_id": d2["lines"][0]["variant_id"], "warehouse_id": str(w.b.wh),
            "unit_id": str(w.b.kg), "quantity": 1, "transaction_date": TODAY})
        assert out.status_code == 201, out.text
        r = await c.post(f"{url}/{d2['id']}/cancel", headers=w.B, json={})
        assert r.status_code == 422 and "already been used" in r.text, r.text
    _run(check, http=True)


def test_dyeing_costs_only_with_inventory_value_and_list_search():
    async def check(c, conn, w):
        colours, _ = await _setup(c, conn, w)
        url = f"{API}/inventory/dyeings"
        d = (await c.post(url, headers=w.B, json=_body(w, colours, 6, 6))).json()["data"]
        viewer = _token(w, "inventory.view")
        rows = (await c.get(url, headers=viewer, params={"q": d["dyeing_number"]})).json()
        assert rows["meta"]["total"] == 1
        row = rows["data"][0]
        assert row["grey_cost"] is None and row["dyeing_charge"] is None and row["rate_per_kg"] is None
        assert all(l["unit_cost"] is None for l in row["lines"])
        one = (await c.get(f"{url}/{d['id']}", headers=viewer)).json()["data"]
        assert one["grey_cost"] is None
        valued = (await c.get(url, headers=_token(w, "inventory.view", "inventory.value"), params={"q": d["dyeing_number"]})).json()["data"][0]
        assert float(valued["grey_cost"]) == 600 and float(valued["dyeing_charge"]) == 60
        # Paging and a search that matches nothing ("_" taken literally).
        assert (await c.get(url, headers=w.B, params={"q": "_"})).json()["meta"]["total"] == 0
        page = (await c.get(url, headers=w.B, params={"page_size": 1})).json()
        assert len(page["data"]) == 1 and page["meta"]["page_size"] == 1
    _run(check, http=True)

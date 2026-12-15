"""Manual stock movements (Inventory > Stock Movement), QA defects D-030..D-039.

Runs over HTTP with two companies and row-level security on (tests.test_tenant_rls._run).
Run one test at a time: python -m pytest tests/test_stock_movement.py::<test> -q
"""
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today()
MOVE_PERMS = ("inventory.receive", "inventory.issue", "inventory.transfer", "inventory.adjust")


def _token(w, *perms):
    tok = create_access_token({"sub": str(w.b.user), "company_id": str(w.b.company), "email": "t", "permissions": list(perms)})
    return {"Authorization": f"Bearer {tok}"}


def _body(w, qty, product=None, **extra):
    return {"product_id": str(product or w.b.yarn), "warehouse_id": str(w.b.wh), "unit_id": str(w.b.kg),
            "quantity": qty, "transaction_date": TODAY.isoformat(), **extra}


async def _balance(conn, w, product=None):
    return float((await conn.execute(text(
        "SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions WHERE product_id = :p AND warehouse_id = :w"
    ), {"p": product or w.b.yarn, "w": w.b.wh})).scalar())


def test_quantities_must_be_positive_and_zero_issue_is_refused():
    async def check(c, conn, w):
        h = w.B
        assert (await c.post(f"{API}/inventory/stock-in", headers=h, json=_body(w, 10))).status_code == 201
        before = await _balance(conn, w)
        for url, body in [
            ("stock-in", _body(w, -5)),
            ("stock-in", _body(w, 0)),
            ("stock-out", _body(w, -5)),
            ("stock-out", _body(w, 0)),                                   # was a 500
            ("adjust", _body(w, -3, adjustment_type="reduce", reason="x")),
            ("adjust", _body(w, 0, adjustment_type="add", reason="x")),
            ("adjust", _body(w, -1, adjustment_type="replace", reason="x")),
        ]:
            r = await c.post(f"{API}/inventory/{url}", headers=h, json=body)
            assert r.status_code == 422, (url, body["quantity"], r.status_code, r.text)
        assert await _balance(conn, w) == before
        # A count of 0 is still a valid physical count.
        r = await c.post(f"{API}/inventory/adjust", headers=h, json=_body(w, 0, adjustment_type="replace", reason="count"))
        assert r.status_code == 201, r.text
        assert await _balance(conn, w) == 0
    _run(check, http=True)


def test_kind_unit_product_state_and_date_are_checked():
    async def check(c, conn, w):
        h = w.B
        # Kind comes from the product, whatever is sent.
        r = await c.post(f"{API}/inventory/stock-in", headers=h, json=_body(w, 1, material_type="finished_good"))
        assert r.status_code == 201, r.text
        kind = (await conn.execute(text("SELECT material_type FROM inventory_transactions WHERE id = :i"),
                                   {"i": r.json()["data"]["id"]})).scalar()
        assert kind == "yarn"
        # Only the product's own unit.
        other_unit = (await conn.execute(text("SELECT id FROM units WHERE company_id = :c AND id <> :k LIMIT 1"),
                                         {"c": w.b.company, "k": w.b.kg})).scalar()
        r = await c.post(f"{API}/inventory/stock-in", headers=h, json={**_body(w, 1), "unit_id": str(other_unit)})
        assert r.status_code == 422 and "is kept in" in r.text, r.text
        # No future dates; today is fine.
        tomorrow = (TODAY + timedelta(days=1)).isoformat()
        r = await c.post(f"{API}/inventory/stock-in", headers=h, json={**_body(w, 1), "transaction_date": tomorrow})
        assert r.status_code == 422 and "future" in r.text, r.text
        # A switched-off product takes no stock.
        await conn.execute(text("UPDATE products SET is_active = false WHERE id = :p"), {"p": w.b.fabric})
        r = await c.post(f"{API}/inventory/stock-in", headers=h, json=_body(w, 1, product=w.b.fabric))
        assert r.status_code == 422 and "switched off" in r.text, r.text
    _run(check, http=True)


def test_stock_moves_under_its_sku():
    async def check(c, conn, w):
        h = w.B
        mine, theirs = uuid4(), uuid4()
        await conn.execute(text("INSERT INTO product_variants (id, product_id, sku, dia, is_active) VALUES "
                                "(:i, :p, :s, 34, true), (:j, :q, :t, 30, true)"),
                           {"i": mine, "p": w.b.fabric, "s": f"FAB-{mine.hex[:5]}-34", "j": theirs, "q": w.b.yarn, "t": f"Y-{theirs.hex[:5]}"})
        r = await c.post(f"{API}/inventory/stock-in", headers=h, json=_body(w, 4, product=w.b.fabric, variant_id=str(mine)))
        assert r.status_code == 201, r.text
        assert r.json()["data"]["variant_id"] == str(mine)
        # A SKU of a different product is refused.
        r = await c.post(f"{API}/inventory/stock-in", headers=h, json=_body(w, 4, product=w.b.fabric, variant_id=str(theirs)))
        assert r.status_code == 422 and "doesn't belong" in r.text, r.text
        # Stock out of that SKU.
        r = await c.post(f"{API}/inventory/stock-out", headers=h, json=_body(w, 1, product=w.b.fabric, variant_id=str(mine)))
        assert r.status_code == 201, r.text
        assert r.json()["data"]["variant_id"] == str(mine)
    _run(check, http=True)


def test_each_movement_type_has_its_own_permission():
    async def check(c, conn, w):
        other_wh = (await conn.execute(text("SELECT id FROM warehouses WHERE company_id = :c AND id <> :w LIMIT 1"),
                                       {"c": w.b.company, "w": w.b.wh})).scalar()
        calls = {
            "inventory.receive": ("stock-in", _body(w, 5)),
            "inventory.issue": ("stock-out", _body(w, 1)),
            "inventory.transfer": ("transfer", {**_body(w, 1), "from_warehouse_id": str(w.b.wh), "to_warehouse_id": str(other_wh)}),
            "inventory.adjust": ("adjust", _body(w, 1, adjustment_type="add", reason="x")),
        }
        # inventory.create alone no longer moves stock.
        only_create = _token(w, "inventory.view", "inventory.create")
        for url, body in calls.values():
            assert (await c.post(f"{API}/inventory/{url}", headers=only_create, json=body)).status_code == 403, url
        # Each permission allows its own type and nothing else.
        assert (await c.post(f"{API}/inventory/stock-in", headers=w.B, json=_body(w, 10))).status_code == 201
        for perm, (url, body) in calls.items():
            h = _token(w, "inventory.view", perm)
            assert (await c.post(f"{API}/inventory/{url}", headers=h, json=body)).status_code == 201, (perm, url)
            for other, (other_url, other_body) in calls.items():
                if other != perm:
                    assert (await c.post(f"{API}/inventory/{other_url}", headers=h, json=other_body)).status_code == 403, (perm, other_url)
    _run(check, http=True)

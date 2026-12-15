"""Fabric / batch stock QA fixes D-040, D-042, D-044, D-045.

Runs over HTTP with two companies and row-level security on (tests.test_tenant_rls._run).
Run one test at a time: python -m pytest tests/test_fabric_stock_qa.py::<test> -q
"""
from uuid import uuid4

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today().isoformat()


def _token(w, *perms):
    tok = create_access_token({"sub": str(w.b.user), "company_id": str(w.b.company), "email": "t", "permissions": list(perms)})
    return {"Authorization": f"Bearer {tok}"}


def test_batch_stock_hides_costs_filters_by_sku_and_links_documents():
    async def check(c, conn, w):
        sku = uuid4()
        await conn.execute(text("INSERT INTO product_variants (id, product_id, sku, dia, is_active) VALUES (:i, :p, :s, 34, true)"),
                           {"i": sku, "p": w.b.fabric, "s": f"FAB-{sku.hex[:5]}-34dia"})
        for variant in (None, str(sku)):
            r = await c.post(f"{API}/inventory/stock-in", headers=w.B, json={
                "product_id": str(w.b.fabric), "variant_id": variant, "warehouse_id": str(w.b.wh), "unit_id": str(w.b.kg),
                "quantity": 5, "unit_cost": 120, "transaction_date": TODAY})
            assert r.status_code == 201, r.text
        params = {"material_type": "fabric", "product_id": str(w.b.fabric)}

        # D-040: a viewer gets quantities, never costs or values.
        viewer = _token(w, "inventory.view")
        rows = (await c.get(f"{API}/inventory/batches", headers=viewer, params=params)).json()["data"]
        assert rows and all(r["unit_cost"] is None and r["value"] is None for r in rows)
        skus = (await c.get(f"{API}/inventory/stock-by-sku", headers=viewer, params={"material_type": "fabric"})).json()["data"]
        mine = [r for r in skus if r["product_id"] == str(w.b.fabric)]
        assert mine and all(r["fifo_value"] is None and r["avg_cost"] is None for r in mine)
        batch_id = next(r["id"] for r in rows if r["id"])
        detail = (await c.get(f"{API}/inventory/batches/{batch_id}", headers=viewer)).json()["data"]
        assert detail["batch"]["unit_cost"] is None
        assert all(t["unit_cost"] is None and t["total_cost"] is None for t in detail["ledger"])
        valued = (await c.get(f"{API}/inventory/batches", headers=_token(w, "inventory.view", "inventory.value"), params=params)).json()["data"]
        assert all(float(r["unit_cost"]) == 120 for r in valued)

        # D-042: one SKU's batches, or the item's stock with no SKU.
        one = (await c.get(f"{API}/inventory/batches", headers=w.B, params={**params, "variant_id": str(sku)})).json()["data"]
        assert len(one) == 1 and one[0]["variant_id"] == str(sku)
        none = (await c.get(f"{API}/inventory/batches", headers=w.B, params={**params, "variant_id": "none"})).json()["data"]
        assert none and all(r["variant_id"] is None for r in none)
        assert (await c.get(f"{API}/inventory/batches", headers=w.B, params={**params, "variant_id": "x"})).status_code == 422

        # D-044: "_" and "%" are literal in the search.
        for q in ("_", "%"):
            assert (await c.get(f"{API}/inventory/batches", headers=w.B, params={**params, "q": q})).json()["data"] == []

        # D-045: each movement names its document with a link (here a manual entry has none).
        ledger = (await c.get(f"{API}/inventory/batches/{batch_id}", headers=w.B)).json()["data"]["ledger"]
        assert ledger and all("reference_link" in t for t in ledger)
    _run(check, http=True)

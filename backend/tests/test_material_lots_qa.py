"""Material Lots QA fixes D-062, D-063, D-065, D-067.

Runs over HTTP with row-level security on (tests.test_tenant_rls._run).
Run one test at a time: python -m pytest tests/test_material_lots_qa.py::<test> -q
"""
from decimal import Decimal

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today().isoformat()


def _token(w, *perms):
    tok = create_access_token({"sub": str(w.b.user), "company_id": str(w.b.company), "email": "t", "permissions": list(perms)})
    return {"Authorization": f"Bearer {tok}"}


def test_lot_list_stock_search_costs_and_paging():
    async def check(c, conn, w):
        body = {"product_id": str(w.b.fabric), "warehouse_id": str(w.b.wh), "unit_id": str(w.b.kg), "transaction_date": TODAY}
        r = await c.post(f"{API}/inventory/stock-in", headers=w.B, json={**body, "quantity": 10, "unit_cost": 80})
        assert r.status_code == 201, r.text
        assert (await c.post(f"{API}/inventory/stock-out", headers=w.B, json={**body, "quantity": 4})).status_code == 201
        name = (await c.get(f"{API}/products/{w.b.fabric}", headers=w.B)).json()["data"]["name"]

        # D-063: server search by item name; D-062: stock is ins less outs.
        res = (await c.get(f"{API}/materials/lots", headers=w.B, params={"q": name, "material_type": "fabric"})).json()
        mine = [x for x in res["data"] if x["product_id"] == str(w.b.fabric)]
        assert res["meta"]["total"] >= 1 and mine
        newest = mine[0]
        assert Decimal(newest["received_qty"]) == 10 and Decimal(newest["stock_qty"]) == 6
        assert newest["unit"] and newest["warehouse_name"] and newest["sku"]
        assert (await c.get(f"{API}/materials/lots", headers=w.B, params={"q": "_"})).json()["data"] == []

        # D-065: rates only with inventory.value, in the list and on one lot.
        viewer = _token(w, "materials.view")
        rows = (await c.get(f"{API}/materials/lots", headers=viewer, params={"q": name})).json()["data"]
        assert rows and all(x["unit_cost"] is None for x in rows)
        one = (await c.get(f"{API}/materials/lots/{newest['id']}", headers=viewer)).json()["data"]
        assert one["unit_cost"] is None and Decimal(one["stock_qty"]) == 6
        valued = (await c.get(f"{API}/materials/lots/{newest['id']}", headers=_token(w, "materials.view", "inventory.value"))).json()["data"]
        assert Decimal(valued["unit_cost"]) == 80

        # D-067: bad paging refused; sort works.
        for params in ({"page": 0}, {"page": -1}, {"page_size": 0}, {"page_size": 500}):
            assert (await c.get(f"{API}/materials/lots", headers=w.B, params=params)).status_code == 422
        lots = (await c.get(f"{API}/materials/lots", headers=w.B, params={"sort": "lot", "page_size": 200})).json()["data"]
        numbers = [x["lot_number"] for x in lots]
        assert numbers == sorted(numbers)
    _run(check, http=True)

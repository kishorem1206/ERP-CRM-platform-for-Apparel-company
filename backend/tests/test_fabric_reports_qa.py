"""Yarn & fabric reports QA fixes D-054, D-055, D-056, D-060, D-061.

Runs over HTTP with two companies and row-level security on (tests.test_tenant_rls._run).
Run one test at a time: python -m pytest tests/test_fabric_reports_qa.py::<test> -q
"""
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today()


def _token(w, *perms):
    tok = create_access_token({"sub": str(w.b.user), "company_id": str(w.b.company), "email": "t", "permissions": list(perms)})
    return {"Authorization": f"Bearer {tok}"}


def _move(w, product, qty, cost, day):
    return {"product_id": str(product), "warehouse_id": str(w.b.wh), "unit_id": str(w.b.kg),
            "quantity": qty, "unit_cost": cost, "transaction_date": day.isoformat()}


def test_reports_value_every_batch_reconcile_yarn_and_hide_costs():
    async def check(c, conn, w):
        # Fabric: one batch whose item link is blank, as older batches are (D-055).
        r = await c.post(f"{API}/inventory/stock-in", headers=w.B, json=_move(w, w.b.fabric, 10, 100, TODAY))
        assert r.status_code == 201, r.text
        await conn.execute(text("""UPDATE inventory_lots SET product_id = NULL WHERE id IN
            (SELECT lot_id FROM inventory_transactions WHERE company_id = :c AND product_id = :p)"""),
                           {"c": w.b.company, "p": w.b.fabric})
        val = (await c.get(f"{API}/inventory/fabric-reports/fabric_valuation", headers=w.B)).json()["data"]
        mine = [x for x in val["rows"] if x["product_id"] == str(w.b.fabric)]
        assert sum(Decimal(x["qty"]) for x in mine) == 10 and sum(Decimal(x["value"]) for x in mine) == 1000
        batches = (await c.get(f"{API}/inventory/batches", headers=w.B, params={"product_id": str(w.b.fabric)})).json()["data"]
        assert sum(Decimal(b["on_hand"]) for b in batches) == 10

        # Yarn: 20 kg before the period, 5 kg out in it (D-056).
        start = TODAY - timedelta(days=3)
        assert (await c.post(f"{API}/inventory/stock-in", headers=w.B, json=_move(w, w.b.yarn, 20, 50, start - timedelta(days=2)))).status_code == 201
        assert (await c.post(f"{API}/inventory/stock-out", headers=w.B, json=_move(w, w.b.yarn, 5, 0, TODAY))).status_code == 201
        ym = (await c.get(f"{API}/inventory/fabric-reports/yarn_movement", headers=w.B,
                          params={"from_date": start.isoformat(), "to_date": TODAY.isoformat()})).json()["data"]
        row = next(x for x in ym["rows"] if x["product_id"] == str(w.b.yarn))
        q = {k: Decimal(str(row[k])) for k in ("opening_qty", "bought_qty", "other_in_qty", "used_qty", "issued_qty", "other_out_qty", "closing_qty")}
        assert (q["opening_qty"], q["other_out_qty"], q["closing_qty"]) == (20, 5, 15)
        assert q["opening_qty"] + q["bought_qty"] + q["other_in_qty"] - q["used_qty"] - q["issued_qty"] - q["other_out_qty"] == q["closing_qty"]
        assert (Decimal(str(row["opening_value"])), Decimal(str(row["closing_value"]))) == (1000, 750)

        # D-054: no costs without inventory.value, on screen or in files.
        viewer = _token(w, "inventory.view")
        for key in ("fabric_valuation", "yarn_movement", "fabric_by_lot", "fabric_cost_per_kg"):
            d = (await c.get(f"{API}/inventory/fabric-reports/{key}", headers=viewer)).json()["data"]
            assert all(col["type"] != "money" for col in d["columns"]) and all(t["type"] != "money" for t in d["totals"])
            assert not any(k in row for row in d["rows"] for k in ("value", "unit_cost", "closing_value", "net_value", "avg_cost"))
        assert (await c.get(f"{API}/inventory/fabric-reports/fabric_valuation", headers=viewer, params={"format": "xlsx"})).status_code == 200
        owner = (await c.get(f"{API}/inventory/fabric-reports/fabric_valuation", headers=_token(w, "inventory.view", "inventory.value"))).json()["data"]
        assert any(col["type"] == "money" for col in owner["columns"])

        # D-060 / D-061: India-time as-of date, as-of file names, bad formats refused.
        assert val["subtitle"] == f"As of {TODAY:%d %b %Y}"
        x = await c.get(f"{API}/inventory/fabric-reports/fabric_valuation", headers=w.B, params={"format": "xlsx"})
        assert f"_as_of_{TODAY:%Y%m%d}.xlsx" in x.headers["content-disposition"]
        assert (await c.get(f"{API}/inventory/fabric-reports/fabric_valuation", headers=w.B, params={"format": "csv"})).status_code == 422
    _run(check, http=True)

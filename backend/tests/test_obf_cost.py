"""Order Booking Form, phase 6: cost per SKU, margin, shortage, work copy.

Cost per SKU, first that applies: the stock the line would take (FIFO, at
each batch's cost), the SKU's latest batch with a cost, its cost price, the
product's. Margin is the line's taxable value less its cost; free lines are
all cost. Costs need inventory.value. Shortage is what each line still needs
against stock not held by other open order forms. The work copy prints the
order without prices.

Run: python -m pytest tests/test_obf_cost.py -q
"""
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import text

import app.services.packing_slip as packing_slip
from app.core.security import create_access_token
from app.services.order_costing import margins, sku_costs
from tests.test_tenant_rls import API, _run, _session

D = Decimal
SALES = ["sales.view", "sales.create", "sales.edit"]


def _token(user, company, perms):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": perms})
    return {"Authorization": f"Bearer {tok}"}


def test_margins_free_lines_and_below_cost():
    lines = [{"quantity": 10, "taxable_amount": D("1000"), "is_free": False},
             {"quantity": 4, "taxable_amount": D("150"), "is_free": False},
             {"quantity": 2, "taxable_amount": D("0"), "is_free": True},
             {"quantity": 1, "taxable_amount": D("99"), "is_free": False}]
    costs = [{"unit_cost": D("60"), "source": "stock"}, {"unit_cost": D("40"), "source": "cost_price"},
             {"unit_cost": D("5"), "source": "last_purchase"}, {"unit_cost": None, "source": None}]
    m = margins(lines, costs)
    assert [r["margin"] for r in m["lines"]] == [D("400"), D("-10"), D("-10"), None]
    assert [r["below_cost"] for r in m["lines"]] == [False, True, False, False]   # free goods aren't "below cost"
    assert m["lines"][0]["margin_pct"] == D("40.00") and m["lines"][2]["margin_pct"] is None
    assert (m["cost_amount"], m["sale_amount"], m["margin"]) == (D("770"), D("1150"), D("380"))
    assert m["margin_pct"] == D("33.04") and m["unknown_lines"] == 1 and m["below_cost_lines"] == 1


def test_cost_shortage_and_work_copy(monkeypatch):
    rendered = {}

    class FakeHTML:
        def __init__(self, string):
            rendered["html"] = string

        def write_pdf(self):
            return b"%PDF-1.4 work copy"
    monkeypatch.setattr(packing_slip, "HTML", FakeHTML)

    async def check(c, conn, w):
        co, tag = w.b.company, uuid.uuid4().hex[:5].upper()
        unit = w.b.kg
        h = _token(w.b.user, co, SALES + ["inventory.value"])
        h_plain = _token(w.b.user, co, SALES)
        ids = {}

        async def ins(table, ref, **cols):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                f"INSERT INTO {table} (id, company_id, {', '.join(cols)}) VALUES (:id, :co, {', '.join(':' + k for k in cols)})"),
                {"id": ids[ref], "co": co, **cols})
        await ins("sizes", "s", name=f"S{tag}", sort_order=1)
        await ins("sizes", "m", name=f"M{tag}", sort_order=2)
        await ins("sizes", "l", name=f"L{tag}", sort_order=3)
        await ins("sizes", "xl", name=f"X{tag}", sort_order=4)
        await ins("colours", "red", name=f"Red{tag}")
        await ins("products", "tee", code=f"CT{tag}", name=f"Cost Tee {tag}", product_type="finished_good",
                  unit_id=unit, is_active=True, cost_price=25)
        await ins("products", "bare", code=f"CB{tag}", name=f"Cost Bare {tag}", product_type="finished_good",
                  unit_id=unit, is_active=True)
        await ins("styles", "style", code=f"ST{tag}", name=f"Style {tag}", product_id=ids["tee"])

        async def variant(ref, pid, size, cost=None):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO product_variants (id, product_id, sku, colour_id, size_id, cost_price, is_active) "
                "VALUES (:i, :p, :s, :c, :z, :cp, true)"),
                {"i": ids[ref], "p": pid, "s": f"C{ref}-{tag}", "c": ids["red"], "z": ids.get(size), "cp": cost})
        await variant("A", ids["tee"], "s")              # two batches in stock
        await variant("B", ids["tee"], "m")              # batches used up: latest is production
        await variant("C", ids["tee"], "l", cost=30)    # only its own cost price
        await variant("P", ids["tee"], "xl")             # falls back to the product's cost price
        await variant("E", ids["bare"], None)            # nothing at all

        async def batch(vid, cost, qty, day, source="purchase", left=None):
            lot = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO inventory_lots (id, company_id, lot_number, material_type, product_id, variant_id, unit_cost, "
                "source_type, received_date) VALUES (:i, :c, :n, 'finished_good', :p, :v, :u, :s, :d)"),
                {"i": lot, "c": co, "n": f"L{uuid.uuid4().hex[:8]}", "p": ids["tee"], "v": ids[vid], "u": cost, "s": source, "d": date.fromisoformat(day)})
            for q, direction in ((qty, 1), (qty - (qty if left is None else left), -1)):
                if q:
                    await conn.execute(text(
                        "INSERT INTO inventory_transactions (company_id, transaction_type, material_type, product_id, variant_id, "
                        "warehouse_id, quantity, unit_id, direction, transaction_date, created_by, lot_id, unit_cost) "
                        "VALUES (:c, :t, 'finished_good', :p, :v, :w, :q, :u, :d, CURRENT_DATE, :by, :l, :uc)"),
                        {"c": co, "t": "receipt" if direction == 1 else "issue", "p": ids["tee"], "v": ids[vid], "w": w.b.wh,
                         "q": q, "u": unit, "d": direction, "by": w.b.user, "l": lot, "uc": cost})
        await batch("A", 60, 10, "2026-12-10")
        await batch("A", 50, 10, "2026-12-01")           # older: goes first
        await batch("A", 0, 50, "2026-11-01", left=0)    # no cost: skipped
        await batch("B", 40, 5, "2026-11-01", left=0)
        await batch("B", 70, 5, "2026-12-01", source="production", left=0)
        await batch("B", 0, 2, "2026-12-15", left=0)      # newer, but no cost: not "the latest with a cost"

        # ── Cost per SKU, in order of source ──
        s = _session(conn)
        got = await sku_costs(s, co, [(ids["tee"], ids["A"], D(15)), (ids["tee"], ids["A"], D(5)), (ids["tee"], ids["A"], D(500)),
                                      (ids["tee"], ids["B"], D(3)), (ids["tee"], ids["C"], D(1)), (ids["tee"], ids["P"], D(1)),
                                      (ids["bare"], ids["E"], D(1))])
        assert got == [
            {"unit_cost": D("53.3333"), "source": "stock"},   # 10 at 50 + 5 at 60
            {"unit_cost": D("50.0000"), "source": "stock"},
            {"unit_cost": D("55.0000"), "source": "stock"},     # only 20 in stock: their average
            {"unit_cost": D("70.00"), "source": "last_production"},
            {"unit_cost": D("30.00"), "source": "cost_price"},
            {"unit_cost": D("25.00"), "source": "cost_price"},
            {"unit_cost": None, "source": None},
        ], got
        # Another company's batches and prices count for nothing.
        assert (await sku_costs(s, w.a_company, [(ids["tee"], ids["A"], D(1))])) == [{"unit_cost": None, "source": None}]

        # ── Margin on the form's preview, only with inventory.value ──
        cust = (await c.post(f"{API}/sales/customers", headers=h, json={"code": f"K{tag}", "legal_name": f"QA Cost {tag}"})).json()["data"]["id"]

        def ln(ref, q, price, **kw):
            return {"product_id": str(ids["tee"]), "variant_id": str(ids[ref]), "unit_id": str(unit), "quantity": q,
                    "unit_price": price, "gst_rate": 5, **kw}
        items = [ln("A", 15, 80), ln("B", 3, 60), ln("C", 2, 0, is_free=True)]
        body = {"customer_id": cust, "order_date": "2026-12-21", "items": items, "charges": [{"name": "Trade", "pct": 10}]}
        r = await c.post(f"{API}/sales/orders/totals", headers=h, json=body)
        assert r.status_code == 200, r.text
        m = r.json()["data"]["costs"]
        # A: 1,200 less 10% = 1,080 vs 800 cost; B: 180 less 10% = 162 vs 210, below cost; C free: 60 of cost.
        assert [D(x["margin"]) for x in m["lines"]] == [D("280.00"), D("-48.00"), D("-60.00")]
        assert [x["below_cost"] for x in m["lines"]] == [False, True, False]
        assert D(m["margin"]) == D("172.00") and D(m["cost_amount"]) == D("1070.00") and m["below_cost_lines"] == 1
        r = await c.post(f"{API}/sales/orders/totals", headers=h_plain, json=body)
        assert r.status_code == 200 and r.json()["data"]["costs"] is None

        # ── Saved order: costing endpoint ──
        r = await c.post(f"{API}/sales/orders", headers=h, json={**body, "customer_po_number": f"CPO-{tag}",
                                                                  "expected_delivery": "2026-12-30", "notes": "Pack in poly bags"})
        assert r.status_code == 201, r.text
        so = r.json()["data"]
        r = await c.get(f"{API}/sales/orders/{so['id']}/costing", headers=h)
        assert r.status_code == 200 and D(r.json()["data"]["margin"]) == D("172.00")
        assert [x["so_item_id"] for x in r.json()["data"]["lines"]] == [i["id"] for i in so["items"]]
        assert (await c.get(f"{API}/sales/orders/{so['id']}/costing", headers=h_plain)).status_code == 403

        # ── Shortage: A has 20; two other open orders hold 23 of it ──
        other = await c.post(f"{API}/sales/orders", headers=h, json={"customer_id": cust, "order_date": "2026-12-21",
                                                                     "customer_po_number": f"OPO-{tag}", "items": [ln("A", 8, 80)]})
        assert other.status_code == 201, other.text
        r = await c.post(f"{API}/sales/orders", headers=h, json={"customer_id": cust, "order_date": "2026-12-21",
                                                                 "customer_po_number": f"SPO-{tag}", "items": [ln("A", 10, 80), ln("A", 12, 80), ln("B", 4, 60)]})
        sh_so = r.json()["data"]
        r = await c.get(f"{API}/sales/orders/{sh_so['id']}/shortage", headers=h_plain)
        assert r.status_code == 200, r.text
        sh = r.json()["data"]
        # Free for it: 20 in stock less 8 held by OPO and 15 by CPO = 0 -> all of A short; B has none.
        assert [(D(x["left"]), D(x["held_by_others"]), D(x["short"])) for x in sh["lines"]] == [
            (D(10), D(23), D(10)), (D(12), D(23), D(12)), (D(4), D(3), D(4))]
        prod = sh["products"][0]
        assert len(sh["products"]) == 1 and D(prod["short"]) == 26 and prod["style_id"] == str(ids["style"])
        assert {x["size_id"]: D(x["short"]) for x in prod["sizes"]} == {str(ids["s"]): D(22), str(ids["m"]): D(4)}
        # Cancel the other two: now 20 is free, shared by the two A lines, first line first.
        for o in (other.json()["data"], so):
            assert (await c.post(f"{API}/sales/orders/{o['id']}/cancel", headers=h)).status_code == 200
        sh = (await c.get(f"{API}/sales/orders/{sh_so['id']}/shortage", headers=h)).json()["data"]
        assert [D(x["short"]) for x in sh["lines"]] == [D(0), D(2), D(4)]
        assert (await c.get(f"{API}/sales/orders/{sh_so['id']}/shortage", headers=w.A)).status_code == 404

        # ── Work copy: no prices ──
        r = await c.get(f"{API}/sales/orders/{sh_so['id']}/work-copy", headers=h_plain)
        assert r.status_code == 200 and r.content.startswith(b"%PDF"), r.text[:200]
        assert f'WorkCopy_SPO-{tag}.pdf' in r.headers["content-disposition"]
        html = rendered["html"]
        assert f"SPO-{tag}" in html and f"Cost Tee {tag}" in html and f"S{tag}-22" in html and f"M{tag}-4" in html
        assert ">All<" in html                                   # nothing packed yet: all of it is left
        assert "₹" not in html and "Rate" not in html and "Amount" not in html and ">80<" not in html
        assert (await c.get(f"{API}/sales/orders/{sh_so['id']}/work-copy", headers=w.A)).status_code == 404
    _run(check, http=True)

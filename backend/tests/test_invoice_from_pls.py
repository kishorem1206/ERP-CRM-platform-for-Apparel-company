"""Invoices from packing lists (097).

An invoice bills one or more packing lists (bundles) of one customer, from
any of its order forms. Each line is billed at its order line's rate with the
order form's discounts carried pro rata; a discount % per line and the
invoice's other entries come off before tax; GST per line; the total rounded
to the rupee. A packing list is billed once - by this kind of invoice, by its
own challan invoice or by its order's whole invoice. Billed packing lists
leave the pending list. Order form advances and money received with the
invoice settle it.

Run: python -m pytest tests/test_invoice_from_pls.py -q
"""
import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

D = Decimal
TODAY = business_today()
PERMS = ["sales.view", "sales.create", "sales.edit", "inventory.view", "inventory.receive", "finance.view", "finance.create"]


def _token(user, company):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": PERMS})
    return {"Authorization": f"Bearer {tok}"}


def test_invoice_from_packing_lists():
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:5].upper()
        co = w.b.company
        await conn.execute(text("UPDATE companies SET state_code = 33 WHERE id = :c"), {"c": co})
        unit = w.b.kg
        ids = {}

        async def ins(table, ref, **cols):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                f"INSERT INTO {table} (id, company_id, {', '.join(cols)}) VALUES (:id, :co, {', '.join(':' + k for k in cols)})"),
                {"id": ids[ref], "co": co, **cols})
        await ins("colours", "red", name=f"Red{tag}")
        await ins("sizes", "s", name=f"S{tag}"[:20], sort_order=1)
        await ins("sizes", "m", name=f"M{tag}"[:20], sort_order=2)
        await ins("products", "tee", code=f"IVT{tag}", name=f"IV Tee {tag}", product_type="finished_good", unit_id=unit, is_active=True)
        await ins("products", "bag", code=f"IVB{tag}", name=f"IV Bag {tag}", product_type="finished_good", unit_id=unit, is_active=True)
        for ref, size in (("RS", "s"), ("RM", "m")):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO product_variants (id, product_id, sku, colour_id, size_id, is_active) VALUES (:i, :p, :s, :c, :z, true)"),
                {"i": ids[ref], "p": ids["tee"], "s": f"IV-{ref}-{tag}", "c": ids["red"], "z": ids[size]})
        for pid, vid in ((ids["tee"], ids["RS"]), (ids["tee"], ids["RM"]), (ids["bag"], None)):
            r = await c.post(f"{API}/inventory/stock-in", headers=h, json={
                "product_id": str(pid), "variant_id": str(vid) if vid else None, "warehouse_id": str(w.b.wh),
                "unit_id": str(unit), "quantity": 50, "transaction_date": TODAY.isoformat(), "material_type": "finished_good"})
            assert r.status_code == 201, r.text

        async def customer(name):
            r = await c.post(f"{API}/sales/customers", headers=h, json={"code": f"I{uuid.uuid4().hex[:6]}", "legal_name": name})
            return r.json()["data"]["id"]
        cust, other = await customer(f"QA IV {tag}"), await customer(f"QA IV other {tag}")
        await conn.execute(text("UPDATE customers SET credit_days = 15 WHERE id = :c"), {"c": cust})
        far = uuid.uuid4()
        await conn.execute(text(
            "INSERT INTO customer_addresses (id, customer_id, address_type, line1, city, state, state_code, country, is_default) VALUES "
            "(gen_random_uuid(), :c, 'billing', '1 Mill Road', 'Tiruppur', 'Tamil Nadu', 33, 'India', true), "
            "(:f, :c, 'billing', '9 Market St', 'Bengaluru', 'Karnataka', 29, 'India', false)"), {"c": cust, "f": far})

        def ln(ref, q, price=100, **kw):
            pid = ids["bag"] if ref == "bag" else ids["tee"]
            return {"product_id": str(pid), "variant_id": None if ref == "bag" else str(ids[ref]), "unit_id": str(unit),
                    "quantity": q, "unit_price": price, "gst_rate": 5, **kw}

        async def order(po, items, cid=cust, **kw):
            r = await c.post(f"{API}/sales/orders", headers=h, json={
                "customer_id": cid, "order_date": TODAY.isoformat(), "customer_po_number": po, "items": items,
                "transport_name": "KPN Parcel", "destination": "Tiruppur", **kw})
            assert r.status_code == 201, r.text
            return r.json()["data"]
        o1 = await order(f"IV1-{tag}", [ln("RS", 10), ln("bag", 1, 0, is_free=True)], charges=[{"name": "Trade", "pct": 10}])
        o2 = await order(f"IV2-{tag}", [ln("RM", 4, 150)], received_amount=100)
        o3 = await order(f"IV3-{tag}", [ln("RS", 1)], cid=other)
        o4 = await order(f"IV4-{tag}", [ln("RM", 2)], ship_to_address_id=str(far))   # IGST
        assert o1["intrastate"] is True and o4["intrastate"] is False

        async def pack(so, parts, weight=None):
            by = {(i["variant_id"] or "bag"): i for i in so["items"]}
            items = [{"so_item_id": by[k]["id"], "product_id": by[k]["product_id"], "variant_id": by[k]["variant_id"],
                      "quantity": q} for k, q in parts]
            r = await c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY.isoformat(),
                "items": items, **({"gross_weight": weight} if weight is not None else {})})
            assert r.status_code == 201, r.text
            return r.json()["data"]
        pa = await pack(o1, [(str(ids["RS"]), 6), ("bag", 1)], weight=40)
        pb = await pack(o2, [(str(ids["RM"]), 4)], weight=20)
        pc = await pack(o1, [(str(ids["RS"]), 4)])
        px = await pack(o3, [(str(ids["RS"]), 1)])
        pd = await pack(o4, [(str(ids["RM"]), 2)])

        # Pending: the customer's packing lists not yet invoiced.
        pend = f"{API}/sales/invoices/pending-packing-lists"
        r = await c.get(pend, params={"customer_id": cust}, headers=h)
        assert r.status_code == 200, r.text
        rows = {x["id"]: x for x in r.json()["data"]}
        assert set(rows) == {pa["id"], pb["id"], pc["id"], pd["id"]}
        assert D(rows[pa["id"]]["qty"]) == 7 and D(rows[pa["id"]]["bundle_weight_kg"]) == 40
        assert rows[pb["id"]]["customer_po_number"] == f"IV2-{tag}"

        rs_line = next(i for i in pa["items"] if i["variant_id"] == str(ids["RS"]))
        bag_line = next(i for i in pa["items"] if i["variant_id"] is None)
        body = {"customer_id": cust, "delivery_ids": [pb["id"], pa["id"]], "invoice_date": TODAY.isoformat(),
                "line_discounts": [{"delivery_item_id": rs_line["id"], "discount_pct": 5}],
                "charges": [{"name": "Open discount", "amount": 50}], "lr_number": "LR-77", "vehicle_number": "TN39AB1234"}
        r = await c.post(f"{API}/sales/invoices/from-packing-lists/preview", headers=h, json=body)
        assert r.status_code == 200, r.text
        p = r.json()["data"]
        # RS: 6 at 100 = 600; the order's 10% leaves 540; 5% here leaves 513.
        # RM: 4 at 150 = 600. Open discount 50 over 513 + 600: 23.05 / 26.95.
        by = {i["delivery_item_id"]: i for i in p["items"]}
        rs = by[rs_line["id"]]
        assert (D(rs["gross_amount"]), D(rs["order_discount_amount"]), D(rs["discount_amount"]),
                D(rs["charge_share_amount"]), D(rs["taxable_amount"])) == (600, 60, 27, D("23.05"), D("489.95"))
        assert D(by[bag_line["id"]]["taxable_amount"]) == 0 and by[bag_line["id"]]["is_free"] is True
        assert D(by[bag_line["id"]]["cgst_amount"]) == 0
        assert D(p["taxable_amount"]) == D("1063.00")
        assert D(p["cgst_amount"]) == D(p["sgst_amount"]) == D("26.58") and D(p["igst_amount"]) == 0
        assert D(p["subtotal"]) == 1200 and D(p["discount_amount"]) == 137
        assert D(p["total_amount"]) == 1116 and D(p["round_off"]) == D("-0.16")
        assert p["bundles"] == 2 and D(p["total_weight_kg"]) == 60 and D(p["total_qty"]) == 11
        assert p["buyer_pos"] == [f"IV1-{tag}", f"IV2-{tag}"]          # packing lists oldest first
        assert p["due_date"] == (TODAY + timedelta(days=15)).isoformat()
        assert D(p["advances_available"]) == 100
        assert p["items"][0]["sku"] and p["transport_name"] == "KPN Parcel"

        # Refused: a free line with a discount, another customer's packing
        # list, mixed GST, a line not on the packing lists.
        bad = {**body, "line_discounts": [{"delivery_item_id": bag_line["id"], "discount_pct": 5}]}
        r = await c.post(f"{API}/sales/invoices/from-packing-lists/preview", headers=h, json=bad)
        assert r.status_code == 422 and r.json()["error"]["code"] == "FREE_LINE", r.text
        r = await c.post(f"{API}/sales/invoices/from-packing-lists/preview", headers=h, json={**body, "delivery_ids": [pa["id"], px["id"]]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "WRONG_CUSTOMER", r.text
        r = await c.post(f"{API}/sales/invoices/from-packing-lists/preview", headers=h,
                         json={**body, "delivery_ids": [pc["id"], pd["id"]], "line_discounts": []})
        assert r.status_code == 422 and r.json()["error"]["code"] == "MIXED_TAX", r.text
        r = await c.post(f"{API}/sales/invoices/from-packing-lists/preview", headers=h, json={**body, "delivery_ids": [pb["id"]]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "BAD_LINE", r.text

        # Save, with 200 received in cash: the order advance (100) goes first.
        r = await c.post(f"{API}/sales/invoices/from-packing-lists", headers=h,
                         json={**body, "received_amount": 200, "received_mode": "cash"})
        assert r.status_code == 201, r.text
        inv = r.json()["data"]
        assert inv["source"] == "packing_lists" and inv["sales_order_id"] is None and inv["delivery_id"] is None
        assert D(inv["total_amount"]) == 1116 and D(inv["paid_amount"]) == 300 and D(inv["balance_amount"]) == 816
        assert inv["status"] == "partial" and inv["lr_number"] == "LR-77" and inv["bundles"] == 2
        assert len(inv["items"]) == 3 and len(inv["charges"]) == 1 and D(inv["charges"][0]["applied_amount"]) == 50
        assert {x["id"] for x in inv["packing_lists"]} == {pa["id"], pb["id"]}
        assert sum(D(i["taxable_amount"]) for i in inv["items"]) == D(inv["taxable_amount"])
        got = (await c.get(f"{API}/sales/invoices/{inv['id']}", headers=h)).json()["data"]
        assert got["items"][0]["delivery_number"] and got["buyer_pos"] == [f"IV1-{tag}", f"IV2-{tag}"]
        r = await c.get(f"{API}/documents/invoices/{inv['id']}/pdf", headers=h)
        assert r.status_code == 200 and r.content[:4] == b"%PDF", r.text[:300]

        # Billed once: gone from pending, refused again by any route.
        r = await c.get(pend, params={"customer_id": cust}, headers=h)
        assert {x["id"] for x in r.json()["data"]} == {pc["id"], pd["id"]}
        r = await c.post(f"{API}/sales/invoices/from-packing-lists", headers=h, json={**body, "delivery_ids": [pa["id"]],
                                                                                     "line_discounts": [], "charges": []})
        assert r.status_code == 422 and r.json()["error"]["code"] == "ALREADY_INVOICED", r.text
        r = await c.post(f"{API}/sales/invoices", headers=h, json={"delivery_id": pa["id"], "invoice_date": TODAY.isoformat()})
        assert r.status_code == 422 and r.json()["error"]["code"] == "ALREADY_INVOICED", r.text
        r = await c.post(f"{API}/sales/invoices", headers=h, json={"sales_order_id": o1["id"], "invoice_date": TODAY.isoformat()})
        assert r.status_code == 422 and r.json()["error"]["code"] == "ALREADY_INVOICED", r.text
        # A challan invoice's packing list isn't offered again either.
        r = await c.post(f"{API}/sales/invoices", headers=h, json={"delivery_id": pd["id"], "invoice_date": TODAY.isoformat()})
        assert r.status_code == 201, r.text
        r = await c.get(pend, params={"customer_id": cust}, headers=h)
        assert {x["id"] for x in r.json()["data"]} == {pc["id"]}

        # The packing list shows its invoice; the list filters by billing.
        d = (await c.get(f"{API}/sales/deliveries/{pa['id']}", headers=h)).json()["data"]
        assert d["invoice_number"] == inv["invoice_number"]
        r = await c.get(f"{API}/sales/deliveries", headers=h, params={"billing": "pending", "page_size": 200})
        pending_ids = {x["id"] for x in r.json()["data"]}
        assert pc["id"] in pending_ids and pa["id"] not in pending_ids
        r = await c.get(f"{API}/sales/deliveries", headers=h, params={"billing": "invoiced", "page_size": 200})
        rows = {x["id"]: x for x in r.json()["data"]}
        assert pa["id"] in rows and rows[pa["id"]]["invoiced"] is True
        so1 = (await c.get(f"{API}/sales/orders/{o1['id']}", headers=h)).json()["data"]
        assert D(so1["invoiced_amount"]) > 0

        # An order billed both ways: once the other packing list has its own
        # challan invoice, the one on the packing-list invoice is still refused.
        r = await c.post(f"{API}/sales/invoices", headers=h, json={"delivery_id": pc["id"], "invoice_date": TODAY.isoformat()})
        assert r.status_code == 201, r.text
        r = await c.post(f"{API}/sales/invoices", headers=h, json={"delivery_id": pa["id"], "invoice_date": TODAY.isoformat()})
        assert r.status_code == 422 and r.json()["error"]["code"] == "ALREADY_INVOICED", r.text
        assert (await c.get(pend, params={"customer_id": cust}, headers=h)).json()["data"] == []

        # Another company sees none of it.
        assert (await c.get(pend, params={"customer_id": cust}, headers=w.A)).status_code == 404
        r = await c.post(f"{API}/sales/invoices/from-packing-lists/preview", headers=w.A, json=body)
        assert r.status_code == 404
        assert (await c.get(f"{API}/sales/invoices/{inv['id']}", headers=w.A)).status_code == 404

    _run(check, http=True)

"""Order Booking Form, phase 5: packing lists.

A packing list is a delivery challan made from one of the customer's open
order forms (not closed, not invoiced as a whole). Only what is packed leaves
stock; the rest stays open, unless the packing list marks the order form
completed, which closes the rest so it no longer counts as committed or shows
for packing. The print groups the lines by product and colour with the sizes
summed up. An invoice from a packing list carries its share of the order's
discounts and is rounded to the rupee.

Run: python -m pytest tests/test_packing_list.py -q
"""
import uuid
from decimal import Decimal

from sqlalchemy import text

from app.core.security import create_access_token
from app.services.packing_slip import packing_groups
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

D = Decimal
TODAY = business_today().isoformat()
PERMS = ["sales.view", "sales.create", "sales.edit", "inventory.view", "inventory.receive"]


def _token(user, company):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": PERMS})
    return {"Authorization": f"Bearer {tok}"}


def test_packing_groups_sum_sizes_in_order():
    lines = [
        {"product_name": "Tee", "colour": "Red", "size": "M", "size_order": 2, "qty": D("6"), "unit": "pcs", "boxes": D("0.6")},
        {"product_name": "Tee", "colour": "Red", "size": "S", "size_order": 1, "qty": D("9"), "unit": "pcs", "boxes": D("0.9")},
        {"product_name": "Tee", "colour": "Blue", "size": "S", "size_order": 1, "qty": D("4"), "unit": "pcs", "boxes": None},
        {"product_name": "Bag", "colour": None, "size": None, "qty": D("2"), "unit": "pcs", "boxes": None, "is_free": True, "sku": "BAG1"},
        {"product_name": "Tee", "colour": "Red", "size": "S", "size_order": 1, "qty": D("1"), "unit": "pcs", "boxes": D("0.1")},
        {"product_name": "Tee", "colour": "Red", "size": "S", "size_order": 1, "qty": D("3"), "unit": "pcs", "boxes": None, "is_free": True},
    ]
    g = packing_groups(lines)
    assert [(x["product"], x["colour"], x["sizes"], x["qty"], x["boxes"], x["free"]) for x in g] == [
        ("Bag", None, "", "2", None, True),
        ("Tee", "Blue", "S-4", "4", None, False),
        ("Tee", "Red", "S-10, M-6", "16", "1.6", False),
        ("Tee", "Red", "S-3", "3", None, True),
    ]
    assert g[0]["sku"] == "BAG1"


def test_packing_lists_from_open_order_forms():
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
        await ins("colours", "blue", name=f"Blue{tag}")
        await ins("sizes", "s", name=f"S{tag}"[:20], sort_order=1)
        await ins("sizes", "m", name=f"M{tag}"[:20], sort_order=2)
        await ins("products", "tee", code=f"PLT{tag}", name=f"PL Tee {tag}", product_type="finished_good", unit_id=unit, is_active=True)
        await ins("products", "bag", code=f"PLB{tag}", name=f"PL Bag {tag}", product_type="finished_good", unit_id=unit, is_active=True)
        for ref, colour, size in (("RS", "red", "s"), ("RM", "red", "m"), ("BS", "blue", "s")):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO product_variants (id, product_id, sku, colour_id, size_id, is_active) VALUES (:i, :p, :s, :c, :z, true)"),
                {"i": ids[ref], "p": ids["tee"], "s": f"PL-{ref}-{tag}", "c": ids[colour], "z": ids[size]})
        for pid, vid in ((ids["tee"], ids["RS"]), (ids["tee"], ids["RM"]), (ids["tee"], ids["BS"]), (ids["bag"], None)):
            r = await c.post(f"{API}/inventory/stock-in", headers=h, json={
                "product_id": str(pid), "variant_id": str(vid) if vid else None, "warehouse_id": str(w.b.wh),
                "unit_id": str(unit), "quantity": 30, "transaction_date": TODAY, "material_type": "finished_good"})
            assert r.status_code == 201, r.text

        async def customer(name):
            return (await c.post(f"{API}/sales/customers", headers=h, json={"code": f"P{uuid.uuid4().hex[:6]}", "legal_name": name})).json()["data"]["id"]
        cust, other = await customer(f"QA PL {tag}"), await customer(f"QA PL other {tag}")
        ship = uuid.uuid4()
        await conn.execute(text(
            "INSERT INTO customer_addresses (id, customer_id, address_type, line1, city, state, state_code, country, is_default) VALUES "
            "(gen_random_uuid(), :c, 'billing', '1 Mill Road', 'Tiruppur', 'Tamil Nadu', 33, 'India', true), "
            "(:s, :c, 'shipping', '9 Market St', 'Bengaluru', 'Karnataka', 29, 'India', false)"), {"c": cust, "s": ship})

        def ln(ref, q, price=100, **kw):
            pid = ids["bag"] if ref == "bag" else ids["tee"]
            return {"product_id": str(pid), "variant_id": None if ref == "bag" else str(ids[ref]), "unit_id": str(unit),
                    "quantity": q, "unit_price": price, "gst_rate": 5, **({"pieces_per_box": 10} if ref != "bag" else {}), **kw}

        async def order(po, items, cid=cust, **kw):
            r = await c.post(f"{API}/sales/orders", headers=h, json={
                "customer_id": cid, "order_date": TODAY, "customer_po_number": po, "items": items,
                "transport_name": "KPN Parcel", "destination": "Bengaluru", **kw})
            assert r.status_code == 201, r.text
            return r.json()["data"]
        o1 = await order(f"PL1-{tag}", [ln("RS", 9), ln("RM", 10), ln("BS", 5), ln("bag", 2, 0, is_free=True)],
                         charges=[{"name": "Trade", "pct": 10}], ship_to_address_id=str(ship))
        o2 = await order(f"PL2-{tag}", [ln("RS", 3)])
        r = await c.post(f"{API}/sales/invoices", headers=h, json={"sales_order_id": o2["id"], "invoice_date": TODAY})
        assert r.status_code == 201, r.text                     # invoiced whole: not for packing
        o3 = await order(f"PL3-{tag}", [ln("RS", 1)])
        assert (await c.post(f"{API}/sales/orders/{o3['id']}/cancel", headers=h)).status_code == 200
        await order(f"PL4-{tag}", [ln("RS", 1)], cid=other)
        o5 = await order(f"PL5-{tag}", [ln("BS", 2)])           # nothing packed yet

        # Only the customer's open order forms that aren't invoiced whole.
        url = f"{API}/sales/orders/open-for-packing"
        r = await c.get(url, params={"customer_id": cust}, headers=h)
        assert r.status_code == 200, r.text
        rows = {x["customer_po_number"]: x for x in r.json()["data"]}
        assert set(rows) == {f"PL1-{tag}", f"PL5-{tag}"}, set(rows)
        assert D(rows[f"PL1-{tag}"]["qty_left"]) == 26 and D(rows[f"PL1-{tag}"]["boxes_left"]) == D("2.4")
        assert rows[f"PL1-{tag}"]["transport_name"] == "KPN Parcel"

        line = {i["variant_id"] or "bag": i for i in o1["items"]}

        def item(ref, q):
            it = line["bag" if ref == "bag" else str(ids[ref])]
            return {"so_item_id": it["id"], "product_id": it["product_id"], "variant_id": it["variant_id"], "quantity": q}

        def pack(so, items, **kw):
            return c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
                "transporter": "KPN Parcel", "destination": "Bengaluru", "items": items, **kw})

        async def committed(ref):
            r = await c.get(f"{API}/sales/orders/stock-check", headers=h, params={
                "product_id": str(ids["tee"]), "variant_id": str(ids[ref]), "quantity": 1})
            return D(r.json()["data"]["committed_quantity"])
        bs_before = await committed("BS")

        # First packing list: S 9, M 6 and the free bag; Blue left for later.
        r = await pack(o1, [item("RS", 9), item("RM", 6), item("bag", 2)])
        assert r.status_code == 201, r.text
        pl1 = r.json()["data"]
        assert pl1["destination"] == "Bengaluru" and pl1["sales_order_po"] == f"PL1-{tag}"
        so = (await c.get(f"{API}/sales/orders/{o1['id']}", headers=h)).json()["data"]
        assert so["status"] == "partial" and so["closed_short_at"] is None
        rows = {x["customer_po_number"]: x for x in (await c.get(url, params={"customer_id": cust}, headers=h)).json()["data"]}
        assert D(rows[f"PL1-{tag}"]["qty_left"]) == 9
        stock_rs = (await conn.execute(text(
            "SELECT SUM(quantity * direction) FROM inventory_transactions WHERE variant_id = :v"), {"v": ids["RS"]})).scalar()
        assert D(stock_rs) == 21
        # More than is left is refused.
        r = await pack(o1, [item("RM", 5)])
        assert r.status_code == 422 and r.json()["error"]["code"] == "OVER_DELIVERY"

        # The print: grouped by product and colour, sizes summed, boxes, both addresses.
        r = await c.get(f"{API}/sales/deliveries/{pl1['id']}/packing-slip", headers=h)
        assert r.status_code == 200 and r.content[:4] == b"%PDF" and "PackingList_" in r.headers["content-disposition"]

        # Invoice from the packing list: its share of the 10% discount, rounded to the rupee.
        r = await c.post(f"{API}/sales/invoices", headers=h, json={"delivery_id": pl1["id"], "invoice_date": TODAY})
        assert r.status_code == 201, r.text
        inv = r.json()["data"]
        assert D(inv["taxable_amount"]) == D("1350.00")              # 9 + 6 at 100, less 10%
        assert D(inv["igst_amount"]) == D("67.50") and D(inv["cgst_amount"]) == 0   # shipped to another state
        assert D(inv["total_amount"]) == D("1418") and D(inv["round_off"]) == D("0.50")
        # Billed from a packing list, the rest is still open for packing.
        rows = {x["customer_po_number"]: x for x in (await c.get(url, params={"customer_id": cust}, headers=h)).json()["data"]}
        assert D(rows[f"PL1-{tag}"]["qty_left"]) == 9

        # Second packing list marks the order form completed: the rest is closed.
        assert bs_before - await committed("BS") == 0
        r = await pack(o1, [item("RM", 2)], close_order=True, close_reason="  Buyer doesn't need the rest ")
        assert r.status_code == 201, r.text
        so = (await c.get(f"{API}/sales/orders/{o1['id']}", headers=h)).json()["data"]
        assert so["status"] == "completed" and so["closed_short_at"] and so["close_reason"] == "Buyer doesn't need the rest"
        assert bs_before - await committed("BS") == 5          # Blue S no longer held for it
        rows = {x["customer_po_number"] for x in (await c.get(url, params={"customer_id": cust}, headers=h)).json()["data"]}
        assert rows == {f"PL5-{tag}"}
        r = await pack(o1, [item("BS", 1)])
        assert r.status_code == 422 and r.json()["error"]["code"] == "ORDER_CLOSED"

        # Closing from the order: only once something is packed.
        r = await c.post(f"{API}/sales/orders/{o5['id']}/close", headers=h, json={"reason": "x"})
        assert r.status_code == 422 and r.json()["error"]["code"] == "NOTHING_PACKED"
        o6 = await order(f"PL6-{tag}", [ln("BS", 4, 90)])
        it6 = o6["items"][0]
        r = await pack(o6, [{"so_item_id": it6["id"], "product_id": it6["product_id"], "variant_id": it6["variant_id"], "quantity": 1}])
        assert r.status_code == 201, r.text
        # 90 + 2.25 + 2.25 = 94.50: half a rupee goes up.
        r = await c.post(f"{API}/sales/invoices", headers=h, json={"delivery_id": r.json()["data"]["id"], "invoice_date": TODAY})
        assert r.status_code == 201 and D(r.json()["data"]["total_amount"]) == 95 and D(r.json()["data"]["round_off"]) == D("0.50"), r.text
        r = await c.post(f"{API}/sales/orders/{o6['id']}/close", headers=h, json={"reason": "  Short shipped  "})
        assert r.status_code == 200 and r.json()["data"]["status"] == "completed" and r.json()["data"]["close_reason"] == "Short shipped"
        r = await c.post(f"{API}/sales/orders/{o6['id']}/close", headers=h, json={})
        assert r.status_code == 422 and r.json()["error"]["code"] == "ORDER_CLOSED"

        # Another company sees none of it.
        assert (await c.get(url, params={"customer_id": cust}, headers=w.A)).status_code == 404
        assert (await c.post(f"{API}/sales/orders/{o5['id']}/close", headers=w.A, json={})).status_code == 404
        assert (await c.get(f"{API}/sales/deliveries/{pl1['id']}/packing-slip", headers=w.A)).status_code == 404
    _run(check, http=True)

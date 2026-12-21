"""Order Booking Form, phase 1: the header, price list and tax.

The buyer's PO number is the order form's number (required, unique per
customer among orders that aren't cancelled); ship-to must be the customer's;
price list, agent and commission default from the customer; the tax type is
worked out from the company's and the ship-to's states; HSN comes from the
product master and pieces per box from the style.

Run: python -m pytest tests/test_obf_header.py -q
"""
import uuid
from decimal import Decimal

from sqlalchemy import text

from tests.test_tenant_rls import API, _run


async def _address(conn, customer, kind, state_code, default):
    aid = uuid.uuid4()
    await conn.execute(text(
        "INSERT INTO customer_addresses (id, customer_id, address_type, line1, city, state, state_code, country, is_default) "
        "VALUES (:i, :c, :t, '1 Mill Road', 'Town', 'State', :s, 'India', :d)"),
        {"i": aid, "c": customer, "t": kind, "s": state_code, "d": default})
    return str(aid)


def test_order_form_header_rules():
    async def check(c, conn, w):
        tag = uuid.uuid4().hex[:6]
        await conn.execute(text("UPDATE companies SET state_code = 33 WHERE id = :c"), {"c": w.b.company})

        async def customer(name):
            r = await c.post(f"{API}/sales/customers", json={"code": f"O{uuid.uuid4().hex[:6]}", "legal_name": name}, headers=w.B)
            assert r.status_code == 201, r.text
            return r.json()["data"]["id"]
        c1 = await customer(f"QA OBF Buyer {tag}")
        c2 = await customer(f"QA OBF Other {tag}")
        billing = await _address(conn, c1, "billing", 33, True)
        shipping = await _address(conn, c1, "shipping", 29, False)
        other_addr = await _address(conn, c2, "billing", 33, True)

        # A finished product with variants, an HSN code and a style of 12 pieces a box.
        prod, variant = (await conn.execute(text(
            "SELECT p.id, v.id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c LIMIT 1"), {"c": w.b.company})).first()
        hsn_id, hsn = (await conn.execute(text("SELECT id, hsn FROM hsn_codes ORDER BY hsn LIMIT 1"))).first()
        await conn.execute(text("UPDATE products SET hsn_id = :h WHERE id = :p"), {"h": hsn_id, "p": prod})
        await conn.execute(text("UPDATE styles SET product_id = :p, pieces_per_box = 12 WHERE id = :s"), {"p": prod, "s": w.style})
        unit = (await conn.execute(text(
            "SELECT id FROM units WHERE company_id = :c OR company_id IS NULL LIMIT 1"), {"c": w.b.company})).scalar()

        # Two price lists: wholesale and retail; a bad kind is refused.
        lists = {}
        for kind, price in (("wholesale", 111), ("retail", 222)):
            r = await c.post(f"{API}/sales/price-lists", json={"name": f"QA {kind} {tag}", "kind": kind}, headers=w.B)
            assert r.status_code == 201 and r.json()["data"]["kind"] == kind, r.text
            lists[kind] = r.json()["data"]["id"]
            r = await c.post(f"{API}/sales/price-lists/{lists[kind]}/items",
                             json={"product_id": str(prod), "unit_price": price}, headers=w.B)
            assert r.status_code == 201, r.text
        assert (await c.post(f"{API}/sales/price-lists", json={"name": f"QA bad {tag}", "kind": "bulk"}, headers=w.B)).status_code == 422
        await conn.execute(text(
            "UPDATE customers SET price_list_id = :l, agent_id = :u, agent_commission_percent = 2.5 WHERE id = :c"),
            {"l": lists["wholesale"], "u": w.b.user, "c": c1})

        # What the form fills in for the customer.
        r = await c.get(f"{API}/sales/orders/form-context", params={"customer_id": c1}, headers=w.B)
        assert r.status_code == 200, r.text
        ctx = r.json()["data"]
        assert ctx["price_list_id"] == lists["wholesale"] and ctx["price_list_name"] == f"QA wholesale {tag}"
        assert ctx["agent_id"] == str(w.b.user) and Decimal(ctx["agent_commission_pct"]) == Decimal("2.5")
        assert ctx["ship_to_address_id"] == shipping and ctx["intrastate"] is False and ctx["company_state_code"] == 33
        assert {a["id"] for a in ctx["addresses"]} == {billing, shipping}
        assert any(a["id"] == str(w.b.user) for a in ctx["agents"]) and Decimal(ctx["unpaid_balance"]) == 0

        # Rates: the list given wins over the customer's list.
        res = lambda **p: c.get(f"{API}/sales/price-lists/resolve", params={"product_id": str(prod), **p}, headers=w.B)
        assert Decimal((await res(customer_id=c1)).json()["data"]["unit_price"]) == 111
        assert Decimal((await res(customer_id=c1, price_list_id=lists["retail"])).json()["data"]["unit_price"]) == 222

        url = f"{API}/sales/orders"
        po = f"BPO-{tag}"

        def body(**head):
            line = {"product_id": str(prod), "variant_id": str(variant), "unit_id": str(unit),
                    "quantity": 30, "unit_price": 100, "gst_rate": 5}
            return {"customer_id": c1, "order_date": "2026-12-16", "customer_po_number": po, "items": [line], **head}

        # The buyer PO number is required; dates in order; ship-to must be the customer's.
        no_po = body()
        no_po.pop("customer_po_number")
        for bad in (no_po, body(customer_po_number="   "), body(customer_po_number="P" * 101),
                    body(expected_delivery="2026-12-01"), body(transport_name="T" * 151),
                    body(agent_commission_pct=150)):
            r = await c.post(url, json=bad, headers=w.B)
            assert r.status_code == 422, (bad, r.text[:200])
        r = await c.post(url, json=body(ship_to_address_id=other_addr), headers=w.B)
        assert r.status_code == 422 and "ship-to" in r.text, r.text

        # Defaults: ship-to, interstate tax, price list, agent, HSN, boxes.
        r = await c.post(url, json=body(expected_delivery="2026-12-30"), headers=w.B)
        assert r.status_code == 201, r.text
        o1 = r.json()["data"]
        assert o1["customer_po_number"] == po and o1["ship_to_address_id"] == shipping and o1["ship_to"]
        assert o1["intrastate"] is False and Decimal(o1["igst_amount"]) == Decimal("150") and Decimal(o1["cgst_amount"]) == 0
        assert o1["price_list_id"] == lists["wholesale"] and o1["price_list_name"] == f"QA wholesale {tag}"
        assert o1["agent_id"] == str(w.b.user) and Decimal(o1["agent_commission_pct"]) == Decimal("2.5")
        line = o1["items"][0]
        assert line["hsn_code"] == hsn and line["pieces_per_box"] == 12 and Decimal(line["boxes"]) == Decimal("2.5")
        assert line["line_no"] == 1 and Decimal(o1["total_qty"]) == 30 and Decimal(o1["total_boxes"]) == Decimal("2.5")
        got = (await c.get(f"{url}/{o1['id']}", headers=w.B)).json()["data"]
        assert Decimal(got["invoiced_amount"]) == 0 and got["ship_to"] == o1["ship_to"]

        # The same PO for the same customer (any case) is refused; another customer may use it.
        r = await c.post(url, json=body(customer_po_number=po.lower()), headers=w.B)
        assert r.status_code == 422 and "already booked" in r.text, r.text
        r = await c.post(url, json=body(customer_id=c2, ship_to_address_id=other_addr), headers=w.B)
        assert r.status_code == 201 and r.json()["data"]["intrastate"] is True, r.text

        # Given values win: billing ship-to (same state), retail list, no agent, typed HSN and boxes.
        po2 = f"BPO2-{tag}"
        r = await c.post(url, json=body(
            customer_po_number=po2, ship_to_address_id=billing, price_list_id=lists["retail"], agent_id=None,
            items=[{"product_id": str(prod), "unit_id": str(unit), "quantity": 10, "unit_price": 50,
                    "gst_rate": 5, "hsn_code": "6109", "pieces_per_box": 4, "boxes": 3}]), headers=w.B)
        assert r.status_code == 201, r.text
        o2 = r.json()["data"]
        assert o2["intrastate"] is True and Decimal(o2["cgst_amount"]) == Decimal("12.5") and Decimal(o2["igst_amount"]) == 0
        assert o2["price_list_id"] == lists["retail"] and o2["agent_id"] is None and o2["agent_commission_pct"] is None
        assert o2["items"][0]["hsn_code"] == "6109" and Decimal(o2["items"][0]["boxes"]) == 3
        # Interstate asked for outright.
        r = await c.post(url, json=body(customer_po_number=f"BPO3-{tag}", ship_to_address_id=billing, intrastate=False), headers=w.B)
        assert r.status_code == 201 and r.json()["data"]["intrastate"] is False

        # Edit the header: PO can't be cleared or duplicated; ship-to must be the customer's.
        r = await c.patch(f"{url}/{o1['id']}", json={"customer_po_number": None}, headers=w.B)
        assert r.status_code == 422 and "can't be cleared" in r.text, r.text
        r = await c.patch(f"{url}/{o1['id']}", json={"customer_po_number": po2.upper()}, headers=w.B)
        assert r.status_code == 422 and "already booked" in r.text
        r = await c.patch(f"{url}/{o1['id']}", json={"ship_to_address_id": other_addr}, headers=w.B)
        assert r.status_code == 422 and "ship-to" in r.text
        r = await c.patch(f"{url}/{o1['id']}", json={
            "transport_name": " KVR Transport ", "destination": "Dwarkanagar", "agent_id": None,
            "ship_to_address_id": billing, "expected_delivery": "2027-01-05"}, headers=w.B)
        assert r.status_code == 200, r.text
        e = r.json()["data"]
        assert e["transport_name"] == "KVR Transport" and e["destination"] == "Dwarkanagar"
        assert e["agent_id"] is None and e["agent_commission_pct"] is None and e["agent_name"] is None
        assert e["ship_to_address_id"] == billing and e["intrastate"] is False   # tax type stays as booked
        assert (await c.patch(f"{url}/{o1['id']}", json={"expected_delivery": "2026-12-01"}, headers=w.B)).status_code == 422

        # The next form for the customer offers the last transport and destination.
        ctx = (await c.get(f"{API}/sales/orders/form-context", params={"customer_id": c1}, headers=w.B)).json()["data"]
        assert ctx["transport_name"] == "KVR Transport" and ctx["destination"] == "Dwarkanagar"

        # Search by buyer PO; a cancelled form frees its PO number.
        found = (await c.get(url, params={"search": po, "customer_id": c1}, headers=w.B)).json()["data"]
        assert [o["id"] for o in found] == [o1["id"]]
        assert (await c.get(url, params={"search": "%"}, headers=w.B)).json()["data"] == []
        assert (await c.post(f"{url}/{o1['id']}/cancel", headers=w.B)).status_code == 200
        r = await c.post(url, json=body(), headers=w.B)
        assert r.status_code == 201, r.text

        # The PDF is numbered by the buyer PO.
        r = await c.get(f"{API}/documents/sales-orders/{o2['id']}/pdf", headers=w.B)
        assert r.status_code == 200 and po2 in r.headers["content-disposition"]

        # Another company sees none of it.
        assert (await c.get(f"{API}/sales/orders/form-context", params={"customer_id": c1}, headers=w.A)).status_code == 404
        assert (await c.get(f"{url}/{o2['id']}", headers=w.A)).status_code == 404
        assert (await c.get(f"{API}/sales/price-lists/resolve", params={
            "product_id": str(prod), "price_list_id": lists["retail"]}, headers=w.A)).status_code == 404
        r = await c.post(url, json={**body(customer_po_number=f"X-{tag}"), "customer_id": c1}, headers=w.A)
        assert r.status_code == 404
    _run(check, http=True)

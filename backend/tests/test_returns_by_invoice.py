"""Sales returns against an invoice, with their credit note (100).

Goods come back against one of the invoice's lines. No more can come back
than was invoiced less earlier returns of that line, nor than is left on its
packing-list line. The credit note raised with the return carries the
returned share of each line's taxable value and GST (the last pieces take
what is left, so the credits add up to the line), the invoice's kind of GST,
and the invoice's round-off when the last of the invoice comes back. It
settles what is still owed on the invoice; the rest is credit on account.
Restocked goods go back at the cost they left at.

Run: python -m pytest tests/test_returns_by_invoice.py -q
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


def test_return_against_an_invoice_raises_its_credit_note(monkeypatch):
    from app.api.v1.endpoints import documents
    printed = []

    def fake_render(company, doc):
        printed.append(doc)
        return b"%PDF-1.4 test"
    monkeypatch.setattr(documents, "render_business_document_pdf", fake_render)

    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:5].upper()
        co, unit = w.b.company, w.b.kg
        await conn.execute(text("UPDATE companies SET state_code = 33 WHERE id = :c"), {"c": co})
        ids = {}

        async def ins(table, ref, **cols):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                f"INSERT INTO {table} (id, company_id, {', '.join(cols)}) VALUES (:id, :co, {', '.join(':' + k for k in cols)})"),
                {"id": ids[ref], "co": co, **cols})
        await ins("colours", "red", name=f"Red{tag}")
        await ins("sizes", "s", name=f"S{tag}"[:20], sort_order=1)
        await ins("sizes", "m", name=f"M{tag}"[:20], sort_order=2)
        await ins("products", "tee", code=f"RVT{tag}", name=f"RV Tee {tag}", product_type="finished_good", unit_id=unit, is_active=True)
        await ins("products", "bag", code=f"RVB{tag}", name=f"RV Bag {tag}", product_type="finished_good", unit_id=unit, is_active=True)
        for ref, size in (("RS", "s"), ("RM", "m")):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO product_variants (id, product_id, sku, colour_id, size_id, is_active) VALUES (:i, :p, :s, :c, :z, true)"),
                {"i": ids[ref], "p": ids["tee"], "s": f"RV-{ref}-{tag}", "c": ids["red"], "z": ids[size]})
        for pid, vid, cost in ((ids["tee"], ids["RS"], 40), (ids["tee"], ids["RM"], 55), (ids["bag"], None, 3)):
            r = await c.post(f"{API}/inventory/stock-in", headers=h, json={
                "product_id": str(pid), "variant_id": str(vid) if vid else None, "warehouse_id": str(w.b.wh),
                "unit_id": str(unit), "quantity": 50, "unit_cost": cost,
                "transaction_date": TODAY.isoformat(), "material_type": "finished_good"})
            assert r.status_code == 201, r.text

        r = await c.post(f"{API}/sales/customers", headers=h, json={"code": f"R{uuid.uuid4().hex[:6]}", "legal_name": f"QA RV {tag}"})
        cust = r.json()["data"]["id"]
        far = uuid.uuid4()
        await conn.execute(text(
            "INSERT INTO customer_addresses (id, customer_id, address_type, line1, city, state, state_code, country, is_default) VALUES "
            "(gen_random_uuid(), :c, 'billing', '1 Mill Road', 'Tiruppur', 'Tamil Nadu', 33, 'India', true), "
            "(:f, :c, 'billing', '9 Market St', 'Bengaluru', 'Karnataka', 29, 'India', false)"), {"c": cust, "f": far})

        def ln(ref, q, price=100, **kw):
            pid = ids["bag"] if ref == "bag" else ids["tee"]
            return {"product_id": str(pid), "variant_id": None if ref == "bag" else str(ids[ref]), "unit_id": str(unit),
                    "quantity": q, "unit_price": price, "gst_rate": 5, **kw}

        async def order(po, items, **kw):
            r = await c.post(f"{API}/sales/orders", headers=h, json={
                "customer_id": cust, "order_date": TODAY.isoformat(), "customer_po_number": po, "items": items, **kw})
            assert r.status_code == 201, r.text
            return r.json()["data"]

        async def pack(so, parts):
            by = {(i["variant_id"] or "bag"): i for i in so["items"]}
            r = await c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY.isoformat(),
                "items": [{"so_item_id": by[k]["id"], "product_id": by[k]["product_id"], "variant_id": by[k]["variant_id"],
                           "quantity": q} for k, q in parts]})
            assert r.status_code == 201, r.text
            return r.json()["data"]

        async def invoice(pls, **kw):
            r = await c.post(f"{API}/sales/invoices/from-packing-lists", headers=h, json={
                "customer_id": cust, "delivery_ids": [p["id"] for p in pls], "invoice_date": TODAY.isoformat(), **kw})
            assert r.status_code == 201, r.text
            return r.json()["data"]

        o1 = await order(f"RV1-{tag}", [ln("RS", 10), ln("RM", 4, 150), ln("bag", 1, 0, is_free=True)])
        pa = await pack(o1, [(str(ids["RS"]), 6), (str(ids["RM"]), 4), ("bag", 1)])
        rs_pl = next(i for i in pa["items"] if i["variant_id"] == str(ids["RS"]))
        inv = await invoice([pa], line_discounts=[{"delivery_item_id": rs_pl["id"], "discount_pct": 7}])
        items = {(i["variant_id"] or "bag"): i for i in inv["items"]}
        rs, rm, bag = items[str(ids["RS"])], items[str(ids["RM"])], items["bag"]
        # RS 6 x 100 less 7% = 558; GST 2.5% each = 13.95.
        assert D(rs["taxable_amount"]) == 558 and D(rs["cgst_amount"]) == D("13.95")

        # Found by its buyer PO, its number or its customer.
        for term in (f"RV1-{tag}", inv["invoice_number"], f"QA RV {tag}"):
            r = await c.get(f"{API}/sales/invoices", params={"search": term}, headers=h)
            assert inv["id"] in {x["id"] for x in r.json()["data"]}, term
        assert next(x for x in r.json()["data"] if x["id"] == inv["id"])["buyer_pos"] == [f"RV1-{tag}"]
        r = await c.get(f"{API}/sales/invoices", params={"search": f"nothing-{tag}"}, headers=h)
        assert r.json()["data"] == []

        # What can come back: everything, at first.
        r = await c.get(f"{API}/sales/invoices/{inv['id']}/returnable", headers=h)
        assert r.status_code == 200, r.text
        ret = r.json()["data"]
        left = {x["invoice_item_id"]: x for x in ret["lines"]}
        assert D(left[rs["id"]]["left"]) == 6 and left[rs["id"]]["sku"] == f"RV-RS-{tag}"
        assert left[rs["id"]]["delivery_number"] == pa["delivery_number"] and left[bag["id"]]["is_free"] is True
        assert ret["igst"] is False and D(ret["balance_amount"]) == D(inv["total_amount"])

        url = f"{API}/sales/returns/from-invoice"

        def body(lines, **kw):
            return {"invoice_id": inv["id"], "return_date": TODAY.isoformat(), "reason": "Wrong size",
                    "items": [{"invoice_item_id": i, "quantity": q, "disposition": d} for i, q, d in lines], **kw}

        # 1. Two of the six RS back to stock: a third of the line's value.
        r = await c.post(url, headers=h, json=body([(rs["id"], 2, "usable_stock")]))
        assert r.status_code == 201, r.text
        sr1 = r.json()["data"]
        cn1 = sr1["credit_note"]
        assert sr1["invoice_id"] == inv["id"] and sr1["invoice_number"] == inv["invoice_number"]
        assert sr1["delivery_id"] == pa["id"] and sr1["items"][0]["invoice_item_id"] == rs["id"]
        assert sr1["items"][0]["delivery_item_id"] == rs_pl["id"]
        assert (D(cn1["taxable_amount"]), D(cn1["cgst_amount"]), D(cn1["sgst_amount"]), D(cn1["igst_amount"])) \
            == (186, D("4.65"), D("4.65"), 0)
        assert D(cn1["total_amount"]) == D("195.30") and D(cn1["round_off"]) == 0
        assert D(cn1["applied_amount"]) == D("195.30") and D(cn1["on_account"]) == 0
        got = (await c.get(f"{API}/sales/invoices/{inv['id']}", headers=h)).json()["data"]
        assert D(got["balance_amount"]) == D(inv["total_amount"]) - D("195.30") and got["status"] == "partial"
        # Back at the cost it left at (40), into the packing list's warehouse.
        row = (await conn.execute(text(
            "SELECT quantity, unit_cost, warehouse_id FROM inventory_transactions "
            "WHERE reference_type = 'sales_return' AND reference_id = :r"), {"r": sr1["id"]})).one()
        assert (D(row[0]), D(row[1]), row[2]) == (2, 40, w.b.wh)
        # Both print: the return at its credited value, the note with the goods.
        r = await c.get(f"{API}/documents/returns/{sr1['id']}/pdf", headers=h)
        assert r.status_code == 200, r.text
        doc = printed[-1]
        assert ("Against invoice", inv["invoice_number"]) in doc["meta"]
        assert ("Credit note", cn1["credit_note_number"]) in doc["meta"]
        assert doc["lines"][0]["amount"].endswith("186.00") and doc["lines"][0]["rate"].endswith("93.00")
        assert doc["grand_total"].endswith("195.30")
        r = await c.get(f"{API}/documents/credit-notes/{cn1['id']}/pdf", headers=h)
        assert r.status_code == 200, r.text
        doc = printed[-1]
        assert ("Sales return", sr1["return_number"]) in doc["meta"]
        assert doc["lines"][0]["description"] == f"RV Tee {tag}" and doc["lines"][0]["sub"] == f"SKU RV-RS-{tag}"
        # The credit note lists its return.
        r = await c.get(f"{API}/finance/credit-notes/{cn1['id']}", headers=h)
        assert r.json()["data"]["sales_return_number"] == sr1["return_number"]
        assert D(r.json()["data"]["applied_amount"]) == D("195.30")

        # 2. No more than is left on the line.
        r = await c.post(url, headers=h, json=body([(rs["id"], 5, "usable_stock")]))
        assert r.status_code == 422 and "only 4" in r.text, r.text
        # A challan return of the same packing list counts too.
        r = await c.post(f"{API}/sales/returns", headers=h, json={
            "delivery_id": pa["id"], "return_date": TODAY.isoformat(),
            "items": [{"delivery_item_id": rs_pl["id"], "quantity": 1, "disposition": "usable_stock"}]})
        assert r.status_code == 201, r.text
        ret = (await c.get(f"{API}/sales/invoices/{inv['id']}/returnable", headers=h)).json()["data"]
        line = next(x for x in ret["lines"] if x["invoice_item_id"] == rs["id"])
        assert (D(line["returned"]), D(line["left"])) == (2, 3)
        r = await c.post(url, headers=h, json=body([(rs["id"], 4, "usable_stock")]))
        assert r.status_code == 422 and "only 3" in r.text, r.text

        # 3. Paid in full, then the RM line is scrapped: all of it is credit on account.
        bal = D(got["balance_amount"])
        r = await c.post(f"{API}/finance/payments", headers=h, json={
            "customer_id": cust, "payment_date": TODAY.isoformat(), "amount": str(bal), "payment_mode": "cash",
            "allocations": [{"invoice_id": inv["id"], "allocated_amount": str(bal)}]})
        assert r.status_code == 201, r.text
        r = await c.post(url, headers=h, json=body([(rm["id"], 4, "scrap")]))
        assert r.status_code == 201, r.text
        cn2 = r.json()["data"]["credit_note"]
        assert D(cn2["taxable_amount"]) == D(rm["taxable_amount"]) and D(cn2["applied_amount"]) == 0
        assert D(cn2["on_account"]) == D(cn2["total_amount"]) == D(rm["total_amount"])
        await c.get(f"{API}/documents/credit-notes/{cn2['id']}/pdf", headers=h)
        meta = dict(printed[-1]["meta"])
        assert meta["Settles on the invoice"].endswith("0.00") and meta["Credit on account"].endswith(cn2["total_amount"])
        got = (await c.get(f"{API}/sales/invoices/{inv['id']}", headers=h)).json()["data"]
        assert D(got["balance_amount"]) == 0 and got["status"] == "paid"
        moved = (await conn.execute(text(
            "SELECT count(*) FROM inventory_transactions WHERE reference_type = 'sales_return' AND reference_id = :r"),
            {"r": r.json()["data"]["id"]})).scalar()
        assert moved == 0                                   # scrap never goes back to stock
        # The customer's ledger shows the whole credit.
        r = await c.get(f"{API}/finance/ledger/customer/{cust}", headers=h)
        assert r.status_code == 200, r.text
        credits = [e for e in r.json()["data"] if e["doc_type"] == "CreditNote"]
        assert sum(D(e["credit"]) for e in credits) == D("195.30") + D(cn2["total_amount"])

        # 4. A free line coming back raises no credit note.
        r = await c.post(url, headers=h, json=body([(bag["id"], 1, "usable_stock")]))
        assert r.status_code == 201, r.text
        assert r.json()["data"]["credit_note"] is None

        # 5. A whole IGST invoice back: IGST only, and its round-off on the note.
        o2 = await order(f"RV2-{tag}", [ln("RS", 3, 99.99)], ship_to_address_id=str(far))
        pb = await pack(o2, [(str(ids["RS"]), 3)])
        inv2 = await invoice([pb])
        i2 = inv2["items"][0]
        assert D(inv2["igst_amount"]) > 0 and D(inv2["round_off"]) != 0
        b2 = {"invoice_id": inv2["id"], "return_date": TODAY.isoformat()}
        r = await c.post(url, headers=h, json={**b2, "items": [{"invoice_item_id": i2["id"], "quantity": 1, "disposition": "resale_stock"}]})
        assert r.status_code == 201, r.text
        first = r.json()["data"]["credit_note"]
        assert D(first["round_off"]) == 0 and D(first["cgst_amount"]) == D(first["sgst_amount"]) == 0
        # A packing-list line marked non-returnable can't come back.
        await conn.execute(text("UPDATE delivery_items SET returnable = false WHERE id = :i"), {"i": i2["delivery_item_id"]})
        r = await c.post(url, headers=h, json={**b2, "items": [{"invoice_item_id": i2["id"], "quantity": 2, "disposition": "resale_stock"}]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "NOT_RETURNABLE", r.text
        await conn.execute(text("UPDATE delivery_items SET returnable = true WHERE id = :i"), {"i": i2["delivery_item_id"]})
        r = await c.post(url, headers=h, json={**b2, "items": [{"invoice_item_id": i2["id"], "quantity": 2, "disposition": "resale_stock"}]})
        assert r.status_code == 201, r.text
        last = r.json()["data"]["credit_note"]
        assert D(last["round_off"]) == D(inv2["round_off"])
        assert D(first["taxable_amount"]) + D(last["taxable_amount"]) == D(inv2["taxable_amount"])
        assert D(first["igst_amount"]) + D(last["igst_amount"]) == D(inv2["igst_amount"])
        assert D(first["total_amount"]) + D(last["total_amount"]) == D(inv2["total_amount"])
        got = (await c.get(f"{API}/sales/invoices/{inv2['id']}", headers=h)).json()["data"]
        assert D(got["balance_amount"]) == 0
        r = await c.get(f"{API}/sales/returns", params={"invoice_id": inv2["id"]}, headers=h)
        assert r.json()["meta"]["total"] == 2 and all(x["credit_note"] for x in r.json()["data"])
        r = await c.post(url, headers=h, json={**b2, "items": [{"invoice_item_id": i2["id"], "quantity": 1, "disposition": "scrap"}]})
        assert r.status_code == 422 and "only 0" in r.text, r.text

        # 6. Refusals.
        r = await c.post(url, headers=h, json=body([(i2["id"], 1, "scrap")]))      # another invoice's line
        assert r.status_code == 422 and r.json()["error"]["code"] == "BAD_LINE", r.text
        r = await c.post(url, headers=h, json=body([(rs["id"], 1, "scrap")], return_date=(TODAY - timedelta(days=1)).isoformat()))
        assert r.status_code == 422 and r.json()["error"]["code"] == "BAD_DATE", r.text
        r = await c.post(url, headers=h, json=body([(rs["id"], 1, "scrap"), (rs["id"], 1, "scrap")]))
        assert r.status_code == 422, r.text
        r = await c.post(url, headers=h, json=body([(rs["id"], 0, "scrap")]))
        assert r.status_code == 422, r.text
        old = uuid.uuid4()
        await conn.execute(text(
            "INSERT INTO invoices (id, company_id, invoice_number, customer_id, invoice_date, status, total_amount, "
            "balance_amount, paid_amount, created_at, updated_at) VALUES "
            "(:i, :co, :n, :c, :d, 'unpaid', 100, 100, 0, now(), now())"),
            {"i": old, "co": co, "n": f"OLD-{tag}", "c": cust, "d": TODAY})
        r = await c.post(url, headers=h, json={**body([(rs["id"], 1, "scrap")]), "invoice_id": str(old)})
        assert r.status_code == 422 and r.json()["error"]["code"] == "NO_INVOICE_LINES", r.text

        # 7. Another company sees none of it.
        assert (await c.get(f"{API}/sales/invoices/{inv['id']}/returnable", headers=w.A)).status_code == 404
        r = await c.post(url, headers=w.A, json=body([(rs["id"], 1, "scrap")]))
        assert r.status_code == 404, r.text
        r = await c.get(f"{API}/sales/returns/{sr1['id']}", headers=w.A)
        assert r.status_code == 404

    _run(check, http=True)

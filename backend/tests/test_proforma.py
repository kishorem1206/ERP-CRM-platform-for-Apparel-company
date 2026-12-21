"""Proforma invoices (101).

A proforma is issued for an order form after it is booked, at the order
form's totals, to collect an advance. An order form can have several; a
cancelled or fully sent one can't get one. Money received against a
proforma is a receipt on its order form: it settles the order form's open
invoices at once, else the next invoice takes it. The advances on an order
form never add up to more than its total. The print is the invoice layout,
titled "Proforma invoice", with the bank details, marked not a tax invoice.

Run: python -m pytest tests/test_proforma.py -q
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
PERMS = ["sales.view", "sales.create", "sales.edit", "inventory.view", "inventory.receive", "finance.view",
         "finance.create", "admin.settings"]


def _token(user, company, perms=PERMS):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": perms})
    return {"Authorization": f"Bearer {tok}"}


def test_proforma_and_its_advances(monkeypatch):
    from app.api.v1.endpoints import documents
    from app.services.tax_invoice import render_tax_invoice_html
    printed = []

    def fake_render(**kw):
        printed.append(kw)
        return b"%PDF-1.4 test"
    monkeypatch.setattr(documents, "render_tax_invoice_pdf", fake_render)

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
        await ins("products", "tee", code=f"PFT{tag}", name=f"PF Tee {tag}", product_type="finished_good", unit_id=unit, is_active=True)
        for ref, size in (("RS", "s"), ("RM", "m")):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO product_variants (id, product_id, sku, colour_id, size_id, is_active) VALUES (:i, :p, :s, :c, :z, true)"),
                {"i": ids[ref], "p": ids["tee"], "s": f"PF-{ref}-{tag}", "c": ids["red"], "z": ids[size]})
            r = await c.post(f"{API}/inventory/stock-in", headers=h, json={
                "product_id": str(ids["tee"]), "variant_id": str(ids[ref]), "warehouse_id": str(w.b.wh), "unit_id": str(unit),
                "quantity": 50, "transaction_date": TODAY.isoformat(), "material_type": "finished_good"})
            assert r.status_code == 201, r.text
        r = await c.post(f"{API}/sales/customers", headers=h, json={"code": f"P{uuid.uuid4().hex[:6]}", "legal_name": f"QA PF {tag}"})
        cust = r.json()["data"]["id"]
        await conn.execute(text(
            "INSERT INTO customer_addresses (id, customer_id, address_type, line1, city, state, state_code, country, is_default) "
            "VALUES (gen_random_uuid(), :c, 'billing', '1 Mill Road', 'Tiruppur', 'Tamil Nadu', 33, 'India', true)"), {"c": cust})

        # Bank and cash accounts.
        r = await c.post(f"{API}/admin/bank-accounts", headers=h, json={
            "name": f"Canara {tag}", "kind": "bank", "bank_name": "Canara Bank", "branch": "Tiruppur",
            "account_number": "1234567890", "ifsc": "CNRB0001234", "is_default": True, "show_on_invoice": True})
        assert r.status_code == 201, r.text
        bank = r.json()["data"]["id"]
        accts = (await c.get(f"{API}/admin/bank-accounts", headers=h)).json()["data"]
        cash = next((a["id"] for a in accts if a["kind"] == "cash"), None)
        if cash is None:
            r = await c.post(f"{API}/admin/bank-accounts", headers=h, json={"name": f"Cash {tag}", "kind": "cash"})
            cash = r.json()["data"]["id"]

        def ln(ref, q):
            return {"product_id": str(ids["tee"]), "variant_id": str(ids[ref]), "unit_id": str(unit),
                    "quantity": q, "unit_price": 100, "gst_rate": 5, "hsn_code": "6109"}
        r = await c.post(f"{API}/sales/orders", headers=h, json={
            "customer_id": cust, "order_date": TODAY.isoformat(), "customer_po_number": f"PF1-{tag}",
            "items": [ln("RS", 10), ln("RM", 10)], "charges": [{"name": "Trade", "pct": 10}],
            "received_amount": 100, "receipt_mode": "cash"})
        assert r.status_code == 201, r.text
        so = r.json()["data"]
        assert D(so["taxable_amount"]) == 1800 and D(so["total_amount"]) == 1890

        url = f"{API}/sales/orders/{so['id']}/proformas"
        # 1. Issued at the order form's totals.
        r = await c.post(url, headers=h, json={"proforma_date": TODAY.isoformat(),
                                               "valid_until": (TODAY + timedelta(days=15)).isoformat(),
                                               "advance_requested": 945, "notes": "50% advance please"})
        assert r.status_code == 201, r.text
        pf = r.json()["data"]
        assert pf["proforma_number"].startswith("PI") and pf["status"] == "issued"
        for k in ("subtotal", "discount_amount", "taxable_amount", "cgst_amount", "sgst_amount", "igst_amount",
                  "round_off", "total_amount"):
            assert D(pf[k]) == D(so[k]), k
        assert D(pf["total_qty"]) == 20 and pf["customer_po_number"] == f"PF1-{tag}" and pf["order_number"] == so["order_number"]
        assert D(pf["received_on_order"]) == 100 and D(pf["received_here"]) == 0      # the order form's own advance
        # Several per order form, numbered on.
        r = await c.post(url, headers=h, json={"proforma_date": TODAY.isoformat()})
        assert r.status_code == 201, r.text
        pf2 = r.json()["data"]
        assert int(pf2["proforma_number"][2:]) == int(pf["proforma_number"][2:]) + 1

        # 2. Refusals on issue.
        def refused(r, code):
            assert r.status_code == 422 and r.json()["error"]["code"] == code, r.text
        refused(await c.post(url, headers=h, json={"proforma_date": (TODAY - timedelta(days=1)).isoformat()}), "BAD_DATE")
        refused(await c.post(url, headers=h, json={"proforma_date": (TODAY + timedelta(days=1)).isoformat()}), "BAD_DATE")
        refused(await c.post(url, headers=h, json={"proforma_date": TODAY.isoformat(), "advance_requested": 1891}), "ADVANCE_TOO_HIGH")
        r = await c.post(url, headers=h, json={"proforma_date": TODAY.isoformat(),
                                               "valid_until": (TODAY - timedelta(days=1)).isoformat()})
        assert r.status_code == 422, r.text
        r = await c.post(f"{API}/sales/orders", headers=h, json={
            "customer_id": cust, "order_date": TODAY.isoformat(), "customer_po_number": f"PF2-{tag}", "items": [ln("RS", 1)]})
        gone = r.json()["data"]["id"]
        await conn.execute(text("UPDATE sales_orders SET status = 'cancelled' WHERE id = :i"), {"i": gone})
        refused(await c.post(f"{API}/sales/orders/{gone}/proformas", headers=h, json={"proforma_date": TODAY.isoformat()}), "ORDER_CANCELLED")
        await conn.execute(text("UPDATE sales_orders SET status = 'completed' WHERE id = :i"), {"i": gone})
        refused(await c.post(f"{API}/sales/orders/{gone}/proformas", headers=h, json={"proforma_date": TODAY.isoformat()}), "ORDER_COMPLETED")

        # 3. An advance against it: a receipt on the order form, into the bank.
        adv = f"{API}/sales/proformas/{pf['id']}/advance"
        r = await c.post(adv, headers=h, json={"payment_date": TODAY.isoformat(), "amount": 400, "payment_mode": "neft",
                                               "reference": "UTR123", "bank_account_id": bank})
        assert r.status_code == 201, r.text
        got = r.json()["data"]
        assert D(got["received_here"]) == 400 and D(got["received_on_order"]) == 500
        a = next(x for x in got["advances"] if x["proforma_id"] == pf["id"])
        assert a["bank_account"] == f"Canara {tag}" and a["payment_mode"] == "neft" and D(a["applied"]) == 0
        row = (await conn.execute(text("SELECT sales_order_id, proforma_id, customer_id FROM payments WHERE id = :i"),
                                  {"i": a["payment_id"]})).one()
        assert (str(row[0]), str(row[1]), str(row[2])) == (so["id"], pf["id"], cust)
        # Cash goes to a cash account, and the other way round.
        refused(await c.post(adv, headers=h, json={"payment_date": TODAY.isoformat(), "amount": 10, "payment_mode": "cash",
                                                   "bank_account_id": bank}), "WRONG_ACCOUNT")
        refused(await c.post(adv, headers=h, json={"payment_date": TODAY.isoformat(), "amount": 10, "payment_mode": "upi",
                                                   "bank_account_id": cash}), "WRONG_ACCOUNT")
        refused(await c.post(adv, headers=h, json={"payment_date": (TODAY - timedelta(days=1)).isoformat(), "amount": 10}), "BAD_DATE")
        refused(await c.post(adv, headers=h, json={"payment_date": (TODAY + timedelta(days=1)).isoformat(), "amount": 10}), "BAD_DATE")
        # Not more than the order form's total, counting what's already in.
        refused(await c.post(adv, headers=h, json={"payment_date": TODAY.isoformat(), "amount": "1390.01"}), "OVER_ADVANCE")
        # Recording money needs finance.create.
        hs = _token(w.b.user, w.b.company, [p for p in PERMS if p != "finance.create"])
        assert (await c.post(adv, headers=hs, json={"payment_date": TODAY.isoformat(), "amount": 10})).status_code == 403

        # 4. Cancel the second; nothing more against it.
        r = await c.post(f"{API}/sales/proformas/{pf2['id']}/cancel", headers=h, json={"reason": "Prices changed"})
        assert r.status_code == 200 and r.json()["data"]["status"] == "cancelled" and r.json()["data"]["cancel_reason"] == "Prices changed"
        refused(await c.post(f"{API}/sales/proformas/{pf2['id']}/cancel", headers=h, json={"reason": "again"}), "ALREADY_CANCELLED")
        refused(await c.post(f"{API}/sales/proformas/{pf2['id']}/advance", headers=h,
                             json={"payment_date": TODAY.isoformat(), "amount": 10}), "PROFORMA_CANCELLED")
        assert (await c.post(f"{API}/sales/proformas/{pf2['id']}/cancel", headers=h, json={"reason": ""})).status_code == 422

        # 5. The invoice for the first packing list takes the advances (100 + 400).
        by = {i["variant_id"]: i for i in so["items"]}
        r = await c.post(f"{API}/sales/deliveries", headers=h, json={
            "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY.isoformat(),
            "items": [{"so_item_id": by[str(ids["RS"])]["id"], "product_id": str(ids["tee"]), "variant_id": str(ids["RS"]), "quantity": 10}]})
        assert r.status_code == 201, r.text
        r = await c.post(f"{API}/sales/invoices/from-packing-lists", headers=h, json={
            "customer_id": cust, "delivery_ids": [r.json()["data"]["id"]], "invoice_date": TODAY.isoformat()})
        assert r.status_code == 201, r.text
        inv = r.json()["data"]
        assert D(inv["total_amount"]) == 945 and D(inv["paid_amount"]) == 500 and D(inv["balance_amount"]) == 445
        # A later advance settles that open invoice at once.
        r = await c.post(adv, headers=h, json={"payment_date": TODAY.isoformat(), "amount": 300, "payment_mode": "cash",
                                               "bank_account_id": cash})
        assert r.status_code == 201, r.text
        got = r.json()["data"]
        assert D(got["received_here"]) == 700 and D(got["received_on_order"]) == 800
        assert all(D(x["applied"]) == D(x["amount"]) for x in got["advances"])
        inv2 = (await c.get(f"{API}/sales/invoices/{inv['id']}", headers=h)).json()["data"]
        assert D(inv2["balance_amount"]) == 145 and D(inv2["paid_amount"]) == 800
        refused(await c.post(adv, headers=h, json={"payment_date": TODAY.isoformat(), "amount": "1090.01"}), "OVER_ADVANCE")
        # An invoice dated after the receipt isn't settled by it.
        await conn.execute(text("UPDATE invoices SET invoice_date = :d WHERE id = :i"),
                           {"d": TODAY + timedelta(days=1), "i": inv["id"]})
        r = await c.post(adv, headers=h, json={"payment_date": TODAY.isoformat(), "amount": 10, "payment_mode": "upi"})
        assert r.status_code == 201, r.text
        assert D(next(x for x in r.json()["data"]["advances"] if D(x["amount"]) == 10)["applied"]) == 0
        await conn.execute(text("UPDATE invoices SET invoice_date = :d WHERE id = :i"), {"d": TODAY, "i": inv["id"]})
        assert D((await c.get(f"{API}/sales/invoices/{inv['id']}", headers=h)).json()["data"]["balance_amount"]) == 145

        # 6. Listing and search.
        r = await c.get(f"{API}/sales/proformas", params={"sales_order_id": so["id"]}, headers=h)
        assert r.json()["meta"]["total"] == 2
        r = await c.get(f"{API}/sales/proformas", params={"search": f"PF1-{tag}", "status": "issued"}, headers=h)
        assert [x["id"] for x in r.json()["data"]] == [pf["id"]]
        r = await c.get(f"{API}/sales/proformas", params={"search": f"QA PF {tag}", "status": "cancelled"}, headers=h)
        assert [x["id"] for x in r.json()["data"]] == [pf2["id"]]

        # 7. The print.
        r = await c.get(f"{API}/documents/proformas/{pf['id']}/pdf", headers=h)
        assert r.status_code == 200, r.text
        assert f'Proforma_{pf["proforma_number"]}.pdf' in r.headers["content-disposition"]
        args = printed[-1]
        assert args["copy"] == "proforma" and args["bank"]["account_number"] == "1234567890"
        assert args["invoice"]["invoice_number"] == pf["proforma_number"] and args["invoice"]["buyer_pos"] == f"PF1-{tag}"
        assert args["invoice"]["advance_requested"].endswith("945.00") and args["invoice"]["received"].endswith("810.00")
        labels = dict(args["totals"])
        assert labels["Taxable value"].endswith("1,800.00") and labels["Less: Trade (10%)"].endswith("200.00")
        assert args["invoice"]["total_qty"] == "20" and len(args["groups"]) == 1 and "S" in args["groups"][0]["sizes"]
        html = render_tax_invoice_html(**args)
        assert "PROFORMA INVOICE" in html and "Not a tax invoice" in html and "not a tax invoice" in html
        assert "Proforma no." in html and "Valid until" in html and "Bank details" in html
        assert "E-way bill no." not in html and "LR no." not in html
        r = await c.get(f"{API}/documents/proformas/{pf2['id']}/pdf", headers=h)
        assert printed[-1]["invoice"]["cancelled"] is True and "CANCELLED" in render_tax_invoice_html(**printed[-1])

        # 8. Another company sees none of it.
        assert (await c.get(f"{API}/sales/proformas/{pf['id']}", headers=w.A)).status_code == 404
        assert (await c.post(url, headers=w.A, json={"proforma_date": TODAY.isoformat()})).status_code == 404
        assert (await c.post(adv, headers=w.A, json={"payment_date": TODAY.isoformat(), "amount": 1})).status_code == 404
        assert (await c.post(f"{API}/sales/proformas/{pf['id']}/cancel", headers=w.A, json={"reason": "x"})).status_code == 404
        assert (await c.get(f"{API}/documents/proformas/{pf['id']}/pdf", headers=w.A)).status_code == 404
        r = await c.get(f"{API}/sales/proformas", params={"sales_order_id": so["id"]}, headers=w.A)
        assert r.status_code in (200, 404) and (r.status_code == 404 or r.json()["data"] == [])

    _run(check, http=True)

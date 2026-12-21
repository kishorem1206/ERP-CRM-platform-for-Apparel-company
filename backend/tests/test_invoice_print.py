"""Printed invoice and bank accounts (098).

The tax invoice goes inside the package with the bank details for payment;
the transporter's copy carries no bank details. Goods print grouped by
product and colour at one rate and discount, with sizes summed up; the totals
run from the goods' value through discounts and other entries to the taxable
value, GST and round off, and the net amount is printed in words. Bank and
cash accounts are kept per company: one default, no deletes.

Run: python -m pytest tests/test_invoice_print.py -q
"""
import re
import uuid
from decimal import Decimal

from sqlalchemy import text

from app.api.v1.endpoints import documents
from app.core.security import create_access_token
from app.services.tax_invoice import amount_in_words, number_in_words, render_tax_invoice_html
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

D = Decimal
TODAY = business_today()
PERMS = ["sales.view", "sales.create", "sales.edit", "inventory.view", "inventory.receive", "finance.view",
         "finance.create", "admin.settings"]


def _token(user, company, perms=PERMS):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": perms})
    return {"Authorization": f"Bearer {tok}"}


def _rupees(text_: str) -> Decimal:
    return D(re.sub(r"[₹,]", "", text_))


def test_amount_in_words():
    assert number_in_words(0) == "Zero"
    assert number_in_words(19) == "Nineteen"
    assert number_in_words(20) == "Twenty"
    assert number_in_words(99) == "Ninety Nine"
    assert number_in_words(101) == "One Hundred One"
    assert number_in_words(1116) == "One Thousand One Hundred Sixteen"
    assert number_in_words(100000) == "One Lakh"
    assert number_in_words(2_05_010) == "Two Lakh Five Thousand Ten"
    assert number_in_words(1_00_00_000) == "One Crore"
    assert number_in_words(1_23_45_678) == "One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight"
    assert number_in_words(100_00_00_000) == "One Hundred Crore"
    assert amount_in_words(D("1116")) == "Rupees One Thousand One Hundred Sixteen Only"
    assert amount_in_words(D("12.50")) == "Rupees Twelve and Fifty Paise Only"
    assert amount_in_words(D("0.05")) == "Rupees Zero and Five Paise Only"


def test_bank_accounts_and_printed_invoice(monkeypatch):
    captured = []

    def fake_render(**kw):
        captured.append(kw)
        return b"%PDF-1.4 test"
    monkeypatch.setattr(documents, "render_tax_invoice_pdf", fake_render)

    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        viewer = _token(w.b.user, w.b.company, ["sales.view"])
        tag = uuid.uuid4().hex[:5].upper()
        co = w.b.company
        unit = w.b.kg
        await conn.execute(text(
            "UPDATE companies SET state = 'Tamil Nadu', state_code = 33, gstin = '33ABCDE1234F1Z5' WHERE id = :c"), {"c": co})

        # ── Bank and cash accounts ────────────────────────────────────────
        ba = f"{API}/admin/bank-accounts"
        r = await c.get(ba, headers=viewer)
        assert r.status_code == 200, r.text
        start = r.json()["data"]
        assert [a["kind"] for a in start].count("cash") >= 1 or start == []   # 098 gives every company a Cash account
        bank = {"name": f"IOB {tag}", "kind": "bank", "bank_name": "Indian Overseas Bank", "branch": "Tiruppur",
                "account_number": "123456789012", "ifsc": "ioba0001234", "account_holder": "QA Mills",
                "is_default": True, "show_on_invoice": True}
        # Only settings can change accounts.
        assert (await c.post(ba, headers=viewer, json=bank)).status_code == 403
        for bad in ({"ifsc": "IOBA1001234"}, {"ifsc": "IOB0001234"}, {"account_number": "12AB56"},
                    {"account_number": "123"}, {"bank_name": None}, {"is_active": False}):
            r = await c.post(ba, headers=h, json={**bank, **bad})
            assert r.status_code == 422, (bad, r.text)
        r = await c.post(ba, headers=h, json=bank)
        assert r.status_code == 201, r.text
        first = r.json()["data"]
        assert first["ifsc"] == "IOBA0001234" and first["is_default"] is True
        assert (await c.post(ba, headers=h, json={**bank, "name": bank["name"].lower()})).status_code == 409
        # A second default takes over; the first stays, no longer default.
        r = await c.post(ba, headers=h, json={**bank, "name": f"SBI {tag}", "bank_name": "State Bank of India",
                                               "account_number": "99887766554", "ifsc": "SBIN0000999"})
        assert r.status_code == 201, r.text
        second = r.json()["data"]
        rows = {a["id"]: a for a in (await c.get(ba, headers=h)).json()["data"]}
        assert rows[second["id"]]["is_default"] is True and rows[first["id"]]["is_default"] is False
        # Cash carries no bank details and is never on the invoice.
        r = await c.post(ba, headers=h, json={"name": f"Petty cash {tag}", "kind": "cash", "account_number": "123456"})
        assert r.status_code == 422, r.text
        assert (await c.post(ba, headers=h, json={"name": f"Till {tag}", "kind": "wallet"})).status_code == 422
        r = await c.post(ba, headers=h, json={"name": f"Petty cash {tag}", "kind": "cash", "is_default": True,
                                               "show_on_invoice": True})
        assert r.status_code == 201, r.text
        cash = r.json()["data"]
        assert (cash["account_number"], cash["is_default"], cash["show_on_invoice"]) == (None, False, False)
        assert (await c.put(f"{ba}/{cash['id']}", headers=h, json={**bank, "name": cash["name"]})).status_code == 422
        # Back to the first as default; the second leaves the invoice.
        r = await c.put(f"{ba}/{first['id']}", headers=h, json=bank)
        assert r.status_code == 200 and r.json()["data"]["is_default"] is True
        r = await c.put(f"{ba}/{second['id']}", headers=h, json={**bank, "name": f"SBI {tag}", "bank_name": "State Bank of India",
                                                                  "account_number": "99887766554", "ifsc": "SBIN0000999",
                                                                  "is_default": False, "show_on_invoice": False})
        assert r.status_code == 200, r.text
        rows = {a["id"]: a for a in (await c.get(ba, headers=h)).json()["data"]}
        assert [a["id"] for a in rows.values() if a["is_default"]] == [first["id"]]
        # Inactive accounts leave the list unless asked for.
        r = await c.put(f"{ba}/{cash['id']}", headers=h, json={"name": cash["name"], "kind": "cash", "is_active": False})
        assert r.status_code == 200, r.text
        assert cash["id"] not in {a["id"] for a in (await c.get(ba, headers=h)).json()["data"]}
        assert cash["id"] in {a["id"] for a in (await c.get(ba, headers=h, params={"include_inactive": True})).json()["data"]}

        # Invoice terms live on the company.
        r = await c.put(f"{API}/admin/company", headers=h, json={"invoice_terms": "Goods once sold will not be taken back.\nSubject to Tiruppur jurisdiction."})
        assert r.status_code == 200, r.text

        # ── An invoice of two packing lists ───────────────────────────────
        ids = {}

        async def ins(table, ref, **cols):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                f"INSERT INTO {table} (id, company_id, {', '.join(cols)}) VALUES (:id, :co, {', '.join(':' + k for k in cols)})"),
                {"id": ids[ref], "co": co, **cols})
        await ins("colours", "red", name=f"Red{tag}")
        await ins("sizes", "s", name=f"S{tag}"[:20], sort_order=1)
        await ins("sizes", "m", name=f"M{tag}"[:20], sort_order=2)
        await ins("products", "tee", code=f"PRT{tag}", name=f"PR Tee {tag}", product_type="finished_good", unit_id=unit, is_active=True)
        await ins("products", "bag", code=f"PRB{tag}", name=f"PR Bag {tag}", product_type="finished_good", unit_id=unit, is_active=True)
        for ref, size in (("RS", "s"), ("RM", "m")):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO product_variants (id, product_id, sku, colour_id, size_id, is_active) VALUES (:i, :p, :s, :c, :z, true)"),
                {"i": ids[ref], "p": ids["tee"], "s": f"PR-{ref}-{tag}", "c": ids["red"], "z": ids[size]})
        for pid, vid in ((ids["tee"], ids["RS"]), (ids["tee"], ids["RM"]), (ids["bag"], None)):
            r = await c.post(f"{API}/inventory/stock-in", headers=h, json={
                "product_id": str(pid), "variant_id": str(vid) if vid else None, "warehouse_id": str(w.b.wh),
                "unit_id": str(unit), "quantity": 50, "transaction_date": TODAY.isoformat(), "material_type": "finished_good"})
            assert r.status_code == 201, r.text
        r = await c.post(f"{API}/sales/customers", headers=h, json={
            "code": f"P{uuid.uuid4().hex[:6]}", "legal_name": f"QA Print {tag}", "gstin": "33AAACQ1234A1Z9", "mobile": "9876543210"})
        cust = r.json()["data"]["id"]
        ship = uuid.uuid4()
        await conn.execute(text(
            "INSERT INTO customer_addresses (id, customer_id, address_type, line1, city, state, state_code, country, is_default) VALUES "
            "(gen_random_uuid(), :c, 'billing', '1 Mill Road', 'Tiruppur', 'Tamil Nadu', 33, 'India', true), "
            "(:s, :c, 'shipping', '4 Dock Lane', 'Coimbatore', 'Tamil Nadu', 33, 'India', false)"), {"c": cust, "s": ship})

        def ln(ref, q, price=100, **kw):
            pid = ids["bag"] if ref == "bag" else ids["tee"]
            return {"product_id": str(pid), "variant_id": None if ref == "bag" else str(ids[ref]), "unit_id": str(unit),
                    "quantity": q, "unit_price": price, "gst_rate": 5, "hsn_code": "6109", **kw}
        r = await c.post(f"{API}/sales/orders", headers=h, json={
            "customer_id": cust, "order_date": TODAY.isoformat(), "customer_po_number": f"BPO-{tag}",
            "items": [ln("RS", 6), ln("RM", 4), ln("bag", 1, 0, is_free=True)], "ship_to_address_id": str(ship),
            "transport_name": "KPN Parcel", "destination": "Coimbatore"})
        assert r.status_code == 201, r.text
        so = r.json()["data"]
        by = {(i["variant_id"] or "bag"): i for i in so["items"]}

        async def pack(parts, weight):
            items = [{"so_item_id": by[k]["id"], "product_id": by[k]["product_id"], "variant_id": by[k]["variant_id"],
                      "quantity": q} for k, q in parts]
            r = await c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY.isoformat(),
                "items": items, "gross_weight": weight})
            assert r.status_code == 201, r.text
            return r.json()["data"]
        rs, rm = str(ids["RS"]), str(ids["RM"])
        pa = await pack([(rs, 3), (rm, 2), ("bag", 1)], 25)
        pb = await pack([(rs, 3), (rm, 2)], 35)
        disc_line = next(i for i in pb["items"] if i["variant_id"] == rs)
        r = await c.post(f"{API}/sales/invoices/from-packing-lists", headers=h, json={
            "customer_id": cust, "delivery_ids": [pa["id"], pb["id"]], "invoice_date": TODAY.isoformat(),
            "line_discounts": [{"delivery_item_id": disc_line["id"], "discount_pct": 10}],
            "charges": [{"name": "Open discount", "amount": 20}, {"name": "Freight", "kind": "charge", "amount": 50}],
            "lr_number": "LR-901", "lr_date": TODAY.isoformat(), "vehicle_number": "TN39AB1234", "notes": "Handle with care"})
        assert r.status_code == 201, r.text
        inv = r.json()["data"]

        # ── The tax invoice ───────────────────────────────────────────────
        r = await c.get(f"{API}/documents/invoices/{inv['id']}/pdf", headers=h)
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf", r.text
        assert f'filename="Invoice_{inv["invoice_number"]}' in r.headers["content-disposition"]
        args = captured[-1]
        assert args["copy"] == "tax"
        groups = args["groups"]
        # Tee, red, at 100 with no discount: S-3 (pa) + M-2 + M-2 = 7; the
        # discounted S-3 from pb prints apart; the free bag apart too.
        plain = next(g for g in groups if g["product"] == f"PR Tee {tag}" and not g["discount"])
        assert plain["colour"] == f"Red{tag}" and plain["qty"] == "7" and plain["amount"] == "₹700.00"
        assert plain["sizes"] == f"S{tag}-3, M{tag}-4" and plain["hsn"] == "6109" and plain["gst_rate"] == "5"
        dg = next(g for g in groups if g["discount"])
        assert (dg["discount"], dg["qty"], dg["sizes"], dg["amount"]) == ("10", "3", f"S{tag}-3", "₹300.00")
        bag = next(g for g in groups if g["free"])
        assert bag["rate"] == "Free" and bag["amount"] == "₹0.00"
        assert sum(g["gross"] for g in groups) == D(inv["subtotal"]) == 1000

        # Totals run from the goods' value to the taxable value exactly.
        t = dict(args["totals"])
        assert _rupees(t["Total value"]) == 1000
        assert _rupees(t["Less: Discount"]) == -30            # 10% of 300
        assert _rupees(t["Less: Open discount"]) == -20 and _rupees(t["Add: Freight"]) == 50
        assert _rupees(t["Taxable value"]) == D(inv["taxable_amount"]) == 1000
        assert sum(_rupees(v) for k, v in args["totals"] if k not in ("Taxable value", "CGST", "SGST", "IGST", "Round off")) \
            == D(inv["taxable_amount"])
        # Tax is worked out per line, so the CGST can be a paisa off 2.5% of the whole.
        assert _rupees(t["CGST"]) == D(inv["cgst_amount"]) and abs(D(inv["cgst_amount"]) - 25) <= D("0.02")
        assert "IGST" not in t and _rupees(t["Round off"]) == D(inv["round_off"])
        assert args["invoice"]["net"] == "₹1,050.00"
        assert args["invoice"]["amount_words"] == "Rupees One Thousand Fifty Only"
        assert [(g["rate"], g["taxable"]) for g in args["gst"]] == [("5", "₹1,000.00")]
        assert args["gst"][0]["cgst"] == t["CGST"] and args["gst"][0]["sgst"] == t["SGST"]

        i = args["invoice"]
        assert i["packing_lists"] == f"{pa['delivery_number']}, {pb['delivery_number']}"
        assert i["order_numbers"] == so["order_number"] and i["buyer_pos"] == f"BPO-{tag}"
        assert i["bundles"] == 2 and i["weights"] == "25 + 35 = 60 kg"
        assert (i["transport_name"], i["destination"], i["lr_number"], i["vehicle_number"]) == \
            ("KPN Parcel", "Coimbatore", "LR-901", "TN39AB1234")
        assert i["place_of_supply"] == "Tamil Nadu (33)" and i["due_date"]
        assert args["billed_to"]["gstin"] == "33AAACQ1234A1Z9" and args["billed_to"]["state_code"] == "33"
        assert args["shipped_to"]["address"].startswith("4 Dock Lane")
        assert args["bank"]["account_number"] == "123456789012"        # the default account

        html = render_tax_invoice_html(**args)
        assert "TAX INVOICE" in html and "Original for recipient" in html
        assert "123456789012" in html and "IOBA0001234" in html and "Indian Overseas Bank" in html
        assert "Subject to Tiruppur jurisdiction." in html and "Handle with care" in html
        assert "Rupees One Thousand Fifty Only" in html and "Authorised signature" in html
        assert "33ABCDE1234F1Z5" in html and "LR-901" in html

        # ── The transporter's copy: no bank details ───────────────────────
        r = await c.get(f"{API}/documents/invoices/{inv['id']}/pdf", headers=h, params={"format": "transport"})
        assert r.status_code == 200, r.text
        assert "Invoice_Transport_" in r.headers["content-disposition"]
        targs = captured[-1]
        assert targs["copy"] == "transport" and targs["bank"] is None
        thtml = render_tax_invoice_html(**targs)
        assert "Transporter copy" in thtml and "123456789012" not in thtml and "Bank details" not in thtml
        assert "LR-901" in thtml
        # Even if the bank details reached the template, the transport copy leaves them off.
        assert "123456789012" not in render_tax_invoice_html(**{**targs, "bank": args["bank"]})
        assert (await c.get(f"{API}/documents/invoices/{inv['id']}/pdf", headers=h,
                            params={"format": "draft"})).status_code == 422

        # The due date can be left off; no bank on the invoice prints none.
        await c.get(f"{API}/documents/invoices/{inv['id']}/pdf", headers=h, params={"hide": "due_date"})
        assert captured[-1]["invoice"]["due_date"] is None
        await c.put(f"{ba}/{first['id']}", headers=h, json={**bank, "show_on_invoice": False})
        await c.get(f"{API}/documents/invoices/{inv['id']}/pdf", headers=h)
        assert captured[-1]["bank"] is None
        assert "Bank details" not in render_tax_invoice_html(**captured[-1])

        # ── An older invoice (from one challan) still prints ──────────────
        r = await c.post(f"{API}/sales/orders", headers=h, json={
            "customer_id": cust, "order_date": TODAY.isoformat(), "customer_po_number": f"OLD-{tag}",
            "items": [ln("RS", 2, 200)]})
        assert r.status_code == 201, r.text
        so2 = r.json()["data"]
        r = await c.post(f"{API}/sales/deliveries", headers=h, json={
            "sales_order_id": so2["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY.isoformat(),
            "items": [{"so_item_id": so2["items"][0]["id"], "product_id": so2["items"][0]["product_id"],
                       "variant_id": so2["items"][0]["variant_id"], "quantity": 2}]})
        d2 = r.json()["data"]
        r = await c.post(f"{API}/sales/invoices", headers=h, json={"delivery_id": d2["id"], "invoice_date": TODAY.isoformat()})
        assert r.status_code == 201, r.text
        old = r.json()["data"]
        r = await c.get(f"{API}/documents/invoices/{old['id']}/pdf", headers=h)
        assert r.status_code == 200, r.text
        oargs = captured[-1]
        assert [(g["qty"], g["amount"]) for g in oargs["groups"]] == [("2", "₹400.00")]
        assert oargs["invoice"]["packing_lists"] == d2["delivery_number"] and oargs["gst"] == []
        assert render_tax_invoice_html(**oargs)

        # ── Another company sees none of it ───────────────────────────────
        assert (await c.get(f"{API}/documents/invoices/{inv['id']}/pdf", headers=w.A)).status_code == 404
        assert (await c.put(f"{ba}/{first['id']}", headers=w.A, json=bank)).status_code == 404
        assert first["id"] not in {a["id"] for a in (await c.get(ba, headers=w.A)).json()["data"]}

    _run(check, http=True)

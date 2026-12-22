"""E-way bills (099).

An invoice of packing lists gets an e-way bill: the NIC "generate e-way bill"
request is built from the invoice (outward supply, tax invoice, the company's
GSTIN and address, the customer's GSTIN or URP and the ship-to address, totals,
goods by HSN, Part B). Problems stop it; notices (under ₹50,000, sample) don't.
The sample provider numbers it 99…, per company, valid one day per 200 km to
midnight; one live e-way bill per invoice; cancel within 24 hours with a
reason, after which a new one can be made. The invoice prints the number; the
e-way bill prints as form EWB-01 marked SAMPLE. The NIC provider is used only
for a configured GSTIN.

Run one test at a time: python -m pytest tests/test_eway_bill.py::<test> -q
"""
import base64
import os
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import text

from app.api.v1.endpoints import documents
from app.core.config import settings
from app.core.security import create_access_token
from app.services import eway_bill as ewb
from app.services.tax_invoice import render_eway_bill_html, render_tax_invoice_html
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

D = Decimal
TODAY = business_today()
PERMS = ["sales.view", "sales.create", "sales.edit", "inventory.view", "inventory.receive", "finance.view", "finance.create"]


def _token(user, company, perms=PERMS):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": perms})
    return {"Authorization": f"Bearer {tok}"}


def test_validity_and_formats():
    at = datetime(2026, 12, 21, 23, 30, tzinfo=ewb.IST)
    end = lambda d: datetime.combine(date(2026, 12, 21) + timedelta(days=d), time(23, 59, 59), ewb.IST)
    assert ewb.validity(at, 1) == end(1)            # made late at night: still to midnight of the next day
    assert ewb.validity(at, 200) == end(1)
    assert ewb.validity(at, 201) == end(2)
    assert ewb.validity(at, 450) == end(3)
    assert ewb.validity(at, 4000) == end(20)
    assert ewb.validity(at, 25, "odc") == end(2)    # over-dimensional cargo: 20 km a day
    # A time given in UTC counts by the Indian date.
    assert ewb.validity(datetime(2026, 12, 21, 19, 0, tzinfo=ewb.timezone.utc), 10) == datetime(2026, 12, 23, 23, 59, 59, tzinfo=ewb.IST)
    assert ewb.clean_vehicle(" tn 39-ab 1234 ") == "TN39AB1234"
    for ok in ("TN39AB1234", "KA01A1234", "DL1C1234", "ABC1234", "TR12AB34567"):
        assert ewb.VEHICLE_RE.match(ok), ok
    for bad in ("TN39AB123", "1234TN", "TNAB1234X", ""):
        assert not ewb.VEHICLE_RE.match(bad), bad
    a1, a2 = ewb._split_address("x" * 50 + ", " + "y" * 100)
    assert len(a1) <= 120 and len(a2) <= 120 and a1 == "x" * 50 and a2 == "y" * 100
    assert ewb.parse_portal_time("23/12/2026 11:59:00 PM") == datetime(2026, 12, 23, 23, 59, tzinfo=ewb.IST)
    assert ewb._portal_time(datetime(2026, 12, 21, 4, 30, tzinfo=ewb.timezone.utc)) == "21/12/2026 10:00:00 AM"


def test_nic_encryption_and_switch(monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    key = os.urandom(32)
    body = base64.b64encode(b'{"supplyType":"O"}')
    enc = ewb.NicEwbProvider.aes_encrypt(key, body)
    assert enc != body.decode() and ewb.NicEwbProvider.aes_decrypt(key, enc) == body
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    monkeypatch.setattr(settings, "NIC_EWB_PUBLIC_KEY", pem)
    sealed = ewb.NicEwbProvider(settings, "33ABCDE1234F1Z5")._rsa(b"secret")
    assert private.decrypt(base64.b64decode(sealed), padding.PKCS1v15()) == b"secret"
    # Off unless every setting is there and the GSTIN is listed.
    assert not settings.nic_ewb_enabled_for("33ABCDE1234F1Z5")
    for k in ("NIC_EWB_BASE_URL", "NIC_EWB_CLIENT_ID", "NIC_EWB_CLIENT_SECRET", "NIC_EWB_USERNAME", "NIC_EWB_PASSWORD"):
        monkeypatch.setattr(settings, k, "x")
    assert not settings.nic_ewb_enabled_for("33ABCDE1234F1Z5")
    monkeypatch.setattr(settings, "NIC_EWB_GSTINS", "29AABCU9603R1ZM, 33abcde1234f1z5")
    assert settings.nic_ewb_enabled_for("33ABCDE1234F1Z5") and not settings.nic_ewb_enabled_for("27AAAAA0000A1Z5")
    monkeypatch.setattr(settings, "NIC_EWB_PASSWORD", " ")
    assert not settings.nic_ewb_enabled_for("33ABCDE1234F1Z5")


def test_eway_bill_for_an_invoice(monkeypatch):
    printed = {}
    monkeypatch.setattr(documents, "render_tax_invoice_pdf", lambda **kw: printed.__setitem__("inv", kw) or b"%PDF")
    monkeypatch.setattr(documents, "render_eway_bill_pdf", lambda e: printed.__setitem__("ewb", e) or b"%PDF")

    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        viewer = _token(w.b.user, w.b.company, ["sales.view"])
        tag = uuid.uuid4().hex[:5].upper()
        co = w.b.company
        unit = w.b.kg
        await conn.execute(text(
            "UPDATE companies SET gstin = '33ABCDE1234F1Z5', state = 'Tamil Nadu', state_code = 33, pincode = '641601', "
            "address = '12 Mill Street, Avinashi Road', city = 'Tiruppur' WHERE id = :c"), {"c": co})
        ids = {}

        async def ins(table, ref, **cols):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                f"INSERT INTO {table} (id, company_id, {', '.join(cols)}) VALUES (:id, :co, {', '.join(':' + k for k in cols)})"),
                {"id": ids[ref], "co": co, **cols})
        await ins("colours", "red", name=f"Red{tag}")
        await ins("sizes", "s", name=f"S{tag}"[:20], sort_order=1)
        await ins("sizes", "m", name=f"M{tag}"[:20], sort_order=2)
        await ins("products", "tee", code=f"EWT{tag}", name=f"EW Tee {tag}", product_type="finished_good", unit_id=unit, is_active=True)
        for ref, size in (("RS", "s"), ("RM", "m")):
            ids[ref] = uuid.uuid4()
            await conn.execute(text(
                "INSERT INTO product_variants (id, product_id, sku, colour_id, size_id, is_active) VALUES (:i, :p, :s, :c, :z, true)"),
                {"i": ids[ref], "p": ids["tee"], "s": f"EW-{ref}-{tag}", "c": ids["red"], "z": ids[size]})
        for vid in (ids["RS"], ids["RM"]):
            r = await c.post(f"{API}/inventory/stock-in", headers=h, json={
                "product_id": str(ids["tee"]), "variant_id": str(vid), "warehouse_id": str(w.b.wh), "unit_id": str(unit),
                "quantity": 200, "transaction_date": TODAY.isoformat(), "material_type": "finished_good"})
            assert r.status_code == 201, r.text

        async def customer(name, gstin, line1, city, state, code, pin, ship=None):
            r = await c.post(f"{API}/sales/customers", headers=h, json={
                "code": f"E{uuid.uuid4().hex[:6]}", "legal_name": name, **({"gstin": gstin} if gstin else {})})
            assert r.status_code == 201, r.text
            cid = r.json()["data"]["id"]
            await conn.execute(text(
                "INSERT INTO customer_addresses (id, customer_id, address_type, line1, city, state, state_code, pincode, country, is_default) "
                "VALUES (gen_random_uuid(), :c, 'billing', :l, :city, :st, :code, :pin, 'India', true)"),
                {"c": cid, "l": line1, "city": city, "st": state, "code": code, "pin": pin})
            ship_id = None
            if ship:
                ship_id = uuid.uuid4()
                await conn.execute(text(
                    "INSERT INTO customer_addresses (id, customer_id, address_type, line1, city, state, state_code, pincode, country, is_default) "
                    "VALUES (:i, :c, 'shipping', :l, :city, 'Tamil Nadu', 33, :pin, 'India', false)"),
                    {"i": ship_id, "c": cid, "l": ship[0], "city": ship[1], "pin": ship[2]})
            return cid, ship_id
        local, local_ship = await customer(f"QA EW Local {tag}", "33AAACQ1234A1Z9", "1 Mill Road", "Tiruppur", "Tamil Nadu", 33,
                                           "641602", ship=("4 Dock Lane", "Coimbatore", "641001"))
        far, _ = await customer(f"QA EW Far {tag}", "29AABCU9603R1ZM", "9 Market St", "Bengaluru", "Karnataka", 29, "560001")
        walkin, _ = await customer(f"QA EW Walkin {tag}", None, "3 Bazaar", "Erode", "Tamil Nadu", 33, "638001")

        async def invoice(cust, qty, price, ship=None, hsn="6109", **inv_kw):
            r = await c.post(f"{API}/sales/orders", headers=h, json={
                "customer_id": cust, "order_date": TODAY.isoformat(), "customer_po_number": f"EW-{uuid.uuid4().hex[:6]}",
                **({"ship_to_address_id": str(ship)} if ship else {}),
                "items": [{"product_id": str(ids["tee"]), "variant_id": str(ids[v]), "unit_id": str(unit), "quantity": qty,
                           "unit_price": price, "gst_rate": 5, **({"hsn_code": hsn} if hsn else {})} for v in ("RS", "RM")]})
            assert r.status_code == 201, r.text
            so = r.json()["data"]
            r = await c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY.isoformat(),
                "items": [{"so_item_id": i["id"], "product_id": i["product_id"], "variant_id": i["variant_id"], "quantity": qty}
                          for i in so["items"]]})
            assert r.status_code == 201, r.text
            r = await c.post(f"{API}/sales/invoices/from-packing-lists", headers=h, json={
                "customer_id": cust, "delivery_ids": [r.json()["data"]["id"]], "invoice_date": TODAY.isoformat(), **inv_kw})
            assert r.status_code == 201, r.text
            return r.json()["data"], so
        big, _ = await invoice(local, 30, 1000, ship=local_ship, vehicle_number="tn39ab1234", lr_number="LR-901",
                               lr_date=TODAY.isoformat(), transport_name="KPN Parcel")
        small, _ = await invoice(far, 2, 300)
        assert D(big["total_amount"]) > 50000 and D(small["total_amount"]) < 50000

        base = f"{API}/sales/invoices"
        # ── What the dialog opens with ────────────────────────────────────
        r = await c.get(f"{base}/{big['id']}/eway-bill", headers=viewer)
        assert r.status_code == 200, r.text
        g = r.json()["data"]
        assert g["active"] is None and g["bills"] == [] and g["provider"] == "sample" and g["problems"] == []
        assert g["defaults"]["vehicle_no"] == "TN39AB1234" and g["defaults"]["trans_doc_no"] == "LR-901"
        assert g["defaults"]["transporter_name"] == "KPN Parcel"
        assert any("Sample e-way bill" in n for n in g["notices"]) and not any("50,000" in n for n in g["notices"])

        # ── The request built from the invoice ────────────────────────────
        part_b = {"distance_km": 250, "vehicle_no": "tn 39 ab 1234", "trans_doc_no": "LR-901",
                  "trans_doc_date": TODAY.isoformat(), "transporter_name": "KPN Parcel"}
        r = await c.post(f"{base}/{big['id']}/eway-bill/check", headers=viewer, json=part_b)
        assert r.status_code == 200, r.text
        ck = r.json()["data"]
        assert ck["problems"] == [], ck["problems"]
        p = ck["payload"]
        assert (p["supplyType"], p["subSupplyType"], p["docType"], p["transactionType"]) == ("O", "1", "INV", 1)
        assert p["docNo"] == big["invoice_number"] and p["docDate"] == TODAY.strftime("%d/%m/%Y")
        assert (p["fromGstin"], p["fromPincode"], p["fromStateCode"], p["actFromStateCode"], p["fromPlace"]) == \
            ("33ABCDE1234F1Z5", 641601, 33, 33, "Tiruppur")
        assert p["fromAddr1"] == "12 Mill Street, Avinashi Road"
        # To the customer's GSTIN, at the ship-to address.
        assert (p["toGstin"], p["toPincode"], p["toPlace"], p["toAddr1"], p["toStateCode"], p["actToStateCode"]) == \
            ("33AAACQ1234A1Z9", 641001, "Coimbatore", "4 Dock Lane", 33, 33)
        assert p["totalValue"] == float(D(big["taxable_amount"])) and p["totInvValue"] == float(D(big["total_amount"]))
        assert p["cgstValue"] == float(D(big["cgst_amount"])) and p["igstValue"] == 0
        assert p["otherValue"] == float(D(big["round_off"]))
        assert round(p["totalValue"] + p["cgstValue"] + p["sgstValue"] + p["igstValue"] + p["otherValue"], 2) == p["totInvValue"]
        assert (p["transMode"], p["transDistance"], p["vehicleNo"], p["vehicleType"], p["transDocNo"]) == \
            ("1", "250", "TN39AB1234", "R", "LR-901")
        # Both sizes are one item: same product, HSN, GST and unit.
        assert len(p["itemList"]) == 1
        it = p["itemList"][0]
        assert (it["productName"], it["hsnCode"], it["quantity"], it["qtyUnit"]) == (f"EW Tee {tag}", 6109, 60.0, "KGS")
        assert (it["cgstRate"], it["sgstRate"], it["igstRate"]) == (2.5, 2.5, 0)
        assert it["taxableAmount"] == p["totalValue"] and it["productDesc"] == f"Red{tag}: S{tag}, M{tag}"

        # Out of state: IGST to the customer's state; under ₹50,000 is a notice, not a stop.
        r = await c.post(f"{base}/{small['id']}/eway-bill/check", headers=h, json={"distance_km": 360, "vehicle_no": "TN39AB1234"})
        ck = r.json()["data"]
        assert ck["problems"] == [] and any("under ₹50,000" in n for n in ck["notices"])
        assert (ck["payload"]["toGstin"], ck["payload"]["toStateCode"], ck["payload"]["actToStateCode"]) == ("29AABCU9603R1ZM", 29, 29)
        assert ck["payload"]["itemList"][0]["igstRate"] == 5 and ck["payload"]["itemList"][0]["cgstRate"] == 0

        # ── What stops it ─────────────────────────────────────────────────
        async def problems(inv_id, body):
            r = await c.post(f"{base}/{inv_id}/eway-bill/check", headers=h, json=body)
            assert r.status_code == 200, r.text
            return " | ".join(r.json()["data"]["problems"])
        assert "distance" in await problems(big["id"], {"vehicle_no": "TN39AB1234"})
        assert "not a vehicle no." in await problems(big["id"], {**part_b, "vehicle_no": "TN39 12345X"})
        assert "vehicle no., or the transporter" in await problems(big["id"], {**part_b, "vehicle_no": None})
        assert await problems(big["id"], {**part_b, "vehicle_no": None, "transporter_id": "33ABCDE1234F1Z5"}) == ""   # Part A only
        assert "15-character" in await problems(big["id"], {**part_b, "transporter_id": "ABC"})
        assert "transport document no. and date" in await problems(big["id"], {**part_b, "trans_mode": "rail", "trans_doc_no": None})
        assert "before the invoice" in await problems(big["id"], {**part_b, "trans_doc_date": (TODAY - timedelta(days=1)).isoformat()})
        assert "at most 15" in await problems(big["id"], {**part_b, "trans_doc_no": "L" * 16})
        r = await c.post(f"{base}/{big['id']}/eway-bill/check", headers=h, json={**part_b, "distance_km": 4001})
        assert r.status_code == 422
        await conn.execute(text("UPDATE companies SET pincode = NULL WHERE id = :c"), {"c": co})
        assert "6-digit pincode in Settings" in await problems(big["id"], part_b)
        await conn.execute(text("UPDATE companies SET pincode = '641601' WHERE id = :c"), {"c": co})
        no_hsn, _ = await invoice(far, 1, 100, hsn=None)
        await conn.execute(text("UPDATE invoice_items SET hsn_code = NULL WHERE invoice_id = :i"), {"i": no_hsn["id"]})
        assert f"Missing on: EW Tee {tag}" in await problems(no_hsn["id"], part_b)
        r = await c.post(f"{base}/{no_hsn['id']}/eway-bill", headers=h, json=part_b)
        assert r.status_code == 422 and r.json()["error"]["code"] == "EWB_INVALID" and "HSN" in r.text
        # An unregistered buyer goes as URP, to its address's state.
        walk, _ = await invoice(walkin, 1, 100)
        r = await c.post(f"{base}/{walk['id']}/eway-bill/check", headers=h, json=part_b)
        assert (r.json()["data"]["payload"]["toGstin"], r.json()["data"]["payload"]["toStateCode"]) == ("URP", 33)

        # ── Made ──────────────────────────────────────────────────────────
        assert (await c.post(f"{base}/{big['id']}/eway-bill", headers=viewer, json=part_b)).status_code == 403
        r = await c.post(f"{base}/{big['id']}/eway-bill", headers=h, json=part_b)
        assert r.status_code == 201, r.text
        b1 = r.json()["data"]
        assert len(b1["ewb_no"]) == 12 and b1["ewb_no"].startswith("99") and b1["provider"] == "sample"
        assert b1["status"] == "generated" and b1["can_cancel"] is True and b1["distance_km"] == 250
        made = datetime.fromisoformat(b1["ewb_date"])
        assert datetime.fromisoformat(b1["valid_upto"]) == ewb.validity(made, 250)     # 2 days, to midnight
        assert b1["vehicle_no"] == "TN39AB1234" and b1["trans_doc_no"] == "LR-901"
        stored = (await conn.execute(text("SELECT request_json->>'docNo', response_json->>'ewayBillNo' FROM eway_bills WHERE id = :i"),
                                     {"i": b1["id"]})).one()
        assert stored == (big["invoice_number"], b1["ewb_no"])
        # One live e-way bill per invoice.
        r = await c.post(f"{base}/{big['id']}/eway-bill", headers=h, json=part_b)
        assert r.status_code == 422 and r.json()["error"]["code"] == "EWB_EXISTS"
        assert any("already has e-way bill" in x for x in (await c.post(f"{base}/{big['id']}/eway-bill/check", headers=h,
                                                                        json=part_b)).json()["data"]["problems"])
        inv = (await c.get(f"{base}/{big['id']}", headers=h)).json()["data"]
        assert inv["eway_bill"]["ewb_no"] == b1["ewb_no"]

        # The invoice prints its number, marked sample; the e-way bill prints as EWB-01.
        r = await c.get(f"{API}/documents/invoices/{big['id']}/pdf", headers=h)
        assert r.status_code == 200 and printed["inv"]["invoice"]["eway_bill"] == b1["ewb_no"]
        assert printed["inv"]["invoice"]["eway_bill_sample"] is True
        assert "SAMPLE e-way bill – not valid for transport" in render_tax_invoice_html(**printed["inv"])
        r = await c.get(f"{API}/documents/invoices/{big['id']}/eway-bill/pdf", headers=h)
        assert r.status_code == 200 and f'EwayBill_{b1["ewb_no"]}' in r.headers["content-disposition"]
        e = printed["ewb"]
        assert e["sample"] is True and e["ewb_no"].replace(" ", "") == b1["ewb_no"]
        assert e["from"]["state"] == "Tamil Nadu (33)" and e["to"]["gstin"] == "33AAACQ1234A1Z9" and e["distance"] == 250
        html = render_eway_bill_html(e)
        assert "SAMPLE e-WAY BILL – NOT VALID FOR TRANSPORT" in html and "6109" in html and "4 Dock Lane" in html
        assert "KPN Parcel" in html and "TN39AB1234" in html
        assert [i["rates"] for i in e["items"]] == ["2.5+2.5+0+0+0"]
        assert (await c.get(f"{API}/documents/invoices/{small['id']}/eway-bill/pdf", headers=h)).status_code == 404

        # Numbers run on per company.
        r = await c.post(f"{base}/{small['id']}/eway-bill", headers=h, json={"distance_km": 360, "vehicle_no": "TN39AB1234"})
        assert r.status_code == 201, r.text
        b2 = r.json()["data"]
        assert int(b2["ewb_no"]) == int(b1["ewb_no"]) + 1
        await c.get(f"{API}/documents/invoices/{small['id']}/eway-bill/pdf", headers=h)
        assert [i["rates"] for i in printed["ewb"]["items"]] == ["0+0+5+0+0"]      # IGST in the same five parts

        # ── Cancelled ─────────────────────────────────────────────────────
        cancel = f"{base}/{big['id']}/eway-bill/cancel"
        assert (await c.post(cancel, headers=h, json={"reason": "wrong", "remark": "x"})).status_code == 422
        assert (await c.post(cancel, headers=h, json={"reason": "data_entry_mistake", "remark": "  "})).status_code == 422
        assert (await c.post(cancel, headers=h, json={"reason": "others", "remark": "x" * 51})).status_code == 422
        assert (await c.post(cancel, headers=viewer, json={"reason": "others", "remark": "x"})).status_code == 403
        r = await c.post(cancel, headers=h, json={"reason": "data_entry_mistake", "remark": "Wrong vehicle"})
        assert r.status_code == 200, r.text
        assert r.json()["data"]["status"] == "cancelled" and r.json()["data"]["cancel_reason"] == "data_entry_mistake"
        assert (await c.get(f"{base}/{big['id']}", headers=h)).json()["data"]["eway_bill"] is None
        r = await c.post(cancel, headers=h, json={"reason": "others", "remark": "again"})
        assert r.status_code == 422 and r.json()["error"]["code"] == "EWB_NONE"
        # The cancelled one still prints, marked cancelled; a new one gets a new number.
        await c.get(f"{API}/documents/invoices/{big['id']}/eway-bill/pdf", headers=h)
        assert printed["ewb"]["cancelled"] is True and "CANCELLED" in render_eway_bill_html(printed["ewb"])
        r = await c.post(f"{base}/{big['id']}/eway-bill", headers=h, json={**part_b, "vehicle_no": "TN39AB9999"})
        assert r.status_code == 201, r.text
        b3 = r.json()["data"]
        assert int(b3["ewb_no"]) == int(b2["ewb_no"]) + 1 and b3["vehicle_no"] == "TN39AB9999"
        g = (await c.get(f"{base}/{big['id']}/eway-bill", headers=h)).json()["data"]
        assert g["active"]["ewb_no"] == b3["ewb_no"] and [b["status"] for b in g["bills"]] == ["generated", "cancelled"]

        # Only within 24 hours.
        await conn.execute(text("UPDATE eway_bills SET ewb_date = now() - interval '25 hours' WHERE id = :i"), {"i": b2["id"]})
        g = (await c.get(f"{base}/{small['id']}/eway-bill", headers=h)).json()["data"]
        assert g["active"]["can_cancel"] is False
        r = await c.post(f"{base}/{small['id']}/eway-bill/cancel", headers=h, json={"reason": "others", "remark": "late"})
        assert r.status_code == 422 and r.json()["error"]["code"] == "EWB_CANCEL_WINDOW", r.text

        # ── The portal, for a configured GSTIN ────────────────────────────
        sent = {}

        async def fake_call(self, action, data):
            sent["action"], sent["data"], sent["gstin"] = action, data, self.gstin
            # Made "now", so the 24-hour cancel window below is open whatever day the test runs.
            return {"ewayBillNo": 331000000123, "ewayBillDate": ewb._portal_time(ewb.now_utc()),
                    "validUpto": "23/12/2026 11:59:00 PM"}
        monkeypatch.setattr(ewb.NicEwbProvider, "_call", fake_call)
        for k in ("NIC_EWB_BASE_URL", "NIC_EWB_CLIENT_ID", "NIC_EWB_CLIENT_SECRET", "NIC_EWB_USERNAME", "NIC_EWB_PASSWORD",
                  "NIC_EWB_PUBLIC_KEY"):
            monkeypatch.setattr(settings, k, "set")
        monkeypatch.setattr(settings, "NIC_EWB_GSTINS", "33ABCDE1234F1Z5")
        assert (await c.get(f"{base}/{walk['id']}/eway-bill", headers=h)).json()["data"]["provider"] == "nic"
        r = await c.post(f"{base}/{walk['id']}/eway-bill", headers=h, json=part_b)
        assert r.status_code == 201, r.text
        nb = r.json()["data"]
        assert (nb["provider"], nb["ewb_no"]) == ("nic", "331000000123")
        assert datetime.fromisoformat(nb["valid_upto"]) == datetime(2026, 12, 23, 23, 59, tzinfo=ewb.IST)
        assert sent["action"] == "GENEWAYBILL" and sent["gstin"] == "33ABCDE1234F1Z5" and sent["data"]["docNo"] == walk["invoice_number"]
        r = await c.post(f"{base}/{walk['id']}/eway-bill/cancel", headers=h, json={"reason": "duplicate", "remark": "Twice"})
        assert r.status_code == 200 and sent["action"] == "CANEWB"
        assert sent["data"] == {"ewbNo": 331000000123, "cancelRsnCode": 1, "cancelRmrk": "Twice"}

        # ── Another company sees none of it ───────────────────────────────
        assert (await c.get(f"{base}/{big['id']}/eway-bill", headers=w.A)).status_code == 404
        assert (await c.post(f"{base}/{big['id']}/eway-bill/check", headers=w.A, json=part_b)).status_code == 404
        assert (await c.post(f"{base}/{small['id']}/eway-bill", headers=w.A, json=part_b)).status_code == 404
        assert (await c.post(cancel, headers=w.A, json={"reason": "others", "remark": "x"})).status_code == 404
        assert (await c.get(f"{API}/documents/invoices/{big['id']}/eway-bill/pdf", headers=w.A)).status_code == 404

    _run(check, http=True)

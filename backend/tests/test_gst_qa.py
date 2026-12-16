"""GST QA fixes D-209..D-213: a GRN carries the vendor's GST (from the PO line,
or given on the line) and its total is the bill (taxable + GST); the GST
registers list sales, credit notes and purchases for a period, in date order.

Run: python -m pytest tests/test_gst_qa.py -q
"""
import uuid
from decimal import Decimal

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today().isoformat()
PERMS = ["purchase.view", "purchase.create", "purchase.approve", "purchase.grn_edit", "inventory.view",
         "inventory.receive", "finance.view", "finance.create", "sales.view", "sales.create"]


def _token(user, company, perms=PERMS):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": perms})
    return {"Authorization": f"Bearer {tok}"}


def test_grn_carries_gst_and_registers_list_it():
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()
        line = {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit)}

        r = await c.post(f"{API}/purchase/vendors", headers=h, json={
            "code": f"G{tag}", "name": f"QA GST V {tag}", "gstin": "33BBBBB0000B1Z5",
            "contacts": [{"name": "QA", "phone": "9876543210", "is_primary": True}]})
        assert r.status_code == 201, r.text
        ven = r.json()["data"]["id"]

        async def po_grn(qty, price, rate, intrastate, **grn_line):
            r = await c.post(f"{API}/purchase/orders", headers=h, json={
                "vendor_id": ven, "warehouse_id": str(w.b.wh), "order_date": TODAY, "intrastate": intrastate,
                "items": [{**line, "ordered_qty": qty, "unit_price": price, "gst_rate": rate}]})
            assert r.status_code == 201, r.text
            po = r.json()["data"]
            assert (await c.post(f"{API}/purchase/orders/{po['id']}/approve", headers=h)).status_code == 200
            r = await c.post(f"{API}/purchase/entries", headers=h, json={
                "purchase_order_id": po["id"], "vendor_id": ven, "warehouse_id": str(w.b.wh), "entry_date": TODAY,
                "items": [{**line, "po_item_id": po["items"][0]["id"], "received_qty": qty, "accepted_qty": qty,
                           "unit_price": price, **grn_line}]})
            assert r.status_code == 201, r.text
            return r.json()["data"]

        # From the PO line: 5 × ₹100 at 5% → ₹12.50 + ₹12.50; the bill is ₹525 and that's what's owed.
        g = await po_grn(5, 100, 5, True)
        assert (Decimal(g["cgst_amount"]), Decimal(g["sgst_amount"]), Decimal(g["igst_amount"])) == (Decimal("12.5"), Decimal("12.5"), 0)
        assert Decimal(g["total_amount"]) == Decimal(g["balance_amount"]) == 525
        assert Decimal(g["items"][0]["gst_rate"]) == 5
        # Interstate PO → IGST; a rate given on the GRN line wins over the PO's.
        gi = await po_grn(10, 100, 12, False)
        assert Decimal(gi["igst_amount"]) == 120 and Decimal(gi["cgst_amount"]) == 0 and gi["intrastate"] is False
        go = await po_grn(1, 100, 12, True, gst_rate=18)
        assert Decimal(go["cgst_amount"]) == 9 and Decimal(go["total_amount"]) == 118

        # No PO: the rate given; none given → no GST.
        async def grn(**extra):
            return await c.post(f"{API}/purchase/entries", headers=h, json={
                "vendor_id": ven, "warehouse_id": str(w.b.wh), "entry_date": TODAY,
                "items": [{**line, "received_qty": 2, "accepted_qty": 2, "unit_price": 50, **extra}]})
        r = await grn(gst_rate=18)
        assert r.status_code == 201 and Decimal(r.json()["data"]["total_amount"]) == 118
        gm = r.json()["data"]
        r = await grn()
        assert r.status_code == 201 and Decimal(r.json()["data"]["total_amount"]) == 100
        for bad in (-5, 150):
            assert (await grn(gst_rate=bad)).status_code == 422

        # Editing works the tax out again; a paid GRN can't drop below what was paid.
        r = await c.put(f"{API}/purchase/entries/{gm['id']}", headers=h, json={
            "items": [{"id": gm["items"][0]["id"], "received_qty": 2, "unit_price": 50, "gst_rate": 12}]})
        assert r.status_code == 200 and Decimal(r.json()["data"]["total_amount"]) == 112, r.text
        r = await c.post(f"{API}/finance/vendor-payments", headers=h, json={
            "vendor_id": ven, "payment_date": TODAY, "amount": 112, "payment_mode": "neft",
            "allocations": [{"purchase_entry_id": gm["id"], "allocated_amount": 112}]})
        assert r.status_code == 201, r.text
        r = await c.put(f"{API}/purchase/entries/{gm['id']}", headers=h, json={
            "items": [{"id": gm["items"][0]["id"], "received_qty": 2, "unit_price": 50, "gst_rate": 0}]})
        assert r.status_code == 422 and "can't go below" in r.text

        # A GRN with no lines (imported) keeps its amounts when its header is edited.
        await conn.execute(text(
            "INSERT INTO purchase_entries (id, company_id, entry_number, vendor_id, warehouse_id, entry_date, status, "
            "taxable_amount, cgst_amount, sgst_amount, igst_amount, total_amount, paid_amount, balance_amount, "
            "payment_status, created_at, updated_at) VALUES (:i, :c, :n, :v, :w, :d, 'confirmed', 1000, 90, 90, 0, "
            "1180, 0, 1180, 'unpaid', now(), now())"),
            {"i": (imp := uuid.uuid4()), "c": w.b.company, "n": f"IMP{tag}", "v": ven, "w": w.b.wh, "d": business_today()})
        r = await c.put(f"{API}/purchase/entries/{imp}", headers=h, json={"notes": "QA header edit"})
        assert r.status_code == 200 and Decimal(r.json()["data"]["total_amount"]) == 1180, r.text

        # Registers: in date order, the period checked, credit notes listed with their tax.
        r = await c.get(f"{API}/finance/gst/input?from_date={TODAY}&to_date={TODAY}", headers=h)
        rows = {x["entry_number"]: x for x in r.json()["data"]}
        assert Decimal(rows[g["entry_number"]]["cgst_amount"]) == Decimal("12.5")
        assert Decimal(rows[gi["entry_number"]]["igst_amount"]) == 120
        for path in ("output", "input", "credit-notes"):
            r = await c.get(f"{API}/finance/gst/{path}?from_date={TODAY}&to_date=2000-01-01", headers=h)
            assert r.status_code == 422, (path, r.status_code)
            r = await c.get(f"{API}/finance/gst/{path}", headers=h)
            assert r.status_code == 200
            dates = [next(v for k, v in x.items() if k.endswith("_date")) for x in r.json()["data"]]
            assert dates == sorted(dates), path

        r = await c.post(f"{API}/sales/customers", headers=h, json={"code": f"C{tag}", "legal_name": f"QA GST C {tag}"})
        cust = r.json()["data"]["id"]
        r = await c.post(f"{API}/finance/credit-notes", headers=h, json={
            "customer_id": cust, "credit_note_date": TODAY, "reason": "QA", "taxable_amount": 100,
            "cgst_amount": 2.5, "sgst_amount": 2.5, "igst_amount": 0, "total_amount": 105})
        assert r.status_code == 201, r.text
        num = r.json()["data"]["credit_note_number"]
        r = await c.get(f"{API}/finance/gst/credit-notes?from_date={TODAY}&to_date={TODAY}", headers=h)
        row = next(x for x in r.json()["data"] if x["credit_note_number"] == num)
        assert Decimal(row["cgst_amount"]) + Decimal(row["sgst_amount"]) == 5 and row["invoice_number"] is None

        # Another company sees none of it; no finance access → 403.
        for path in ("output", "input", "credit-notes"):
            r = await c.get(f"{API}/finance/gst/{path}", headers=w.A)
            assert r.status_code in (200, 403)
            assert f"QA GST V {tag}" not in r.text and f"QA GST C {tag}" not in r.text, path
        r = await c.get(f"{API}/finance/gst/credit-notes", headers=_token(w.b.user, w.b.company, ["sales.view"]))
        assert r.status_code == 403
    _run(check, http=True)

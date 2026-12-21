"""Credit note QA fixes D-195..D-198: a credit note adds up, matches its invoice's
GST, and takes off no more than the invoice still owes — which it then reduces.

Run: python -m pytest tests/test_credit_notes_qa.py -q
"""
import uuid
from decimal import Decimal

from sqlalchemy import text

from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today().isoformat()
PERMS = ["sales.view", "sales.create", "inventory.view", "inventory.receive", "finance.view", "finance.create"]


def _token(user, company, perms=PERMS):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": perms})
    return {"Authorization": f"Bearer {tok}"}


def test_credit_note_reduces_only_what_is_owed():
    async def check(c, conn, w):
        h = _token(w.b.user, w.b.company)
        tag = uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL LIMIT 1"), {"c": w.b.company})).one()
        r = await c.post(f"{API}/inventory/stock-in", headers=h, json={
            "product_id": str(product), "variant_id": str(variant), "warehouse_id": str(w.b.wh), "unit_id": str(unit),
            "quantity": 10, "transaction_date": TODAY, "material_type": "finished_good"})
        assert r.status_code == 201, r.text

        async def customer(code):
            r = await c.post(f"{API}/sales/customers", headers=h, json={"code": f"{code}{tag}", "legal_name": f"QA CN {code} {tag}"})
            assert r.status_code == 201, r.text
            return r.json()["data"]["id"]

        async def invoice(cust):  # 1 × ₹200 + 5% GST (CGST/SGST) = ₹210
            so = (await c.post(f"{API}/sales/orders", headers=h, json={"customer_id": cust, "order_date": TODAY, "customer_po_number": f"PO-{uuid.uuid4().hex[:8]}", "items": [
                {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit), "quantity": 1,
                 "unit_price": 200, "gst_rate": 5}]})).json()["data"]
            dc = (await c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
                "items": [{"so_item_id": so["items"][0]["id"], "product_id": str(product), "quantity": 1}]})).json()["data"]
            r = await c.post(f"{API}/sales/invoices", headers=h, json={"delivery_id": dc["id"], "invoice_date": TODAY})
            assert r.status_code == 201, r.text
            return r.json()["data"]

        cust, other = await customer("C"), await customer("O")
        inv, inv_o = await invoice(cust), await invoice(other)
        assert Decimal(inv["cgst_amount"]) > 0 and Decimal(inv["igst_amount"]) == 0

        base = {"customer_id": cust, "invoice_id": inv["id"], "credit_note_date": TODAY, "reason": "QA",
                "taxable_amount": 40, "cgst_amount": 1, "sgst_amount": 1, "igst_amount": 0, "total_amount": 42}

        def cn(**b):
            return c.post(f"{API}/finance/credit-notes", headers=h, json={**base, **b})

        async def balance():
            return Decimal(str((await conn.execute(text("SELECT balance_amount FROM invoices WHERE id = :i"),
                                                   {"i": inv["id"]})).scalar()))

        async def count():
            return (await conn.execute(text("SELECT count(*) FROM credit_notes WHERE customer_id = :c"), {"c": cust})).scalar()

        # Refused, and nothing is saved or taken off.
        for b in (
            {"taxable_amount": 0, "cgst_amount": 0, "sgst_amount": 0, "total_amount": 0},
            {"taxable_amount": -40, "cgst_amount": -1, "sgst_amount": -1, "total_amount": -42},
            {"total_amount": 500},
            {"cgst_amount": -1, "sgst_amount": 3},
            {"cgst_amount": 0.5, "sgst_amount": 1.5},
            {"cgst_amount": 0, "sgst_amount": 0, "igst_amount": 2},
            {"cgst_amount": 1, "sgst_amount": 1, "igst_amount": 2, "total_amount": 44},
            {"taxable_amount": 400, "cgst_amount": 10, "sgst_amount": 10, "total_amount": 420},
            {"invoice_id": inv_o["id"]},
            {"credit_note_date": "2000-01-01"},
            {"reason": "R" * 600}, {"notes": "n" * 6000},
            {"taxable_amount": 1e15, "cgst_amount": 0, "sgst_amount": 0, "total_amount": 1e15, "invoice_id": None},
        ):
            r = await cn(**b)
            assert r.status_code == 422, (b, r.status_code, r.text[:200])
        assert (await cn(invoice_id=str(uuid.uuid4()))).status_code == 404
        assert (await cn(customer_id=str(uuid.uuid4()), invoice_id=None)).status_code == 404
        assert await count() == 0 and await balance() == 210

        # Against the invoice: it owes ₹42 less; a receipt can then take only the rest.
        r = await cn()
        assert r.status_code == 201, r.text
        d = r.json()["data"]
        assert d["invoice_number"] == inv["invoice_number"]
        assert await balance() == 168
        r = await c.get(f"{API}/sales/invoices/{inv['id']}", headers=h)
        assert Decimal(r.json()["data"]["credited_amount"]) == 42
        r = await c.get(f"{API}/finance/open-invoices?customer_id={cust}", headers=h)
        assert [Decimal(i["balance_amount"]) for i in r.json()["data"]] == [Decimal("168.00")]
        pay = {"customer_id": cust, "payment_date": TODAY, "payment_mode": "neft"}
        r = await c.post(f"{API}/finance/payments", headers=h, json={**pay, "amount": 200, "allocations": [
            {"invoice_id": inv["id"], "allocated_amount": 200}]})
        assert r.status_code == 422 and "left to pay" in r.text
        r = await c.post(f"{API}/finance/payments", headers=h, json={**pay, "amount": 168, "allocations": [
            {"invoice_id": inv["id"], "allocated_amount": 168}]})
        assert r.status_code == 201, r.text
        st = (await conn.execute(text("SELECT status, balance_amount FROM invoices WHERE id = :i"), {"i": inv["id"]})).one()
        assert st[0] == "paid" and st[1] == 0
        r = await cn(taxable_amount=10, cgst_amount=0.25, sgst_amount=0.25, total_amount=10.5)
        assert r.status_code == 422 and "left to pay" in r.text

        # On account (no invoice): saved, and the ledger shows both.
        r = await cn(invoice_id=None, taxable_amount=100, cgst_amount=0, sgst_amount=0, total_amount=100)
        assert r.status_code == 201, r.text
        ledger = (await c.get(f"{API}/finance/ledger/customer/{cust}", headers=h)).json()["data"]
        assert sum(1 for e in ledger if e["doc_type"] == "CreditNote") == 2

        for qs in ("page=0", "page_size=0", "page_size=5000"):
            assert (await c.get(f"{API}/finance/credit-notes?{qs}", headers=h)).status_code == 422, qs

        # Another company can't read it or credit this company's invoice.
        assert (await c.get(f"{API}/finance/credit-notes/{d['id']}", headers=w.A)).status_code == 404
        r = await c.post(f"{API}/finance/credit-notes", headers=w.A, json={**base, "customer_id": other, "invoice_id": inv_o["id"]})
        assert r.status_code == 404
    _run(check, http=True)

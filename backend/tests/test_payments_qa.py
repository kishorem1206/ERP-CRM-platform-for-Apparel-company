"""Customer receipt QA fixes D-182..D-184: money is applied only to what this customer owes.

Run: python -m pytest tests/test_payments_qa.py -q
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


def test_receipt_applies_only_what_is_owed():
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
            r = await c.post(f"{API}/sales/customers", headers=h, json={"code": f"{code}{tag}", "legal_name": f"QA PAY {code} {tag}"})
            assert r.status_code == 201, r.text
            return r.json()["data"]["id"]

        async def invoice(cust):  # 1 × ₹200 + 5% GST = ₹210
            so = (await c.post(f"{API}/sales/orders", headers=h, json={"customer_id": cust, "order_date": TODAY, "customer_po_number": f"PO-{uuid.uuid4().hex[:8]}", "items": [
                {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit), "quantity": 1,
                 "unit_price": 200, "gst_rate": 5}]})).json()["data"]
            dc = (await c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
                "items": [{"so_item_id": so["items"][0]["id"], "product_id": str(product), "quantity": 1}]})).json()["data"]
            r = await c.post(f"{API}/sales/invoices", headers=h, json={"delivery_id": dc["id"], "invoice_date": TODAY})
            assert r.status_code == 201, r.text
            return r.json()["data"]

        cust, other = await customer("P"), await customer("O")
        inv1, inv2, inv_o = await invoice(cust), await invoice(cust), await invoice(other)

        def pay(amount=100, allocs=None, **b):
            return c.post(f"{API}/finance/payments", headers=h, json={
                "customer_id": cust, "payment_date": TODAY, "amount": amount, "payment_mode": "neft",
                "allocations": allocs if allocs is not None else [{"invoice_id": inv1["id"], "allocated_amount": amount}], **b})

        async def paid(inv):
            return Decimal(str((await conn.execute(text("SELECT paid_amount FROM invoices WHERE id = :i"), {"i": inv["id"]})).scalar()))

        # Refused, and no invoice moves.
        for amount, allocs, extra in (
            (0, [], {}), (-5, [], {}),
            (100, [{"invoice_id": inv1["id"], "allocated_amount": 150}], {}),
            (250, [{"invoice_id": inv1["id"], "allocated_amount": 250}], {}),
            (100, [{"invoice_id": inv1["id"], "allocated_amount": -10}], {}),
            (100, [{"invoice_id": inv_o["id"], "allocated_amount": 100}], {}),
            (300, [{"invoice_id": inv1["id"], "allocated_amount": 150}, {"invoice_id": inv1["id"], "allocated_amount": 150}], {}),
            (100, None, {"reference": "R" * 150}), (100, None, {"notes": "n" * 6000}), (1e15, [], {}),
            (100, None, {"payment_date": "2000-01-01"}),
        ):
            r = await pay(amount, allocs, **extra)
            assert r.status_code == 422, (amount, allocs, extra, r.status_code, r.text[:200])
        assert (await pay(50, [{"invoice_id": str(uuid.uuid4()), "allocated_amount": 50}])).status_code == 404
        assert (await pay(50, [], customer_id=str(uuid.uuid4()))).status_code == 404
        assert await paid(inv1) == 0 and await paid(inv_o) == 0

        # Part, then the rest across two invoices; then nothing more; an advance is kept.
        r = await pay(100)
        assert r.status_code == 201, r.text
        assert r.json()["data"]["allocations"][0]["invoice_number"] == inv1["invoice_number"]
        st = (await conn.execute(text("SELECT status, balance_amount FROM invoices WHERE id = :i"), {"i": inv1["id"]})).one()
        assert st[0] == "partial" and st[1] == Decimal("110.00")
        r = await pay(400, [{"invoice_id": inv1["id"], "allocated_amount": 110}, {"invoice_id": inv2["id"], "allocated_amount": 210}])
        assert r.status_code == 201, r.text
        d = r.json()["data"]
        assert Decimal(d["applied_amount"]) == 320 and Decimal(d["advance_amount"]) == 80
        assert await paid(inv1) == 210 and await paid(inv2) == 210
        r = await pay(10, [{"invoice_id": inv1["id"], "allocated_amount": 10}])
        assert r.status_code == 422 and "left to pay" in r.text

        # Open invoices for the receipt form: only the other customer's is left.
        r = await c.get(f"{API}/finance/open-invoices", headers=_token(w.b.user, w.b.company, ["finance.view"]))
        assert r.status_code == 200, r.text
        ids = {i["id"] for i in r.json()["data"]}
        assert inv_o["id"] in ids and inv1["id"] not in ids and inv2["id"] not in ids

        for qs in ("page=0", "page_size=0", "page_size=5000"):
            assert (await c.get(f"{API}/finance/payments?{qs}", headers=h)).status_code == 422, qs

        # Another company can't read it, pay this company's invoice, or see its open invoices.
        assert (await c.get(f"{API}/finance/payments/{d['id']}", headers=w.A)).status_code == 404
        r = await c.post(f"{API}/finance/payments", headers=w.A, json={
            "customer_id": other, "payment_date": TODAY, "amount": 5,
            "allocations": [{"invoice_id": inv_o["id"], "allocated_amount": 5}]})
        assert r.status_code == 404
        r = await c.get(f"{API}/finance/open-invoices", headers=w.A)
        assert r.status_code in (200, 403) and inv_o["id"] not in {i["id"] for i in (r.json().get("data") or [])}
    _run(check, http=True)

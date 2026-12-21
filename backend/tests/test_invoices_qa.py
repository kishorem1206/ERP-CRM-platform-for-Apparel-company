"""Sales invoice QA fixes D-165..D-169, D-174: goods are billed once, to the right customer.

Run: python -m pytest tests/test_invoices_qa.py -q
"""
import uuid
from decimal import Decimal

from sqlalchemy import text

from app.api.v1.endpoints import documents
from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today().isoformat()
PERMS = ["sales.view", "sales.create", "sales.edit", "inventory.view", "inventory.receive"]


def _token(user, company):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": PERMS})
    return {"Authorization": f"Bearer {tok}"}


def test_invoice_bills_goods_once(monkeypatch):
    printed = {}

    def capture(**kw):
        printed["doc"] = kw
        return b"%PDF"
    monkeypatch.setattr(documents, "render_tax_invoice_pdf", capture)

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

        async def customer(code, name):
            r = await c.post(f"{API}/sales/customers", headers=h, json={"code": f"{code}{tag}", "legal_name": f"{name} {tag}"})
            assert r.status_code == 201, r.text
            return r.json()["data"]["id"]
        cust, other = await customer("I", "QA INV"), await customer("O", "QA OTH")

        async def order(q=4, disc=0):
            r = await c.post(f"{API}/sales/orders", headers=h, json={"customer_id": cust, "order_date": TODAY, "customer_po_number": f"PO-{uuid.uuid4().hex[:8]}", "items": [
                {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit), "quantity": q,
                 "unit_price": 200, "discount_pct": disc, "gst_rate": 5}]})
            assert r.status_code == 201, r.text
            return r.json()["data"]

        async def challan(so, q=1):
            r = await c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
                "items": [{"so_item_id": so["items"][0]["id"], "product_id": str(product), "quantity": q}]})
            assert r.status_code == 201, r.text
            return r.json()["data"]

        def invoice(**b):
            return c.post(f"{API}/sales/invoices", headers=h, json={"invoice_date": TODAY, **b})

        so1 = await order(4, disc=10)
        dc1, dc2 = await challan(so1), await challan(so1)
        so2 = await order(2)

        # A challan bills qty × the order line's price, less discount, plus GST; its order is recorded.
        r = await invoice(delivery_id=dc1["id"])
        assert r.status_code == 201, r.text
        inv = r.json()["data"]
        assert Decimal(inv["taxable_amount"]) == Decimal("180.00") and Decimal(inv["total_amount"]) == Decimal("189.00")
        assert inv["sales_order_id"] == so1["id"] and inv["customer_id"] == cust
        assert inv["sales_order_number"] == so1["order_number"] and inv["delivery_number"] == dc1["delivery_number"]

        # Refusals: twice, wrong customer, wrong order, nothing to bill, bad dates, unknown ids.
        assert (await invoice(delivery_id=dc1["id"])).status_code == 422
        assert (await invoice(delivery_id=dc2["id"], customer_id=other)).status_code == 422
        assert (await invoice(delivery_id=dc2["id"], sales_order_id=so2["id"])).status_code == 422
        assert (await invoice(customer_id=cust)).status_code == 422
        assert (await invoice(delivery_id=dc2["id"], due_date="2000-01-01")).status_code == 422
        assert (await invoice(delivery_id=dc2["id"], invoice_date="2000-01-01")).status_code == 422
        assert (await invoice(delivery_id=dc2["id"], notes="n" * 6000)).status_code == 422
        assert (await invoice(delivery_id=str(uuid.uuid4()))).status_code == 404
        assert (await invoice(sales_order_id=str(uuid.uuid4()))).status_code == 404

        # An order is billed whole or by its challans, never both, and only once.
        r = await invoice(sales_order_id=so1["id"])
        assert r.status_code == 422 and "billed by challan" in r.text
        r = await invoice(sales_order_id=so2["id"])
        assert r.status_code == 201 and Decimal(r.json()["data"]["total_amount"]) == Decimal("420.00")
        assert (await invoice(sales_order_id=so2["id"])).status_code == 422
        so3 = await order(1)
        await c.post(f"{API}/sales/orders/{so3['id']}/cancel", headers=h)
        r = await invoice(sales_order_id=so3["id"])
        assert r.status_code == 422 and "cancelled" in r.text
        n = (await conn.execute(text("SELECT count(*) FROM invoices WHERE customer_id = :c"), {"c": cust})).scalar()
        assert n == 2, "only the two good invoices were saved"


        # The printed line carries the order line's discount: its value (1 at
        # 200) less the discount row comes to the taxable amount.
        r = await c.get(f"{API}/documents/invoices/{inv['id']}/pdf", headers=h)
        assert r.status_code == 200, r.text
        line = printed["doc"]["groups"][0]
        assert line["discount"] == "10" and line["amount"] == "₹200.00", line
        totals = dict(printed["doc"]["totals"])
        assert totals["Less: Discount"] == "-₹20.00" and totals["Taxable value"] == "₹180.00", totals
        # The challan invoice keeps its share of the order's discount.
        got = (await c.get(f"{API}/sales/invoices/{inv['id']}", headers=h)).json()["data"]
        assert (Decimal(got["subtotal"]), Decimal(got["discount_amount"]), Decimal(got["taxable_amount"])) == (200, 20, 180)
        # One saved before that (discount stored as 0) still prints the discount row.
        await conn.execute(text("UPDATE invoices SET discount_amount = 0 WHERE id = :i"), {"i": inv["id"]})
        assert (await c.get(f"{API}/documents/invoices/{inv['id']}/pdf", headers=h)).status_code == 200
        assert dict(printed["doc"]["totals"])["Less: Discount"] == "-₹20.00"

        for qs in ("page=0", "page_size=0", "page_size=5000", "status=bogus"):
            assert (await c.get(f"{API}/sales/invoices?{qs}", headers=h)).status_code == 422, qs

        # Another company can't read it or invoice this company's challan.
        assert (await c.get(f"{API}/sales/invoices/{inv['id']}", headers=w.A)).status_code == 404
        r = await c.post(f"{API}/sales/invoices", headers=w.A, json={"invoice_date": TODAY, "delivery_id": dc2["id"]})
        assert r.status_code == 404

        # Numbers carry on after the highest one used: with the challan invoice
        # gone, counting rows would hand out the whole-order invoice's number again.
        so5 = await order(1)
        dc5 = await challan(so5)
        await conn.execute(text("DELETE FROM invoices WHERE id = :i"), {"i": inv["id"]})
        r = await invoice(delivery_id=dc5["id"])
        assert r.status_code == 201, r.text
        numbers = (await conn.execute(text(
            "SELECT invoice_number FROM invoices WHERE company_id = :c"), {"c": w.b.company})).scalars().all()
        assert len(numbers) == len(set(numbers)) and r.json()["data"]["invoice_number"] == max(numbers)
    _run(check, http=True)

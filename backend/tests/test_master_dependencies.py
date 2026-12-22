"""ERP dependency audit, phase 2 fixes (D-328..D-332, H5).

New documents refuse masters that are switched off (customer, vendor,
warehouse, product); history that already uses them still opens. A price
list that priced an order form can't be deleted. An issued invoice prints
the buyer as they were when it was issued.

Run: python -m pytest tests/test_master_dependencies.py -q
"""
import uuid
from datetime import date, timedelta

from sqlalchemy import text

import app.api.v1.endpoints.documents as documents
from app.core.security import create_access_token
from app.utils.dates import business_today
from tests.test_tenant_rls import API, _run

TODAY = business_today().isoformat()
PERMS = ["sales.view", "sales.create", "sales.edit", "inventory.view", "inventory.receive",
         "purchase.view", "purchase.create", "master_data.create", "master_data.delete"]


def _token(user, company):
    tok = create_access_token({"sub": str(user), "company_id": str(company), "email": "t", "permissions": PERMS})
    return {"Authorization": f"Bearer {tok}"}


def test_inactive_masters_refused_on_new_documents_and_price_list_kept():
    async def check(c, conn, w):
        co, h, tag = w.b.company, _token(w.b.user, w.b.company), uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL AND p.is_active AND v.is_active LIMIT 1"), {"c": co})).one()
        line = {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit),
                "quantity": 1, "unit_price": 100, "gst_rate": 5}
        cust = (await c.post(f"{API}/sales/customers", headers=h,
                             json={"code": f"MD{tag}", "legal_name": f"QA Dep {tag}"})).json()["data"]["id"]

        def order(po, **extra):
            return c.post(f"{API}/sales/orders", headers=h, json={
                "customer_id": cust, "order_date": TODAY, "customer_po_number": f"{po}-{tag}", "items": [line], **extra})

        so = await order("A")
        assert so.status_code == 201, so.text
        so = so.json()["data"]

        # D-332: a list that priced an order form (and no customer) stays.
        pl = (await c.post(f"{API}/sales/price-lists", headers=h, json={"name": f"Dep {tag}"})).json()["data"]["id"]
        priced = await order("PL", price_list_id=pl)
        assert priced.status_code == 201, priced.text
        r = await c.delete(f"{API}/sales/price-lists/{pl}", headers=h)
        assert r.status_code == 409, r.text
        assert (await conn.execute(text("SELECT price_list_id FROM sales_orders WHERE id = :i"),
                                   {"i": priced.json()["data"]["id"]})).scalar() is not None
        unused = (await c.post(f"{API}/sales/price-lists", headers=h, json={"name": f"Dep free {tag}"})).json()["data"]["id"]
        assert (await c.delete(f"{API}/sales/price-lists/{unused}", headers=h)).status_code == 200

        # D-328: customer switched off -> no new order form or quotation; its order still opens.
        assert (await c.patch(f"{API}/sales/customers/{cust}", headers=h, json={"is_active": False})).status_code == 200
        r = await order("B")
        assert r.status_code == 422 and r.json()["error"]["code"] == "INACTIVE_CUSTOMER", r.text
        r = await c.post(f"{API}/sales/quotations", headers=h, json={
            "customer_id": cust, "quotation_date": TODAY, "items": [line]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "INACTIVE_CUSTOMER", r.text
        assert (await c.get(f"{API}/sales/orders/{so['id']}", headers=h)).status_code == 200
        await c.patch(f"{API}/sales/customers/{cust}", headers=h, json={"is_active": True})

        # D-330: no packing list out of a warehouse that is switched off.
        await conn.execute(text("UPDATE warehouses SET is_active = false WHERE id = :w"), {"w": w.b.wh})
        r = await c.post(f"{API}/sales/deliveries", headers=h, json={
            "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
            "items": [{"so_item_id": so["items"][0]["id"], "product_id": str(product), "quantity": 1}]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "INACTIVE_WAREHOUSE", r.text

        # D-329: no PO for a vendor, or into a warehouse, that is switched off.
        vendor = uuid.uuid4()
        await conn.execute(text("INSERT INTO vendors (id, company_id, code, name, is_active, created_at, updated_at) "
                                "VALUES (:i, :c, :code, :n, false, now(), now())"),
                           {"i": vendor, "c": co, "code": f"DV{tag}", "n": f"QA Off Vendor {tag}"})
        po = {"vendor_id": str(vendor), "order_date": TODAY, "items": [
            {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit), "ordered_qty": 1, "unit_price": 10}]}
        r = await c.post(f"{API}/purchase/orders", headers=h, json=po)
        assert r.status_code == 422 and r.json()["error"]["code"] == "INACTIVE_VENDOR", r.text
        await conn.execute(text("UPDATE vendors SET is_active = true WHERE id = :v"), {"v": vendor})
        r = await c.post(f"{API}/purchase/orders", headers=h, json={**po, "warehouse_id": str(w.b.wh)})
        assert r.status_code == 422 and r.json()["error"]["code"] == "INACTIVE_WAREHOUSE", r.text
        await conn.execute(text("UPDATE warehouses SET is_active = true WHERE id = :w"), {"w": w.b.wh})
        assert (await c.post(f"{API}/purchase/orders", headers=h, json=po)).status_code == 201

        # D-331: a product switched off can't go on a new order form or PO.
        await conn.execute(text("UPDATE products SET is_active = false WHERE id = :p"), {"p": product})
        r = await order("C")
        assert r.status_code == 422 and r.json()["error"]["code"] == "INACTIVE_PRODUCT", r.text
        r = await c.post(f"{API}/purchase/orders", headers=h, json=po)
        assert r.status_code == 422 and r.json()["error"]["code"] == "INACTIVE_PRODUCT", r.text
        await conn.execute(text("UPDATE products SET is_active = true WHERE id = :p"), {"p": product})
        await conn.execute(text("UPDATE product_variants SET is_active = false WHERE id = :v"), {"v": variant})
        r = await order("D")
        assert r.status_code == 422 and r.json()["error"]["code"] == "INACTIVE_SKU", r.text
        await conn.execute(text("UPDATE product_variants SET is_active = true WHERE id = :v"), {"v": variant})
    _run(check, http=True)


def test_issued_invoice_keeps_the_buyer_as_issued(monkeypatch):
    printed = {}

    def fake_pdf(**args):
        printed.update(args)
        return b"%PDF-1.4 invoice"
    monkeypatch.setattr(documents, "render_tax_invoice_pdf", fake_pdf)

    async def check(c, conn, w):
        co, h, tag = w.b.company, _token(w.b.user, w.b.company), uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL AND p.is_active AND v.is_active LIMIT 1"), {"c": co})).one()
        assert (await c.post(f"{API}/inventory/stock-in", headers=h, json={
            "product_id": str(product), "variant_id": str(variant), "warehouse_id": str(w.b.wh), "unit_id": str(unit),
            "quantity": 5, "transaction_date": TODAY, "material_type": "finished_good"})).status_code == 201
        cust = (await c.post(f"{API}/sales/customers", headers=h, json={
            "code": f"SN{tag}", "legal_name": f"QA Snap {tag}", "gstin": "33AAAAA0000A1Z5"})).json()["data"]["id"]
        so = (await c.post(f"{API}/sales/orders", headers=h, json={
            "customer_id": cust, "order_date": TODAY, "customer_po_number": f"SN-{tag}", "items": [
                {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit),
                 "quantity": 1, "unit_price": 100, "gst_rate": 5}]})).json()["data"]
        dc = (await c.post(f"{API}/sales/deliveries", headers=h, json={
            "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
            "items": [{"so_item_id": so["items"][0]["id"], "product_id": str(product), "quantity": 1}]})).json()["data"]
        inv = (await c.post(f"{API}/sales/invoices", headers=h, json={"delivery_id": dc["id"], "invoice_date": TODAY})).json()["data"]
        snap = (await conn.execute(text("SELECT buyer_snapshot FROM invoices WHERE id = :i"), {"i": inv["id"]})).scalar()
        assert snap["billed_to"]["name"] == f"QA Snap {tag}" and snap["billed_to"]["gstin"] == "33AAAAA0000A1Z5"

        assert (await c.patch(f"{API}/sales/customers/{cust}", headers=h, json={
            "legal_name": f"QA Snap {tag} Renamed", "gstin": "33BBBBB1111B1Z5"})).status_code == 200
        r = await c.get(f"{API}/documents/invoices/{inv["id"]}/pdf", headers=h)
        assert r.status_code == 200, r.text
        assert printed["billed_to"]["name"] == f"QA Snap {tag}" and printed["billed_to"]["gstin"] == "33AAAAA0000A1Z5"

        # An invoice from before the change (no copy) still prints the current details.
        await conn.execute(text("UPDATE invoices SET buyer_snapshot = NULL WHERE id = :i"), {"i": inv["id"]})
        await c.get(f"{API}/documents/invoices/{inv["id"]}/pdf", headers=h)
        assert printed["billed_to"]["name"] == f"QA Snap {tag} Renamed"
    _run(check, http=True)


def test_brand_used_only_by_a_style_cannot_be_deleted():
    """D-333: styles.brand_id was ON DELETE SET NULL, so the delete went
    through and blanked the style's brand."""
    async def check(c, conn, w):
        co, h, tag = w.b.company, _token(w.b.user, w.b.company), uuid.uuid4().hex[:6]
        brand = (await c.post(f"{API}/master/brands", headers=h, json={"name": f"Dep Brand {tag}"})).json()["data"]["id"]
        style = uuid.uuid4()
        await conn.execute(text("INSERT INTO styles (id, company_id, code, name, brand_id, fabric_source, version, is_active, created_at, updated_at) "
                                "VALUES (:i, :c, :code, :n, :b, 'yarn', 1, true, now(), now())"),
                           {"i": style, "c": co, "code": f"DS{tag}", "n": f"Dep Style {tag}", "b": brand})
        r = await c.delete(f"{API}/master/brands/{brand}", headers=h)
        assert r.status_code == 409, r.text
        assert str((await conn.execute(text("SELECT brand_id FROM styles WHERE id = :i"), {"i": style})).scalar()) == brand
    _run(check, http=True)


def test_challan_invoice_due_date_follows_credit_days():
    """D-337: an invoice of one challan (or a whole order) with no due date
    typed was saved with none; an invoice of packing lists took the
    customer's credit days. Both now do; a typed date still wins."""
    async def check(c, conn, w):
        co, h, tag = w.b.company, _token(w.b.user, w.b.company), uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL AND p.is_active AND v.is_active LIMIT 1"), {"c": co})).one()
        assert (await c.post(f"{API}/inventory/stock-in", headers=h, json={
            "product_id": str(product), "variant_id": str(variant), "warehouse_id": str(w.b.wh), "unit_id": str(unit),
            "quantity": 5, "transaction_date": TODAY, "material_type": "finished_good"})).status_code == 201
        cust = (await c.post(f"{API}/sales/customers", headers=h, json={
            "code": f"CD{tag}", "legal_name": f"QA Credit {tag}", "credit_days": 45})).json()["data"]["id"]
        so = (await c.post(f"{API}/sales/orders", headers=h, json={
            "customer_id": cust, "order_date": TODAY, "customer_po_number": f"CD-{tag}", "items": [
                {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit),
                 "quantity": 2, "unit_price": 100, "gst_rate": 5}]})).json()["data"]

        async def bill(due=None):
            dc = (await c.post(f"{API}/sales/deliveries", headers=h, json={
                "sales_order_id": so["id"], "warehouse_id": str(w.b.wh), "delivery_date": TODAY,
                "items": [{"so_item_id": so["items"][0]["id"], "product_id": str(product), "quantity": 1}]})).json()["data"]
            body = {"delivery_id": dc["id"], "invoice_date": TODAY} | ({"due_date": due} if due else {})
            r = await c.post(f"{API}/sales/invoices", headers=h, json=body)
            assert r.status_code == 201, r.text
            return r.json()["data"]["due_date"]
        assert await bill() == (date.fromisoformat(TODAY) + timedelta(days=45)).isoformat()
        typed = (date.fromisoformat(TODAY) + timedelta(days=10)).isoformat()
        assert await bill(typed) == typed
    _run(check, http=True)


def test_unknown_product_and_over_accepted_grn_are_refused_cleanly():
    """D-340: an order line or GRN line naming a product that doesn't exist
    failed on the foreign key (500). D-342: a GRN line accepting more than
    was received put the larger figure into stock."""
    async def check(c, conn, w):
        co, h, tag = w.b.company, _token(w.b.user, w.b.company), uuid.uuid4().hex[:6]
        product, variant, unit = (await conn.execute(text(
            "SELECT p.id, v.id, p.unit_id FROM products p JOIN product_variants v ON v.product_id = p.id "
            "WHERE p.company_id = :c AND p.unit_id IS NOT NULL AND p.is_active AND v.is_active LIMIT 1"), {"c": co})).one()
        cust = (await c.post(f"{API}/sales/customers", headers=h,
                             json={"code": f"UK{tag}", "legal_name": f"QA Unknown {tag}"})).json()["data"]["id"]
        ghost = str(uuid.uuid4())
        good = {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit), "quantity": 1, "unit_price": 10}
        orders = (await conn.execute(text("SELECT count(*) FROM sales_orders WHERE company_id = :c"), {"c": co})).scalar()
        r = await c.post(f"{API}/sales/orders", headers=h, json={
            "customer_id": cust, "order_date": TODAY, "customer_po_number": f"UK-{tag}",
            "items": [good, {"product_id": ghost, "unit_id": str(unit), "quantity": 1, "unit_price": 10}]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "PRODUCT_NOT_FOUND", r.text
        r = await c.post(f"{API}/sales/orders", headers=h, json={
            "customer_id": cust, "order_date": TODAY, "customer_po_number": f"UK2-{tag}", "items": [good | {"variant_id": ghost}]})
        assert r.status_code == 422, r.text   # refused by the line check (the SKU isn't the product's)
        assert (await conn.execute(text("SELECT count(*) FROM sales_orders WHERE company_id = :c"), {"c": co})).scalar() == orders

        vendor = (await c.post(f"{API}/purchase/vendors", headers=h, json={
            "code": f"UV{tag}", "name": f"QA Unknown Vendor {tag}", "vendor_type": "supplier",
            "contacts": [{"name": "QA", "phone": "9876543210"}]})).json()["data"]["id"]
        grn = {"vendor_id": vendor, "warehouse_id": str(w.b.wh), "entry_date": TODAY}
        line = {"product_id": str(product), "variant_id": str(variant), "unit_id": str(unit), "unit_price": 10}
        moves = (await conn.execute(text("SELECT count(*) FROM inventory_transactions WHERE company_id = :c"), {"c": co})).scalar()
        r = await c.post(f"{API}/purchase/entries", headers=h, json=grn | {"items": [
            line | {"received_qty": 5, "accepted_qty": 5}, line | {"received_qty": 5, "accepted_qty": 9}]})
        assert r.status_code == 422, r.text
        r = await c.post(f"{API}/purchase/entries", headers=h, json=grn | {"items": [
            line | {"received_qty": 5, "accepted_qty": 4, "rejected_qty": 2}]})
        assert r.status_code == 422, r.text
        r = await c.post(f"{API}/purchase/entries", headers=h, json=grn | {"items": [
            line | {"product_id": ghost, "variant_id": None, "received_qty": 1, "accepted_qty": 1}]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "PRODUCT_NOT_FOUND", r.text
        assert (await conn.execute(text("SELECT count(*) FROM inventory_transactions WHERE company_id = :c"), {"c": co})).scalar() == moves
        r = await c.post(f"{API}/purchase/entries", headers=h, json=grn | {"items": [
            line | {"received_qty": 5, "accepted_qty": 3, "rejected_qty": 2}]})
        assert r.status_code == 201, r.text
    _run(check, http=True)


def test_document_numbers_are_taken_one_at_a_time():
    """D-341: numbers are the highest used + 1. Two documents saved at the
    same moment read the same highest number and the second failed on the
    unique index (500). The second now waits for the first."""
    import asyncio
    from app.db.session import AsyncSessionLocal
    from app.models.sales import SalesOrder
    from app.services.sales import _next_seq

    async def go():
        async with AsyncSessionLocal() as s1, AsyncSessionLocal() as s2:
            co = (await s1.execute(text("SELECT company_id FROM sales_orders LIMIT 1"))).scalar()
            first = await _next_seq(s1, "SO", co, SalesOrder)        # holds the numbering lock
            second = asyncio.create_task(_next_seq(s2, "SO", co, SalesOrder))
            await asyncio.sleep(0.5)
            waited = not second.done()
            await s1.rollback()                                       # first transaction ends
            got = await asyncio.wait_for(second, 5)
            await s2.rollback()
            return first, waited, got
    first, waited, got = asyncio.run(go())
    assert waited, "the second number was handed out while the first was still being saved"
    assert first.startswith("SO") and got == first

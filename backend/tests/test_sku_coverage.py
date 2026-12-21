"""SKU and style-name dependency test.

A line's SKU is its variant's SKU (size / colour / dia) or, for a product with
no variants (most raw materials), the product code. Every place that hands a
product line to a screen or a PDF must carry the product name and that SKU;
lots must carry their style's code; renaming a size / colour / style part must
rebuild the SKUs that use it; and a style can only make a finished good.

Run one test at a time: python -m pytest tests/test_sku_coverage.py::<test> -q
"""
import importlib
import inspect
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import BaseModel
from sqlalchemy import select, text

from app.api.v1.endpoints import documents
from app.domain.business_rules import BusinessRulesError
from app.models.master import Product, ProductVariant
from app.services.production import ProductionService
from app.services.sku import ensure_variant
from tests.test_fabric_lifecycle import _grn
from tests.test_tenant_rls import API, _run

D = __import__("decimal").Decimal

# Line schemas that reach a screen. Each must be able to carry the name and SKU.
LINE_SCHEMAS = {
    "app.schemas.purchase": ["POItemOut", "GRNItemOut"],
    "app.schemas.sales": ["QuotationItemOut", "SOItemOut", "DeliveryItemOut", "SalesReturnItemOut", "PriceHistoryOut", "InvoiceItemOut", "ReturnableLineOut"],
    "app.schemas.production": ["MISItemOut", "ProductionOutputOut", "LotDispatchLineOut", "LotSkuProgressOut"],
    "app.schemas.inventory": ["TransactionOut", "StockBalanceRow"],
}


def test_every_line_schema_can_carry_name_and_sku():
    missing = []
    for module, names in LINE_SCHEMAS.items():
        mod = importlib.import_module(module)
        for name in names:
            fields = getattr(mod, name).model_fields
            missing += [f"{name}.{f}" for f in ("product_name", "sku") if f not in fields]
    assert missing == []


def test_no_line_schema_is_left_out_of_the_list():
    """A new *Out schema with product_id must be added to LINE_SCHEMAS (and
    filled with attach_skus) or consciously listed here."""
    deliberate = {
        # Not a product line, or already carries the SKU in its own words.
        "ProductOut", "ProductVariantOut", "PriceListItemOut", "LotOut", "StyleOut", "StyleDetailOut",
        "LotMaterialOut", "LotPackingMaterialOut", "StyleFabricOut", "StylePackingMaterialOut",
        "StylePackingMaterialSizeOut", "LeadProductOut", "LotAllocationOut", "FabricBatchOut",
    }
    listed = {n for names in LINE_SCHEMAS.values() for n in names}
    found = set()
    for module in LINE_SCHEMAS:
        mod = importlib.import_module(module)
        for name, cls in inspect.getmembers(mod, inspect.isclass):
            if (issubclass(cls, BaseModel) and name.endswith("Out") and cls.__module__ == module
                    and "product_id" in cls.model_fields):
                found.add(name)
    assert found - listed - deliberate == set()


async def _customer(conn, company):
    cid = uuid4()
    await conn.execute(text("INSERT INTO customers (id, company_id, code, legal_name) VALUES (:i, :c, :code, 'SKU Test Customer')"),
                       {"i": cid, "c": company, "code": f"SKU{cid.hex[:6]}"})
    return cid


def _assert_lines(lines, where):
    assert lines, f"{where}: no lines returned"
    for line in lines:
        assert line.get("product_name"), f"{where}: line without product name"
        assert line.get("sku"), f"{where}: line without SKU"


def test_purchase_sales_and_stock_lines_carry_name_and_sku():
    async def check(c, conn, w):
        b = w.b
        code = (await conn.execute(text("SELECT code FROM products WHERE id = :p"), {"p": b.yarn})).scalar_one()

        # Purchase orders: list and detail.
        r = await c.get(f"{API}/purchase/orders", headers=w.B)
        po = next(o for o in r.json()["data"] if o["id"] == str(w.po.id))
        _assert_lines(po["items"], "PO list")
        assert po["items"][0]["sku"] == code
        _assert_lines((await c.get(f"{API}/purchase/orders/{w.po.id}", headers=w.B)).json()["data"]["items"], "PO detail")

        # Goods receipt.
        from sqlalchemy.ext.asyncio import AsyncSession
        db = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
        await _grn(db, b, b.yarn, D("10"), D("100"), date.today())
        await db.commit()
        entries = (await c.get(f"{API}/purchase/entries", headers=w.B)).json()["data"]
        _assert_lines([i for e in entries for i in e["items"]], "GRN list")
        _assert_lines((await c.get(f"{API}/purchase/entries/{entries[0]['id']}", headers=w.B)).json()["data"]["items"], "GRN detail")

        # Stock ledger and balance: a raw material with no variant shows its code.
        tx = (await c.get(f"{API}/inventory/transactions", headers=w.B, params={"product_id": str(b.yarn)})).json()["data"]
        _assert_lines(tx, "stock ledger")
        assert tx[0]["sku"] == code
        bal = (await c.get(f"{API}/inventory/balance", headers=w.B, params={"product_id": str(b.yarn)})).json()["data"]
        _assert_lines(bal, "stock balance")

        # Sales quotation and order.
        customer = await _customer(conn, b.company)
        line = {"product_id": str(b.yarn), "quantity": 2, "unit_id": str(b.kg), "unit_price": 50}
        r = await c.post(f"{API}/sales/quotations", headers=w.B, json={
            "customer_id": str(customer), "quotation_date": str(date.today()),
            "items": [{**line, "description": "Own wording"}]})
        assert r.status_code == 201, r.text
        q = r.json()["data"]
        _assert_lines(q["items"], "quotation")
        _assert_lines((await c.get(f"{API}/sales/quotations", headers=w.B)).json()["data"][0]["items"], "quotation list")
        r = await c.post(f"{API}/sales/orders", headers=w.B, json={
            "customer_id": str(customer), "order_date": str(date.today()),
            "customer_po_number": f"PO-{uuid4().hex[:8]}", "items": [line]})
        assert r.status_code == 201, r.text
        _assert_lines(r.json()["data"]["items"], "sales order")

        # Lots carry the style's code.
        lot = (await c.get(f"{API}/production/lots/{w.lot}", headers=w.B)).json()["data"]
        assert lot["style_code"]

        # PDFs print the SKU, even on a quotation line with its own description.
        printed = {}

        def capture(company, doc, *a, **k):
            printed["lines"] = doc["lines"]
            from fastapi import Response
            return Response(b"%PDF", media_type="application/pdf")
        documents._pdf, original = capture, documents._pdf
        try:
            assert (await c.get(f"{API}/documents/quotations/{q['id']}/pdf", headers=w.B)).status_code == 200
        finally:
            documents._pdf = original
        assert printed["lines"][0]["description"] == "Own wording"
        assert printed["lines"][0]["sub"] == f"SKU {code}"
    _run(check, http=True)


def test_renaming_a_size_or_colour_rebuilds_its_skus():
    async def check(c, conn, w):
        b = w.b
        size, colour = uuid4(), uuid4()
        await conn.execute(text("INSERT INTO sizes (id, company_id, name) VALUES (:i, :c, :n)"),
                           {"i": size, "c": b.company, "n": f"X{size.hex[:5]}"})
        await conn.execute(text("INSERT INTO colours (id, company_id, name) VALUES (:i, :c, :n)"),
                           {"i": colour, "c": b.company, "n": f"C{colour.hex[:5]}"})
        from sqlalchemy.ext.asyncio import AsyncSession
        db = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
        product = (await db.execute(select(Product).where(Product.id == b.fabric))).scalar_one()
        variant = await ensure_variant(db, product, size_id=size, colour_id=colour)
        await db.commit()

        new_size, new_colour = f"Y{size.hex[:5]}", f"D{colour.hex[:5]}"
        r = await c.patch(f"{API}/master/sizes/{size}", headers=w.B, json={"name": new_size})
        assert r.status_code == 200, r.text
        r = await c.patch(f"{API}/master/colours/{colour}", headers=w.B, json={"name": new_colour})
        assert r.status_code == 200, r.text
        sku = (await conn.execute(select(ProductVariant.sku).where(ProductVariant.id == variant.id))).scalar_one()
        assert sku.endswith(f"-{new_size}-{new_colour}"), sku
    _run(check, http=True)


def test_a_style_can_only_be_linked_to_a_finished_good():
    async def check(conn, w):
        from sqlalchemy.ext.asyncio import AsyncSession
        db = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
        svc = ProductionService(db)
        with pytest.raises(BusinessRulesError, match="not a finished good"):
            await svc._resolve_style_product(SimpleNamespace(product_id=w.b.fabric, code=None, name="x"),
                                             w.b.company, w.b.user)
        # A finished good is fine.
        fg = Product(company_id=w.b.company, code=f"FG{uuid4().hex[:6]}", name="Finished", product_type="finished_good")
        db.add(fg)
        await db.flush()
        assert await svc._resolve_style_product(SimpleNamespace(product_id=fg.id, code=None, name="x"),
                                                w.b.company, w.b.user) == fg.id
        await db.close()
    _run(check)


def test_a_colour_sku_can_be_ordered_and_received():
    """A PO line can be one colour SKU of a product; goods received against it
    land under that SKU, and a SKU of another product is refused."""
    async def check(c, conn, w):
        b = w.b
        from sqlalchemy.ext.asyncio import AsyncSession
        db = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
        colour = uuid4()
        await conn.execute(text("INSERT INTO colours (id, company_id, name) VALUES (:i, :c, :n)"),
                           {"i": colour, "c": b.company, "n": f"Navy {colour.hex[:4]}"})
        fabric = (await db.execute(select(Product).where(Product.id == b.fabric))).scalar_one()
        navy = await ensure_variant(db, fabric, colour_id=colour)
        await db.commit()

        line = {"product_id": str(b.fabric), "variant_id": str(navy.id), "unit_id": str(b.kg),
                "ordered_qty": 5, "unit_price": 200}
        r = await c.post(f"{API}/purchase/orders", headers=w.B, json={
            "vendor_id": str(b.vendor), "warehouse_id": str(b.wh), "order_date": str(date.today()), "items": [line]})
        assert r.status_code == 201, r.text
        po = r.json()["data"]
        assert po["items"][0]["variant_id"] == str(navy.id)
        assert po["items"][0]["sku"] == navy.sku
        assert (await c.post(f"{API}/purchase/orders/{po['id']}/approve", headers=w.B)).status_code == 200

        # The GRN form only sends the PO line and product: the SKU comes from the line.
        r = await c.post(f"{API}/purchase/entries", headers=w.B, json={
            "purchase_order_id": po["id"], "vendor_id": str(b.vendor), "warehouse_id": str(b.wh),
            "entry_date": str(date.today()), "items": [{
                "po_item_id": po["items"][0]["id"], "product_id": str(b.fabric), "unit_id": str(b.kg),
                "received_qty": 5, "accepted_qty": 5, "unit_price": 200}]})
        assert r.status_code == 201, r.text
        assert r.json()["data"]["items"][0]["sku"] == navy.sku
        stock = (await conn.execute(text(
            "SELECT variant_id FROM inventory_transactions WHERE reference_id = :e"), {"e": r.json()["data"]["id"]})).scalars().all()
        assert stock == [navy.id]

        # A SKU of another product is refused.
        r = await c.post(f"{API}/purchase/orders", headers=w.B, json={
            "vendor_id": str(b.vendor), "warehouse_id": str(b.wh), "order_date": str(date.today()),
            "items": [{**line, "product_id": str(b.yarn)}]})
        assert r.status_code in (400, 409, 422), r.text
        assert "does not belong" in r.text
    _run(check, http=True)

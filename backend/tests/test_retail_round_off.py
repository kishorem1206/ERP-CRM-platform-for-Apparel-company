"""Retail bill round off: the bill rounds to the rupee, and the cashier may
change the round off by up to ₹5 either way (498.30 billed as 495). GST is
not touched. Rolled back.
Run from the backend container: python -m pytest tests/test_retail_round_off.py
"""
import asyncio
from datetime import date
from decimal import Decimal
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.domain.business_rules import BusinessRulesError
from app.models.master import Product, Unit
from app.models.user import User
from app.schemas.inventory import ReceiveParams
from app.schemas.retail import RetailInvoiceCreate, RetailLineIn, RetailSettingsUpdate
from app.services.inventory import InventoryService
from app.services.retail import RetailService


async def _scenario():
    async with AsyncSessionLocal() as db:
        try:
            user_id, company_id = (await db.execute(
                select(User.id, User.company_id).where(User.email == "admin@company.com")
            )).one()
            unit = (await db.execute(select(Unit.id).where(Unit.company_id == company_id).limit(1))).scalar_one()
            svc = RetailService(db)
            settings = await svc.get_settings(company_id)
            await svc.update_settings(RetailSettingsUpdate(
                min_discount_pct=Decimal("0"), max_discount_pct=Decimal("30"), default_discount_pct=Decimal("0"),
            ), company_id, user_id)
            product = Product(company_id=company_id, code=f"RO-{uuid4().hex[:6]}", name="Round Off Tee",
                              product_type="finished_good", unit_id=unit, mrp=Decimal("166.10"))
            db.add(product)
            await db.flush()
            await InventoryService(db).receive(ReceiveParams(
                company_id=company_id, product_id=product.id, warehouse_id=settings.warehouse_id, quantity=Decimal("20"),
                unit_id=unit, unit_cost=Decimal("80"), transaction_date=date.today(),
            ), user_id=user_id)
            items = [RetailLineIn(product_id=product.id, quantity=Decimal("3"), item_discount_pct=Decimal("0"))]
            r = {}

            async def code(coro):
                try:
                    await coro
                except BusinessRulesError as e:
                    return e.code

            auto = await svc.create_invoice(RetailInvoiceCreate(items=items), company_id, user_id, False)
            r["auto"] = (auto.round_off, auto.total_amount)
            edited = await svc.create_invoice(RetailInvoiceCreate(items=items, round_off=Decimal("-3.30")), company_id, user_id, False)
            r["edited"] = (edited.round_off, edited.total_amount, edited.amount_paid, edited.payment_status)
            r["gst_same"] = (edited.taxable_amount, edited.cgst_amount, edited.sgst_amount) == (
                auto.taxable_amount, auto.cgst_amount, auto.sgst_amount)
            up = await svc.create_invoice(RetailInvoiceCreate(items=items, round_off=Decimal("5")), company_id, user_id, False)
            r["up"] = up.total_amount
            zero = await svc.create_invoice(RetailInvoiceCreate(items=items, round_off=Decimal("0")), company_id, user_id, False)
            r["zero"] = zero.total_amount
            # The service holds the limit even if the request check is bypassed.
            body = RetailInvoiceCreate(items=items)
            body.round_off = Decimal("-5.01")
            r["too_big"] = await code(svc.create_invoice(body, company_id, user_id, False))
            try:
                RetailInvoiceCreate(items=items, round_off=Decimal("6"))
                r["schema"] = "accepted"
            except ValidationError:
                r["schema"] = "refused"
            return r
        finally:
            await db.rollback()


def test_retail_round_off():
    r = asyncio.run(_scenario())
    assert r["auto"] == (Decimal("-0.30"), Decimal("498.00"))
    assert r["edited"] == (Decimal("-3.30"), Decimal("495.00"), Decimal("495.00"), "paid")
    assert r["gst_same"]
    assert r["up"] == Decimal("503.30")
    assert r["zero"] == Decimal("498.30")
    assert r["too_big"] == "ROUND_OFF_TOO_BIG"
    assert r["schema"] == "refused"

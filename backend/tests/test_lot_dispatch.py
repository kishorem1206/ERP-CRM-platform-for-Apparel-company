"""Send early: some SKUs of a lot go to a customer before the lot is finished.

A send receives the pieces as lot output and issues them straight out of the
same batch (stock unchanged), keeps the price per piece for ROI, follows the
lot's cost per piece as it settles, and keeps the lot open until every
planned SKU is in (Close early still overrides).

Builds its scenario in one transaction and rolls it back. Run from the backend
container: python -m pytest tests/test_lot_dispatch.py -q
"""
import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.db.session import AsyncSessionLocal
from app.domain.business_rules import BusinessRulesError
from app.models.inventory import InventoryTransaction
from app.models.master import Colour, Product, ProductVariant, Size, Unit, Warehouse
from app.models.production import LotDispatchLine, ProductionOutput
from app.models.sales import Customer
from app.models.user import User
from app.schemas.production import (
    LotAdditionalCostCreate, LotDispatchCreate, LotDispatchLineCreate, LotSizeCreate, ProductionLotCreate,
    ProductionLotUpdate, ProductionOutputBatchCreate, ProductionOutputLine, StyleCreate,
)
from app.services.production import ProductionService, compute_lot_cost_summary

TODAY = date.today()


async def _scenario():
    async with AsyncSessionLocal() as db:
        try:
            user_id, company_id = (await db.execute(select(User.id, User.company_id).order_by(User.created_at).limit(1))).one()
            wh = (await db.execute(select(Warehouse.id).where(Warehouse.company_id == company_id).limit(1))).scalar_one()
            pcs = (await db.execute(select(Unit.id).where(Unit.company_id == company_id).limit(1))).scalar_one()
            black = (await db.execute(select(Colour.id).where(Colour.company_id == company_id).limit(1))).scalar_one()
            s_size, m_size = (await db.execute(select(Size.id).where(Size.company_id == company_id).limit(2))).scalars().all()
            tag = uuid4().hex[:6]
            product = Product(company_id=company_id, code=f"T-LDS-{tag}", name=f"Send Test {tag}",
                              product_type="finished_good", unit_id=pcs)
            other = Product(company_id=company_id, code=f"T-LDO-{tag}", name=f"Other {tag}", product_type="finished_good")
            db.add_all([product, other])
            await db.flush()
            v_s = ProductVariant(product_id=product.id, sku=f"Send Test {tag}-S-Black", size_id=s_size, colour_id=black)
            v_m = ProductVariant(product_id=product.id, sku=f"Send Test {tag}-M-Black", size_id=m_size, colour_id=black)
            stray = ProductVariant(product_id=other.id, sku=f"Other {tag}-S", size_id=s_size)
            db.add_all([v_s, v_m, stray])
            now = datetime.now(timezone.utc)
            customer = Customer(company_id=company_id, code=f"LDS{tag}", legal_name=f"QA Send Customer {tag}",
                                created_at=now, updated_at=now)
            db.add(customer)
            await db.flush()

            P, VS, VM, CUST = product.id, v_s.id, v_m.id, customer.id
            skus = (v_s.sku, v_m.sku)
            svc = ProductionService(db)
            style = await svc.create_style(StyleCreate(name=f"Send Style {tag}", final_output_unit="Pieces"), company_id, user_id)

            async def new_lot(sizes):
                lot = await svc.create_lot(ProductionLotCreate(
                    style_id=style.id, planned_qty=sum(q for _, q in sizes), colour_id=black,
                    sizes=[LotSizeCreate(size_id=z, planned_qty=q) for z, q in sizes]), company_id, user_id)
                return lot.id

            lot_id = await new_lot([(s_size, 30), (m_size, 50)])
            await svc.add_lot_additional_cost(lot_id, LotAdditionalCostCreate(
                description="Making", planned_amount=Decimal("10000"), actual_amount=Decimal("10000")), company_id)

            def send(lines, lot=None, customer_id=None):
                return svc.create_lot_dispatch(lot or lot_id, LotDispatchCreate(
                    customer_id=customer_id or CUST, warehouse_id=wh, dispatch_date=TODAY,
                    product_id=P, unit_id=pcs,
                    lines=[LotDispatchLineCreate(variant_id=v, quantity=Decimal(q), selling_price=Decimal(p))
                           for v, q, p in lines]), company_id, user_id)

            async def refused(coro):
                try:
                    await coro
                except BusinessRulesError as e:
                    return e.code
                except LookupError as e:
                    return f"404 {e}"
                return None

            errors = {
                "foreign_sku": await refused(send([(stray.id, 5, 100)])),
                "twice": await refused(send([(v_s.id, 5, 100), (v_s.id, 5, 100)])),
                "no_customer": await refused(send([(v_s.id, 5, 100)], customer_id=uuid4())),
                "no_lot": await refused(send([(v_s.id, 5, 100)], lot=uuid4())),
            }
            sent_before = (await db.execute(select(func.count()).select_from(LotDispatchLine)
                                             .where(LotDispatchLine.company_id == company_id, LotDispatchLine.product_id == product.id))).scalar()

            # Send all 30 Small pieces early at ₹250 each.
            d = await send([(v_s.id, 30, 250)])
            line = d.lines[0]
            out_id, issue_id = line.production_output_id, line.inv_transaction_id
            line_vals = (line.quantity, line.selling_price)
            out = await db.get(ProductionOutput, out_id)
            issue = await db.get(InventoryTransaction, line.inv_transaction_id)
            stock_s = await svc.inv.get_balance(company_id, product.id, wh, v_s.id)
            first_cost = out.unit_cost

            full = await svc.get_lot(lot_id, company_id)
            progress = {r.sku: (r.planned_qty, r.received_qty, r.sent_qty, r.short_qty) for r in await svc.sku_progress(full)}
            blocked = await refused(svc.advance_lot_status(lot_id, company_id, "completed", user_id))

            # The rest arrives: lot cost per piece settles at ₹10,000 / 80 = ₹125,
            # and the sent pieces (and their stock-out) follow it.
            await svc.create_outputs(ProductionOutputBatchCreate(
                production_lot_id=lot_id, warehouse_id=wh, output_date=TODAY, product_id=product.id, unit_id=pcs,
                lines=[ProductionOutputLine(variant_id=v_m.id, quantity=Decimal("50"))]), company_id, user_id)
            db.expire_all()
            out_after = await db.get(ProductionOutput, out_id)
            issue_after = await db.get(InventoryTransaction, issue_id)

            # ROI: 30 sent at ₹250 + 50 at the lot price of ₹300.
            await svc.update_lot(lot_id, ProductionLotUpdate(actual_selling_price=Decimal("300")), company_id)
            full = await svc.get_lot(lot_id, company_id)
            summary = compute_lot_cost_summary(full, await svc.resolve_selling_prices(full))
            done = await svc.advance_lot_status(lot_id, company_id, "completed", user_id)
            closed_send = await refused(send([(VM, 1, 300)]))
            try:
                await svc.delete_lot(lot_id, company_id)
                delete_refused = False
            except ValueError:
                delete_refused = True

            # Close early still overrides the SKU check.
            lot2 = await new_lot([(s_size, 10), (m_size, 10)])
            await send([(VS, 5, 200)], lot=lot2)
            blocked2 = await refused(svc.advance_lot_status(lot2, company_id, "completed", user_id))
            early = await svc.close_lot_early(lot2, "Client took only part of the order", company_id, user_id)

            return {
                "errors": errors, "sent_before": sent_before, "number": d.dispatch_number,
                "line": line_vals, "out_qty": out.quantity,
                "issue": (issue.reference_type, issue.quantity, issue.direction, issue.lot_id is not None),
                "stock_s": stock_s, "first_cost": first_cost,
                "progress": progress, "skus": skus, "blocked": blocked,
                "after": (out_after.unit_cost, issue_after.unit_cost),
                "summary": (summary.dispatched_qty, summary.dispatched_revenue, summary.actual_revenue,
                            summary.actual_selling_price_per_piece, summary.selling_price_source, summary.first_quality_qty),
                "done": done.status, "closed_send": closed_send, "delete_refused": delete_refused,
                "blocked2": blocked2, "early": early.status,
            }
        finally:
            await db.rollback()


def test_send_early_keeps_stock_price_and_lot_open():
    r = asyncio.run(_scenario())
    s_sku, m_sku = r["skus"]
    # Refusals save nothing.
    assert r["errors"]["foreign_sku"] == "variant_mismatch"
    assert r["errors"]["twice"] == "duplicate_sku"
    assert r["errors"]["no_customer"].startswith("404") and r["errors"]["no_lot"].startswith("404")
    assert r["sent_before"] == 0
    # Received as output and issued straight out of the same batch: stock unchanged.
    assert r["number"].startswith("LDS")
    assert r["line"] == (Decimal("30"), Decimal("250.00")) and r["out_qty"] == Decimal("30")
    assert r["issue"] == ("lot_dispatch", Decimal("30"), -1, True)
    assert r["stock_s"] == 0
    # Only S is in so far: ₹10,000 / 30.
    assert r["first_cost"] == Decimal("333.33")
    assert r["progress"][s_sku] == (30, Decimal("30"), Decimal("30"), Decimal("0"))
    assert r["progress"][m_sku] == (50, Decimal("0"), Decimal("0"), Decimal("50"))
    # Can't complete while M is short.
    assert r["blocked"] == "SKUS_SHORT"
    # Sent pieces follow the settled cost per piece, stock-out included.
    assert r["after"] == (Decimal("125.00"), Decimal("125.00"))
    # ROI: 30 × 250 + 50 × 300 = 22,500 over 80 pieces = 281.25.
    qty, sent_rev, revenue, price, source, pieces = r["summary"]
    assert (qty, sent_rev, pieces) == (Decimal("30"), Decimal("7500.00"), Decimal("80"))
    assert revenue == Decimal("22500.00") and price == Decimal("281.25")
    assert source == "Early sends + set on lot"
    # Once every SKU is in, the lot completes; a closed lot can't send; it can't be deleted.
    assert r["done"] == "completed"
    assert r["closed_send"] == "LOT_CLOSED"
    assert r["delete_refused"] is True
    # Close early overrides the SKU check.
    assert r["blocked2"] == "SKUS_SHORT" and r["early"] == "completed"


def test_send_early_line_rules():
    for bad in ({"quantity": 0, "selling_price": 10}, {"quantity": -1, "selling_price": 10},
                {"quantity": 1, "selling_price": -5}, {"quantity": 1}):
        with pytest.raises(ValidationError):
            LotDispatchLineCreate(**bad)
    with pytest.raises(ValidationError):
        LotDispatchCreate(customer_id=uuid4(), warehouse_id=uuid4(), dispatch_date=TODAY, lines=[])

"""The four rules the user decided after the ERP dependency audit (2026-12-22):

- H9 / D-339: the production dashboard's rejected and pending follow the stage
  entries and FG receipts, as the lot's cost summary does;
- H10: completing a lot before packing with pieces still short needs a reason,
  and is then closed early;
- H7: FG receipts past the last stage's good pieces are allowed, with a warning;
- H8: the order form context carries the customer's credit limit (the form
  warns; nothing blocks).

Builds its scenario in one transaction and rolls it back. Run from the backend
container: python -m pytest tests/test_audit_decisions.py -q
"""
import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.domain.business_rules import BusinessRulesError
from app.models.master import Colour, Product, ProductVariant, Size, Unit, Warehouse
from app.models.production import ProductionStage
from app.models.sales import Customer
from app.models.user import User
from app.schemas.sales import OrderFormContextOut
from app.schemas.production import (
    LotSizeCreate, ProductionLotCreate, ProductionOutputBatchCreate, ProductionOutputLine, StyleCreate,
)
from app.services.production import ProductionService
from app.services.sales import SalesService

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
            svc = ProductionService(db)
            style = await svc.create_style(StyleCreate(name=f"Decide Style {tag}", final_output_unit="Pieces"), company_id, user_id)
            product = Product(company_id=company_id, code=f"T-DEC-{tag}", name=f"Decide Test {tag}",
                              product_type="finished_good", unit_id=pcs)
            db.add(product)
            await db.flush()
            style.product_id = product.id
            v_s = ProductVariant(product_id=product.id, sku=f"Decide {tag}-S-Black", size_id=s_size, colour_id=black)
            v_m = ProductVariant(product_id=product.id, sku=f"Decide {tag}-M-Black", size_id=m_size, colour_id=black)
            db.add_all([v_s, v_m])
            await db.flush()

            lot = await svc.create_lot(ProductionLotCreate(
                style_id=style.id, planned_qty=40,
                sizes=[LotSizeCreate(size_id=s_size, planned_qty=20), LotSizeCreate(size_id=m_size, planned_qty=20)]),
                company_id, user_id)
            now = datetime.now(timezone.utc)
            # Cutting recorded 10 good and 2 rejected, by stage entry (no size grid).
            db.add(ProductionStage(production_lot_id=lot.id, stage_type="cutting", stage_name="Cutting",
                                   input_qty=12, output_qty=10, rejected_qty=2, status="in_progress",
                                   created_at=now, updated_at=now))
            await db.flush()

            async def receive(variant, good, rejected=None):
                await svc.create_outputs(ProductionOutputBatchCreate(
                    production_lot_id=lot.id, warehouse_id=wh, output_date=TODAY, product_id=product.id, unit_id=pcs,
                    lines=[ProductionOutputLine(variant_id=variant, quantity=Decimal(good),
                                                rejected_qty=None if rejected is None else Decimal(rejected))]),
                    company_id, user_id)
                return await svc.fg_over_receipt_warning(lot.id, company_id)

            within = await receive(v_s.id, "8", "1")      # 9 of the 10 cut
            over = await receive(v_m.id, "5")              # 14 of the 10 cut

            dash = await svc.build_production_dashboard(company_id)
            row = next(r for r in dash["rows"] if r["lot_id"] == lot.id)

            try:
                await svc.advance_lot_status(lot.id, company_id, "completed", user_id)
                no_reason = "accepted"
            except BusinessRulesError as e:
                no_reason = e.code
            still = (await svc.get_lot(lot.id, company_id)).status
            closed = await svc.advance_lot_status(lot.id, company_id, "completed", user_id, reason="Buyer cut the order")
            closed_vals = (closed.status, closed.closed_early_reason)

            cust = (await db.execute(select(Customer).where(Customer.company_id == company_id).limit(1))).scalar_one()
            cust.credit_limit = Decimal("5000")
            await db.flush()
            ctx = await SalesService(db).order_form_context(cust.id, company_id)
            return {"within": within, "over": over, "row": (row["rejected_qty"], row["pending_qty"]),
                    "no_reason": no_reason, "still": still, "closed": closed_vals, "credit_limit": OrderFormContextOut(**ctx).credit_limit}
        finally:
            await db.rollback()


def test_audit_decisions():
    r = asyncio.run(_scenario())
    # H7: allowed both times; a warning only once past the 10 cut.
    assert r["within"] is None
    assert r["over"] and "14" in r["over"] and "Cutting" in r["over"]
    # H9: 2 rejected at cutting + 1 at FG; pending 40 - 13 good - 3 rejected.
    assert r["row"] == (3, 24)
    # H10: refused without a reason, nothing changed; with one, closed early.
    assert r["no_reason"] == "REASON_REQUIRED" and r["still"] == "cutting"
    assert r["closed"] == ("completed", "Buyer cut the order")
    # H8: the form gets the limit to warn against (through the response model).
    assert r["credit_limit"] == Decimal("5000")

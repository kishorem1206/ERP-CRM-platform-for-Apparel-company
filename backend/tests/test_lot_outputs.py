"""Recording a lot's finished pieces for many SKUs at once, and costing them.

Every output of a lot is costed at the lot's actual cost / all first-quality
pieces recorded so far. Earlier outputs whose stock hasn't moved follow the
new cost; stock that has already gone out keeps its cost; a typed-in cost is
kept.

Builds its scenario in one transaction and rolls it back. Run one test at a
time from the backend container: python -m pytest tests/test_lot_outputs.py::<test> -q
"""
import asyncio
from datetime import date
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.domain.business_rules import BusinessRulesError
from app.models.inventory import InventoryLot, InventoryTransaction
from app.models.master import Colour, Product, ProductVariant, Size, Unit, Warehouse
from app.models.production import ProductionOutput
from app.models.user import User
from app.schemas.inventory import IssueParams
from app.schemas.production import (
    LotAdditionalCostCreate, LotAdditionalCostUpdate, ProductionLotCreate, ProductionOutputBatchCreate,
    ProductionOutputLine, StyleCreate,
)
from app.services.production import ProductionService

TODAY = date.today()


async def _scenario():
    async with AsyncSessionLocal() as db:
        try:
            user_id, company_id = (await db.execute(select(User.id, User.company_id).order_by(User.created_at).limit(1))).one()
            wh = (await db.execute(select(Warehouse.id).where(Warehouse.company_id == company_id).limit(1))).scalar_one()
            pcs = (await db.execute(select(Unit.id).where(Unit.company_id == company_id).limit(1))).scalar_one()
            c1, c2 = (await db.execute(select(Colour.id).where(Colour.company_id == company_id).limit(2))).scalars().all()
            size = (await db.execute(select(Size.id).where(Size.company_id == company_id).limit(1))).scalar_one()
            tag = uuid4().hex[:6]
            product = Product(company_id=company_id, code=f"T-OUT-{tag}", name=f"Out Test {tag}", product_type="finished_good")
            other = Product(company_id=company_id, code=f"T-OTH-{tag}", name=f"Other {tag}", product_type="finished_good")
            db.add_all([product, other])
            await db.flush()
            black = ProductVariant(product_id=product.id, sku=f"Out Test {tag}-M-Black", size_id=size, colour_id=c1)
            red = ProductVariant(product_id=product.id, sku=f"Out Test {tag}-M-Red", size_id=size, colour_id=c2)
            stray = ProductVariant(product_id=other.id, sku=f"Other {tag}-M", size_id=size)
            db.add_all([black, red, stray])
            await db.flush()

            svc = ProductionService(db)
            style = await svc.create_style(StyleCreate(name=f"Test Style {tag}", final_output_unit="Pieces"), company_id, user_id)
            lot = await svc.create_lot(ProductionLotCreate(style_id=style.id, planned_qty=200), company_id, user_id)
            lot_id = lot.id
            cost = await svc.add_lot_additional_cost(lot_id, LotAdditionalCostCreate(
                description="Making", planned_amount=Decimal("10000"), actual_amount=Decimal("10000")), company_id)

            def batch(lines, unit_cost=None, product_id=product.id):
                return ProductionOutputBatchCreate(
                    production_lot_id=lot_id, warehouse_id=wh, output_date=TODAY, product_id=product_id,
                    unit_id=pcs, unit_cost=unit_cost, lines=lines)

            async def refused(body):
                try:
                    await svc.create_outputs(body, company_id, user_id)
                except BusinessRulesError as e:
                    return e.code
                return None

            errors = {
                "empty": await refused(batch([ProductionOutputLine(variant_id=black.id, quantity=0)])),
                "foreign": await refused(batch([ProductionOutputLine(variant_id=stray.id, quantity=5)])),
                "twice": await refused(batch([ProductionOutputLine(variant_id=black.id, quantity=5),
                                              ProductionOutputLine(variant_id=black.id, quantity=5)])),
                "no_sku": await refused(batch([ProductionOutputLine(quantity=5)])),
            }

            # Two SKUs in one go: ₹10,000 / 100 pieces = ₹100 each.
            first = await svc.create_outputs(batch([
                ProductionOutputLine(variant_id=black.id, quantity=Decimal("60"), rejected_qty=Decimal("2")),
                ProductionOutputLine(variant_id=red.id, quantity=Decimal("40")),
                ProductionOutputLine(variant_id=None, quantity=Decimal("0")),   # blank row: skipped
            ]), company_id, user_id)
            first_costs = [(o.variant_id, o.quantity, o.unit_cost, o.rejected_qty) for o in first]
            black_out, red_out = first

            # 10 Black pieces leave stock: that batch keeps ₹100.
            black_txn = await db.get(InventoryTransaction, black_out.inv_transaction_id)
            await svc.inv.issue_fifo(IssueParams(
                company_id=company_id, product_id=product.id, variant_id=black.id, warehouse_id=wh,
                quantity=Decimal("10"), unit_id=pcs, unit_cost=Decimal("0"), transaction_date=TODAY,
                reference_type="manual"), user_id, from_lot_id=black_txn.lot_id)

            # 100 more Red: ₹10,000 / 200 = ₹50. The untouched Red batch follows.
            second = await svc.create_outputs(batch([ProductionOutputLine(variant_id=red.id, quantity=Decimal("100"))]),
                                              company_id, user_id)
            # A typed-in cost is kept, and is never re-valued later.
            typed = await svc.create_outputs(batch([ProductionOutputLine(variant_id=black.id, quantity=Decimal("50"))],
                                                   unit_cost=Decimal("80")), company_id, user_id)
            typed_id = typed[0].id
            # The single-output endpoint still works (one SKU).
            single = await svc.create_output(
                __import__("app.schemas.production", fromlist=["ProductionOutputCreate"]).ProductionOutputCreate(
                    production_lot_id=lot_id, warehouse_id=wh, output_date=TODAY, product_id=product.id,
                    variant_id=red.id, quantity=Decimal("50"), unit_id=pcs),
                company_id, user_id)

            ids = {"product": product.id, "black": black_out.id, "red": red_out.id, "second": second[0].id,
                   "single": single.id, "black_rejected": black_out.rejected_qty}
            db.expire_all()

            async def state(output_id):
                o = await db.get(ProductionOutput, output_id)
                t = await db.get(InventoryTransaction, o.inv_transaction_id)
                b = await db.get(InventoryLot, t.lot_id)
                return o.unit_cost, o.total_cost, t.unit_cost, b.unit_cost, o.cost_is_manual

            product_cost = (await db.execute(select(Product.cost_price).where(Product.id == ids["product"]))).scalar_one()
            full = await svc.get_lot(lot_id, company_id)
            return {
                "errors": errors, "first": first_costs, "count_first": len(first),
                "black": await state(ids["black"]), "red": await state(ids["red"]),
                "second": await state(ids["second"]), "typed": await state(typed_id),
                "single": await state(ids["single"]), "product_cost": product_cost,
                "actual_qty": full.actual_qty, "black_rejected": ids["black_rejected"],
            }
        finally:
            await db.rollback()


def test_many_skus_in_one_output_share_the_lot_cost():
    r = asyncio.run(_scenario())
    assert r["errors"] == {"empty": "no_output", "foreign": "variant_mismatch", "twice": "duplicate_sku", "no_sku": "variant_required"}
    # One output per SKU with pieces; both at ₹10,000 / 100.
    assert r["count_first"] == 2
    assert [(q, c) for _, q, c, _ in r["first"]] == [(Decimal("60"), Decimal("100.00")), (Decimal("40"), Decimal("100.00"))]
    # Lot is now 60 + 40 + 100 + 50 (typed) + 50 = 300 pieces: ₹10,000 / 300 = ₹33.33.
    per_piece = Decimal("33.33")
    assert r["actual_qty"] == 300
    # Black stock partly went out at ₹100: it stays at ₹100.
    assert r["black"][0] == Decimal("100.00") and r["black"][3] == Decimal("100.0000")
    # Untouched outputs follow the lot's cost per piece, output, stock row and batch alike.
    for key in ("red", "second", "single"):
        unit, total, txn_cost, batch_cost, manual = r[key]
        assert (unit, txn_cost, batch_cost, manual) == (per_piece, per_piece, per_piece, False), key
    assert r["red"][1] == Decimal("1333.20")
    # Typed-in ₹80 is kept.
    assert r["typed"][0] == Decimal("80.00") and r["typed"][4] is True
    assert r["product_cost"] == per_piece
    assert r["black_rejected"] == Decimal("2")

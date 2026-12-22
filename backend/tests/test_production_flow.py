"""ERP dependency audit, Phases 4 and 7: a lot planned by size only (no lot
colour) still reports each SKU's colour on its SKU progress (D-336); material
returned against an issue line that named only the batch goes back to the
batch's SKU (D-338).

Builds its scenario in one transaction and rolls it back. Run from the backend
container: python -m pytest tests/test_production_flow.py -q
"""
import asyncio
from datetime import date
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.models.inventory import InventoryTransaction
from app.models.master import Colour, Product, ProductVariant, Size, Unit, Warehouse
from app.models.user import User
from app.schemas.inventory import ReceiveParams
from app.schemas.production import (
    LotSizeCreate, MaterialIssueCreate, MISItemCreate, MISItemReturnUpdate, ProductionLotCreate,
    ProductionOutputBatchCreate, ProductionOutputLine, StyleCreate,
)
from app.services.production import ProductionService

TODAY = date.today()


async def _scenario():
    async with AsyncSessionLocal() as db:
        try:
            user_id, company_id = (await db.execute(select(User.id, User.company_id).order_by(User.created_at).limit(1))).one()
            wh = (await db.execute(select(Warehouse.id).where(Warehouse.company_id == company_id).limit(1))).scalar_one()
            pcs = (await db.execute(select(Unit.id).where(Unit.company_id == company_id).limit(1))).scalar_one()
            black, black_name = (await db.execute(select(Colour.id, Colour.name).where(Colour.company_id == company_id).limit(1))).one()
            s_size, m_size = (await db.execute(select(Size.id).where(Size.company_id == company_id).limit(2))).scalars().all()
            tag = uuid4().hex[:6]
            svc = ProductionService(db)
            style = await svc.create_style(StyleCreate(name=f"Flow Style {tag}", final_output_unit="Pieces"), company_id, user_id)
            product = Product(company_id=company_id, code=f"T-FLW-{tag}", name=f"Flow Test {tag}",
                              product_type="finished_good", unit_id=pcs)
            db.add(product)
            await db.flush()
            style.product_id = product.id
            v_s = ProductVariant(product_id=product.id, sku=f"Flow {tag}-S-Black", size_id=s_size, colour_id=black)
            v_m = ProductVariant(product_id=product.id, sku=f"Flow {tag}-M-Black", size_id=m_size, colour_id=black)
            db.add_all([v_s, v_m])
            await db.flush()

            lot = await svc.create_lot(ProductionLotCreate(
                style_id=style.id, planned_qty=40,
                sizes=[LotSizeCreate(size_id=s_size, planned_qty=20), LotSizeCreate(size_id=m_size, planned_qty=20)]),
                company_id, user_id)
            await svc.create_outputs(ProductionOutputBatchCreate(
                production_lot_id=lot.id, warehouse_id=wh, output_date=TODAY, product_id=product.id, unit_id=pcs,
                lines=[ProductionOutputLine(variant_id=v_s.id, quantity=Decimal("18"), rejected_qty=Decimal("1"))]),
                company_id, user_id)
            full = await svc.get_lot(lot.id, company_id)
            rows = {r.sku: (r.colour_name, r.planned_qty, r.received_qty) for r in await svc.sku_progress(full)}
            return {"rows": rows, "skus": (v_s.sku, v_m.sku), "black": black_name}
        finally:
            await db.rollback()


def test_size_only_lot_shows_each_skus_colour():
    r = asyncio.run(_scenario())
    s_sku, m_sku = r["skus"]
    assert r["rows"][s_sku][0] == r["black"]
    assert r["rows"][m_sku][0] == r["black"]
    assert r["rows"][s_sku][1:] == (20, 19)
    assert r["rows"][m_sku][1:] == (20, 0)


async def _return_scenario():
    async with AsyncSessionLocal() as db:
        try:
            user_id, company_id = (await db.execute(select(User.id, User.company_id).order_by(User.created_at).limit(1))).one()
            wh = (await db.execute(select(Warehouse.id).where(Warehouse.company_id == company_id).limit(1))).scalar_one()
            kg = (await db.execute(select(Unit.id).where(Unit.company_id == company_id).limit(1))).scalar_one()
            black = (await db.execute(select(Colour.id).where(Colour.company_id == company_id).limit(1))).scalar_one()
            tag = uuid4().hex[:6]
            svc = ProductionService(db)
            fabric = Product(company_id=company_id, code=f"T-RFB-{tag}", name=f"Return Fabric {tag}", product_type="fabric", unit_id=kg)
            db.add(fabric)
            await db.flush()
            sku = ProductVariant(product_id=fabric.id, sku=f"Return Fabric {tag}-Black", colour_id=black)
            db.add(sku)
            await db.flush()
            stock_in = await svc.inv.receive(ReceiveParams(
                company_id=company_id, product_id=fabric.id, variant_id=sku.id, warehouse_id=wh, quantity=Decimal("3"),
                unit_id=kg, unit_cost=Decimal("100"), material_type="fabric", transaction_date=TODAY,
                reference_type="manual", notes="audit"), user_id=user_id)
            style = await svc.create_style(StyleCreate(name=f"Return Style {tag}", final_output_unit="Pieces"), company_id, user_id)
            lot = await svc.create_lot(ProductionLotCreate(style_id=style.id, planned_qty=10), company_id, user_id)
            # The issue line names the batch only, as the batch picker sends it.
            mis = await svc.create_mis(MaterialIssueCreate(
                production_lot_id=lot.id, warehouse_id=wh, issue_date=TODAY,
                items=[MISItemCreate(product_id=fabric.id, issued_qty=Decimal("3"), unit_id=kg, lot_id=stock_in.lot_id)]),
                company_id, user_id)
            item = mis.items[0]
            await svc.record_mis_item_return(item.id, MISItemReturnUpdate(returned_qty=Decimal("1")), company_id, user_id)
            ret = (await db.execute(select(InventoryTransaction).where(
                InventoryTransaction.reference_type == "mis_return", InventoryTransaction.reference_id == item.id))).scalar_one()
            after_return = await svc.inv.get_balance(company_id, fabric.id, wh, sku.id)
            # Lowering the return takes it back out of the same SKU.
            await svc.record_mis_item_return(item.id, MISItemReturnUpdate(returned_qty=Decimal("0")), company_id, user_id)
            after_lowering = await svc.inv.get_balance(company_id, fabric.id, wh, sku.id)
            no_sku = (await db.execute(select(InventoryTransaction).where(
                InventoryTransaction.product_id == fabric.id, InventoryTransaction.variant_id.is_(None)))).scalars().all()
            return {"variant": ret.variant_id, "sku": sku.id, "after_return": after_return,
                    "after_lowering": after_lowering, "no_sku": len(no_sku)}
        finally:
            await db.rollback()


def test_material_return_goes_back_to_the_batch_sku():
    r = asyncio.run(_return_scenario())
    assert r["variant"] == r["sku"]
    assert r["after_return"] == Decimal("1")
    assert r["after_lowering"] == Decimal("0")
    assert r["no_sku"] == 0

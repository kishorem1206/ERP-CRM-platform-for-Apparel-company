"""O-1 (decided 2026-12-22): when sizes are taken off a style, their SKUs are
switched off only when safe (no stock anywhere, not on an open order form with
pieces left to pack); the others stay on and the message says why. Putting a
size back on the style switches its SKUs back on.

Builds its scenario in one transaction and rolls it back. Run from the backend
container: python -m pytest tests/test_style_size_skus.py -q
"""
import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.models.master import Colour, Product, ProductVariant, Size, Unit, Warehouse
from app.models.sales import Customer, SalesOrder, SalesOrderItem
from app.models.user import User
from app.schemas.inventory import ReceiveParams
from app.schemas.production import StyleColourIn, StyleCreate, StyleSizeIn
from app.services.production import ProductionService

TODAY = date.today()


async def _scenario():
    async with AsyncSessionLocal() as db:
        try:
            user_id, company_id = (await db.execute(select(User.id, User.company_id).order_by(User.created_at).limit(1))).one()
            wh = (await db.execute(select(Warehouse.id).where(Warehouse.company_id == company_id).limit(1))).scalar_one()
            pcs = (await db.execute(select(Unit.id).where(Unit.company_id == company_id).limit(1))).scalar_one()
            black = (await db.execute(select(Colour.id).where(Colour.company_id == company_id).limit(1))).scalar_one()
            keep, stocked, ordered, clear = (await db.execute(
                select(Size.id).where(Size.company_id == company_id).order_by(Size.sort_order, Size.name).limit(4))).scalars().all()
            cust = (await db.execute(select(Customer.id).where(Customer.company_id == company_id).limit(1))).scalar_one()
            tag = uuid4().hex[:6]
            svc = ProductionService(db)

            def body(size_ids):
                return StyleCreate(name=f"Size Style {tag}", final_output_unit="Pieces",
                                   sizes=[StyleSizeIn(size_id=s, sort_order=i) for i, s in enumerate(size_ids)],
                                   colours=[StyleColourIn(colour_id=black)])

            style = await svc.create_style(body([keep, stocked, ordered, clear]), company_id, user_id)
            if not style.product_id:
                product = Product(company_id=company_id, code=f"T-SZ-{tag}", name=f"Size Style {tag}",
                                  product_type="finished_good", unit_id=pcs)
                db.add(product)
                await db.flush()
                style.product_id = product.id
                await svc._ensure_variants(style)
            sku = {v.size_id: v for v in (await db.execute(
                select(ProductVariant).where(ProductVariant.product_id == style.product_id))).scalars().all()}

            await svc.inv.receive(ReceiveParams(
                company_id=company_id, product_id=style.product_id, variant_id=sku[stocked].id, warehouse_id=wh,
                quantity=Decimal("4"), unit_id=pcs, unit_cost=Decimal("10"), material_type="finished_good",
                transaction_date=TODAY, reference_type="manual", notes="test"), user_id=user_id)
            so = SalesOrder(company_id=company_id, order_number=f"T-SZ-{tag}", customer_id=cust,
                            order_date=TODAY, status="confirmed",
                            created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc))
            db.add(so)
            await db.flush()
            db.add(SalesOrderItem(sales_order_id=so.id, product_id=style.product_id, variant_id=sku[ordered].id,
                                  quantity=Decimal("5"), delivered_qty=Decimal("0"), unit_id=pcs, unit_price=Decimal("1"),
                                  taxable_amount=Decimal("5"), total_amount=Decimal("5")))
            await db.flush()

            await svc.update_style(style.id, body([keep]), company_id, user_id)
            note = svc.size_sku_note
            active = lambda: {s: v.is_active for s, v in sku.items()}  # noqa: E731
            for v in sku.values():
                await db.refresh(v)
            after_remove = active()

            svc.size_sku_note = None
            await svc.update_style(style.id, body([keep, clear]), company_id, user_id)
            for v in sku.values():
                await db.refresh(v)
            after_readd = active()
            return {"note": note, "skus": {k: v.sku for k, v in sku.items()}, "after_remove": after_remove,
                    "after_readd": after_readd, "order": so.order_number,
                    "sizes": (keep, stocked, ordered, clear)}
        finally:
            await db.rollback()


def test_removed_sizes_switch_off_only_when_safe():
    r = asyncio.run(_scenario())
    keep, stocked, ordered, clear = r["sizes"]
    # The clear size goes off; stock and an open order keep theirs on.
    assert r["after_remove"] == {keep: True, stocked: True, ordered: True, clear: False}
    note = r["note"]
    assert f"Switched off 1 SKU" in note and r["skus"][clear] in note
    assert f"{r['skus'][stocked]} (4 in stock)" in note
    assert f"{r['skus'][ordered]} (on open order {r['order']})" in note
    # Putting the size back switches its SKU back on.
    assert r["after_readd"][clear] is True

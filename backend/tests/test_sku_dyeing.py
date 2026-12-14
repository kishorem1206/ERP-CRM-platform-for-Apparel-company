"""SKU naming and fabric dyeing.

- SKUs start from the product name: name-size-colour for separately packed
  garments, name-size for styles packed in boxes, name-dia(-colour) for fabric.
- A style rename carries through to its product's name and SKUs.
- Dyeing moves kg from the grey SKU into one SKU per colour, valued at the
  grey cost plus the dyeing charge spread over the kg received.

Each scenario runs inside one transaction and is rolled back.
Run from the backend container, one test at a time:
python -m pytest tests/test_sku_dyeing.py::<test> -q
"""
import asyncio
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.domain.business_rules import BusinessRulesError
from app.models.master import Colour, Product, ProductVariant, Size, Unit, Warehouse
from app.models.user import User
from app.schemas.materials import FabricCreate
from app.schemas.production import StyleColourIn, StyleCreate, StyleSizeIn
from app.services.dyeing import DyeingService
from app.services.materials import MaterialsService
from app.services.production import ProductionService
from app.services.sku import format_sku


def test_format_sku_shapes():
    assert format_sku("IC-298", size="XL", colour="White") == "IC-298-XL-White"
    assert format_sku("IC-332", size="45") == "IC-332-45"
    assert format_sku("30s-VL-S/J", dia=Decimal("34.00"), colour="Grey") == "30s-VL-S/J-34dia-Grey"
    assert format_sku("30s-VL-S/J", dia=Decimal("34.50")) == "30s-VL-S/J-34.5dia"
    assert format_sku("Polo Tee", part="collar", size="M", colour="Navy Blue") == "Polo-Tee-COLLAR-M-Navy-Blue"


async def _basics(db):
    user_id, company_id = (await db.execute(select(User.id, User.company_id).order_by(User.created_at).limit(1))).one()
    sizes = (await db.execute(select(Size.id, Size.name).where(Size.company_id == company_id).limit(2))).all()
    colours = (await db.execute(select(Colour.id, Colour.name).where(Colour.company_id == company_id).limit(2))).all()
    return user_id, company_id, sizes, colours


async def _skus(db, product_id):
    rows = (await db.execute(select(ProductVariant.sku).where(ProductVariant.product_id == product_id))).scalars().all()
    return sorted(rows)


async def _style_skus_scenario():
    async with AsyncSessionLocal() as db:
        try:
            user_id, company_id, sizes, colours = await _basics(db)
            svc = ProductionService(db)
            name = f"IC-{uuid4().hex[:5]}"
            body = dict(
                name=name, sizes=[StyleSizeIn(size_id=s.id, sort_order=i) for i, s in enumerate(sizes)],
                colours=[StyleColourIn(colour_id=c.id, sort_order=i) for i, c in enumerate(colours)],
            )
            loose = await svc.create_style(StyleCreate(final_output_unit="Pieces", **body), company_id, user_id)
            loose_product, loose_id = loose.product_id, loose.id
            expected = sorted(format_sku(name, size=s.name, colour=c.name) for s in sizes for c in colours)
            assert await _skus(db, loose_product) == expected

            boxed_name = f"IC-{uuid4().hex[:5]}"
            boxed = await svc.create_style(
                StyleCreate(final_output_unit="Boxes", **{**body, "name": boxed_name}), company_id, user_id)
            assert await _skus(db, boxed.product_id) == sorted(format_sku(boxed_name, size=s.name) for s in sizes)

            renamed = f"IC-{uuid4().hex[:5]}"
            await svc.update_style(loose_id, StyleCreate(final_output_unit="Pieces", **{**body, "name": renamed}), company_id, user_id)
            db.expire_all()
            product = (await db.execute(select(Product).where(Product.id == loose_product))).scalar_one()
            assert product.name == renamed
            assert await _skus(db, loose_product) == sorted(format_sku(renamed, size=s.name, colour=c.name) for s in sizes for c in colours)
        finally:
            await db.rollback()


def test_style_skus_follow_name_packing_and_rename():
    asyncio.run(_style_skus_scenario())


async def _dyeing_scenario():
    async with AsyncSessionLocal() as db:
        try:
            user_id, company_id, _, colours = await _basics(db)
            warehouse_id = (await db.execute(select(Warehouse.id).where(Warehouse.company_id == company_id).limit(1))).scalar_one()
            kg = (await db.execute(select(Unit.id).where(Unit.company_id == company_id).limit(1))).scalar_one()
            fabric = Product(company_id=company_id, code=f"FAB-{uuid4().hex[:6]}", name="30s-VL-S/J",
                             product_type="fabric", unit_id=kg)
            db.add(fabric)
            await db.flush()
            fabric_id = fabric.id

            lot = await MaterialsService(db).create_fabric(FabricCreate(
                product_id=fabric_id, diameter_inches=Decimal("34"), warehouse_id=warehouse_id, unit_id=kg,
                quantity=Decimal("100"), unit_cost=Decimal("200"),
            ), company_id, user_id)
            grey = (await db.execute(select(ProductVariant).where(ProductVariant.id == lot.variant_id))).scalar_one()
            assert grey.sku == "30s-VL-S/J-34dia"
            grey_id = grey.id

            svc = DyeingService(db)
            body = SimpleNamespace(
                product_id=fabric_id, from_variant_id=grey_id, warehouse_id=warehouse_id, vendor_id=None,
                dyeing_date=None, input_qty=Decimal("60"), rate_per_kg=Decimal("50"), dyeing_charge=None, notes=None,
                lines=[SimpleNamespace(colour_id=colours[0].id, quantity=Decimal("35")),
                       SimpleNamespace(colour_id=colours[1].id, quantity=Decimal("27"))],
            )
            dyeing = await svc.create(body, company_id, user_id)
            assert dyeing.grey_cost == Decimal("12000.00")          # 60 kg x 200
            assert dyeing.dyeing_charge == Decimal("3100.00")       # 62 kg received x 50
            unit_costs = {l.unit_cost for l in dyeing.lines}
            assert unit_costs == {Decimal("243.5484")}              # (12000 + 3100) / 62

            c0, c1 = (c.name.replace(" ", "-") for c in colours)
            assert await _skus(db, fabric_id) == sorted(
                ["30s-VL-S/J-34dia", f"30s-VL-S/J-34dia-{c0}", f"30s-VL-S/J-34dia-{c1}"])
            assert await svc._grey_balance(company_id, fabric_id, warehouse_id, grey_id) == Decimal("40")

            body.input_qty = Decimal("41")
            try:
                await svc.create(body, company_id, user_id)
                raise AssertionError("dyeing more grey than is in stock should fail")
            except BusinessRulesError as e:
                assert e.code == "INSUFFICIENT_STOCK"
        finally:
            await db.rollback()


def test_dyeing_moves_grey_stock_into_colour_skus():
    asyncio.run(_dyeing_scenario())

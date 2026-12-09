"""Yarn to Fabric by stages, Sizeable packing, vendor address.

Scenario (the client's flow): style ST with fabric F (100% one yarn).
  Yarn:      100 kg from our warehouse @ 100 = 10,000
             + 50 kg bought on a PO @ 120, delivered straight to the knitter = 6,000
             -> yarn pool 16,000
  Knitting:  done on two days: 80 + 65 = 145 kg greige, @ 10/kg = 1,450
  Dyeing:    Pink 30" 90 kg (out 85) @ 50 = 4,250
             White 16" 45 kg (out 42) @ 40 = 1,680
             Pink 32" 15 kg (out 14) @ 50 = 700           (same colour, other dia)
             + 10 kg extra rolls from stock for Pink 30" @ 150 = 1,500
  Compacting Pink 30": 85 sent, 81 back (4 kg wastage) @ 5 = 405; White pending.
  GRN Pink 30" 81 kg: yarn 16,000 x 90/150 = 9,600, knitting 1,450 x 0.6 = 870,
             dyeing 4,250, extra rolls 1,500, compacting 405 = 16,625
             -> 205.2469 / kg, into SKU <fabric>-30dia-Pink. White can't be
             received while it's at compacting; then the rest is received and
             all 16,000 of yarn has gone into the fabric.

Each scenario runs in one transaction and is rolled back. Run one at a time:
python -m pytest tests/test_fabric_stages.py::<test> -q
"""
import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.domain.business_rules import BusinessRulesError
from app.models.inventory import InventoryLot
from app.models.master import Colour, ProductVariant, Size
from app.models.production import LotMaterial, LotPackingMaterial
from app.models.purchase import PurchaseOrder, PurchaseOrderItem
from app.schemas.production import (
    LotSizeCreate, ProductionLotCreate, StyleCreate, StyleFabricIn, StylePackingMaterialIn,
    StylePackingMaterialSizeIn, StyleSizeIn, StyleYarnIn,
)
from app.services.fabric_production import FabricProductionService
from app.services.fabric_stages import FabricStageService, vendor_address
from app.services.production import ProductionService
from tests.test_fabric_lifecycle import _grn, _left, _setup

D = Decimal


def _body(**kw):
    """A pydantic-like body: only the given fields count as set."""
    ns = SimpleNamespace(**kw)
    ns.model_dump = lambda exclude_unset=True: dict(kw)
    ns.model_fields_set = set(kw)
    return ns


def _add(**kw):
    """A create body with every optional field defaulting to None."""
    base = dict(vendor_id=None, entry_date=None, texture=None, loop_length=None, gsm=None, dia=None, yarn_kg=None,
                rate=None, cost=None, notes=None, sent_date=None, received_date=None, output_kg=None, received_kg=None)
    base.update(kw)
    return SimpleNamespace(**base)


async def _style(db, s, tag):
    from app.models.master import Product
    fabric = (await db.execute(select(Product).where(Product.id == s.fabric))).scalar_one()
    yarn = (await db.execute(select(Product).where(Product.id == s.yarn))).scalar_one()
    return await ProductionService(db).create_style(StyleCreate(
        name=f"Style {tag}", code=f"ST-{tag}", final_output_unit="Pieces",
        fabrics=[StyleFabricIn(fabric_name=fabric.name, product_id=fabric.id, consumption="0.5", unit="kg", gsm=D("160"))],
        yarns=[StyleYarnIn(yarn_name=yarn.name, fabric_index=0, consumption_pct=100, unit="kg")],
    ), s.company, s.user)


async def _po(db, s, qty, rate):
    po = PurchaseOrder(company_id=s.company, po_number=f"PO-{uuid4().hex[:6]}", vendor_id=s.vendor,
                       order_date=date.today(), status="approved",
                       created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc))
    db.add(po)
    await db.flush()
    item = PurchaseOrderItem(purchase_order_id=po.id, product_id=s.yarn, unit_id=s.kg, ordered_qty=qty,
                             unit_price=rate, taxable_amount=qty * rate, total_amount=qty * rate)
    db.add(item)
    await db.flush()
    return po.id, item.id


async def _colour(db, s, name):
    c = Colour(company_id=s.company, name=f"{name} {uuid4().hex[:4]}")
    db.add(c)
    await db.flush()
    return c.id


async def _scenario_stages():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            tag = uuid4().hex[:6]
            style = await _style(db, s, tag)
            await _grn(db, s, s.yarn, D("100"), D("100"), date.today() - timedelta(days=10))
            stock_batch = await _grn(db, s, s.fabric, D("20"), D("150"), date.today() - timedelta(days=5))

            svc = FabricStageService(db)
            req = await svc.style_requirements(style.id, s.company)
            assert req["style_code"] == f"ST-{tag}" and len(req["fabrics"]) == 1
            f0 = req["fabrics"][0]
            assert f0["product_id"] == s.fabric and f0["yarns"][0]["consumption_pct"] == D("100")

            prod = await svc.create_from_style(SimpleNamespace(
                style_id=style.id, fabrics=[SimpleNamespace(style_fabric_id=f0["style_fabric_id"], product_id=None, planned_qty=D("150"))],
                output_warehouse_id=s.wh, notes=None), s.company, s.user)
            assert prod.workflow == "staged" and prod.style_id == style.id and not prod.processes
            assert [(p.planned_qty, p.product_id) for p in prod.yarn_plans] == [(D("150.000"), s.yarn)]
            fab = prod.fabrics[0].id
            pid = prod.id

            # Yarn: our warehouse (FIFO) + a PO delivered straight to the knitter.
            await svc.issue_yarn(pid, SimpleNamespace(warehouse_id=s.wh, issue_date=None, lines=[
                SimpleNamespace(product_id=s.yarn, variant_id=None, inventory_lot_id=None, quantity=D("100"))]), s.company, s.user)
            po_id, item_id = await _po(db, s, D("50"), D("120"))
            prod = await svc.add_po_yarn(pid, SimpleNamespace(purchase_order_id=po_id, po_item_id=item_id, quantity=D("50"),
                                                              delivered_to_vendor_id=s.vendor, delivery_date=None, notes=None), s.company)
            assert svc.yarn_pool(prod) == D("16000.00")

            # Knitting over two days, with texture / loop length / GSM.
            await svc.add_knitting(pid, _add(production_fabric_id=fab, texture="Single jersey", loop_length="2.8 mm",
                                             gsm=D("160"), yarn_kg=D("82"), greige_kg=D("80"), rate=D("10")), s.company)
            prod = await svc.add_knitting(pid, _add(production_fabric_id=fab, texture="Single jersey", loop_length="2.8 mm",
                                                    yarn_kg=D("68"), greige_kg=D("65"), rate=D("10")), s.company)
            assert svc.knitting_pool(prod) == D("1450.00")
            assert prod.knitting[0].texture == "Single jersey" and prod.knitting[1].gsm == D("160")   # GSM from the style

            # Dyeing: colour x dia lines; the same colour in two dias stays separate.
            pink, white = await _colour(db, s, "Pink"), await _colour(db, s, "White")
            await svc.add_dyeing_line(pid, _add(production_fabric_id=fab, colour_id=pink, dia=D("30"), input_kg=D("90"), output_kg=D("85"), rate=D("50")), s.company)
            await svc.add_dyeing_line(pid, _add(production_fabric_id=fab, colour_id=white, dia=D("16"), input_kg=D("45"), output_kg=D("42"), rate=D("40")), s.company)
            prod = await svc.add_dyeing_line(pid, _add(production_fabric_id=fab, colour_id=pink, dia=D("32"), input_kg=D("15"), output_kg=D("14"), rate=D("50")), s.company)
            lines = {(d.colour.split()[0], d.dia): d for d in prod.dyeing_lines}
            p30, w16, p32 = lines[("Pink", D("30"))], lines[("White", D("16"))], lines[("Pink", D("32"))]
            assert (p30.cost, w16.cost, p32.cost) == (D("4250.00"), D("1680.00"), D("700.00"))

            # Extra rolls from our stock for Pink 30", at their batch cost.
            prod = await svc.issue_extra_roll(p30.id, SimpleNamespace(warehouse_id=s.wh, product_id=s.fabric, variant_id=None,
                                                                      inventory_lot_id=stock_batch, quantity=D("10"), issue_date=None), s.company, s.user)
            assert await _left(db, stock_batch) == D("10")
            assert sum(x.total_cost for x in prod.extra_rolls) == D("1500.00")

            # Compacting colour by colour: Pink back, White still out.
            await svc.add_compacting(pid, _add(dyeing_line_id=p30.id, sent_kg=D("85"), received_kg=D("81"), rate=D("5")), s.company)
            prod = await svc.add_compacting(pid, _add(dyeing_line_id=w16.id, sent_kg=D("42"), rate=D("5")), s.company)
            cost = svc.line_cost(prod, p30)
            assert cost["compacting_wastage_kg"] == D("4") and cost["compacting_cost"] == D("405.00")
            assert cost["yarn_cost"] == D("9600.00") and cost["knitting_cost"] == D("870.00")
            assert cost["total_cost"] == D("16625.00")

            def grn(*items):
                return SimpleNamespace(warehouse_id=None, location_id=None, receipt_date=None, notes=None,
                                       lines=[SimpleNamespace(dyeing_line_id=i, received_kg=q) for i, q in items])

            with pytest.raises(BusinessRulesError) as e:
                await svc.receive(pid, grn((w16.id, D("40"))), s.company, s.user)
            assert e.value.code == "COMPACTING_OPEN"

            prod = await svc.receive(pid, grn((p30.id, D("81"))), s.company, s.user)
            line = prod.receipts[0].lines[0]
            assert prod.receipts[0].grn_number.startswith("FGRN")
            assert line.unit_cost == D("205.2469") and line.received_kg == D("81")
            batch = (await db.execute(select(InventoryLot).where(InventoryLot.id == line.inventory_lot_id))).scalar_one()
            sku = (await db.execute(select(ProductVariant.sku).where(ProductVariant.id == batch.variant_id))).scalar_one()
            assert "30" in sku and "Pink" in sku
            assert batch.quality_status == "passed" and batch.colour.startswith("Pink") and batch.diameter_inches == D("30")
            assert await _left(db, batch.id) == D("81")

            with pytest.raises(BusinessRulesError) as e:
                await svc.receive(pid, grn((p30.id, D("81"))), s.company, s.user)
            assert e.value.code == "RECEIVED"
            with pytest.raises(BusinessRulesError) as e:
                await svc.close(pid, s.company)
            assert e.value.code == "PENDING"

            comp = next(c for c in prod.compacting if c.dyeing_line_id == w16.id)
            await svc.update_compacting(comp.id, _body(received_kg=D("40")), s.company)
            prod = await svc.receive(pid, grn((w16.id, D("40")), (p32.id, D("14"))), s.company, s.user)
            received = [ln for r in prod.receipts for ln in r.lines]
            assert sum(ln.yarn_cost for ln in received) == D("16000.00")
            assert sum(ln.knitting_cost for ln in received) == D("1450.00")

            prod = await svc.close(pid, s.company)
            assert prod.status == "completed" and prod.output_qty == D("135")
            assert prod.total_cost == sum(ln.total_cost for ln in received)

            # What the detail screen gets back from the API.
            from app.api.v1.endpoints.fabric import _one
            out = await _one(db, svc, prod)
            assert out["workflow"] == "staged" and out["style_code"] and len(out["dyeing_lines"]) == 3
            assert all(ln["status"] == "received" and ln["grn_number"] for ln in out["dyeing_lines"])
            assert out["totals"]["yarn_knitting_not_received"] == D("0")
            assert out["stage_summary"]["received"] == 3

            # The old QC/complete path isn't used for these.
            with pytest.raises(BusinessRulesError):
                await FabricProductionService(db).complete(pid, SimpleNamespace(), s.company, s.user)
        finally:
            await db.rollback()


def test_staged_fabric_production_costs_each_colour_and_dia():
    asyncio.run(_scenario_stages())


async def _scenario_cancel_returns_rolls():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            style = await _style(db, s, uuid4().hex[:6])
            yarn_batch = await _grn(db, s, s.yarn, D("50"), D("100"), date.today())
            roll_batch = await _grn(db, s, s.fabric, D("20"), D("150"), date.today())
            svc = FabricStageService(db)
            prod = await svc.create_from_style(SimpleNamespace(style_id=style.id, output_warehouse_id=s.wh, notes=None,
                                                               fabrics=[SimpleNamespace(style_fabric_id=None, product_id=s.fabric, planned_qty=None)]),
                                               s.company, s.user)
            await svc.issue_yarn(prod.id, SimpleNamespace(warehouse_id=s.wh, issue_date=None, lines=[
                SimpleNamespace(product_id=s.yarn, variant_id=None, inventory_lot_id=None, quantity=D("30"))]), s.company, s.user)
            colour = await _colour(db, s, "Navy")
            prod = await svc.add_dyeing_line(prod.id, _add(production_fabric_id=prod.fabrics[0].id, colour_id=colour, input_kg=D("20")), s.company)
            await svc.issue_extra_roll(prod.dyeing_lines[0].id, SimpleNamespace(warehouse_id=s.wh, product_id=s.fabric, variant_id=None,
                                                                                inventory_lot_id=roll_batch, quantity=D("5"), issue_date=None), s.company, s.user)
            assert await _left(db, roll_batch) == D("15") and await _left(db, yarn_batch) == D("20")
            prod = await svc.cancel_staged(prod.id, s.company, s.user)
            assert prod.status == "cancelled"
            assert await _left(db, roll_batch) == D("20") and await _left(db, yarn_batch) == D("50")
        finally:
            await db.rollback()


def test_cancel_returns_yarn_and_extra_rolls():
    asyncio.run(_scenario_cancel_returns_rolls())


async def _scenario_lot_make_fabric_is_staged():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            style = await _style(db, s, uuid4().hex[:6])
            psvc = ProductionService(db)
            lot = await psvc.create_lot(ProductionLotCreate(style_id=style.id, planned_qty=100), s.company, s.user)
            lm = (await db.execute(select(LotMaterial).where(
                LotMaterial.production_lot_id == lot.id, LotMaterial.product_id == s.fabric))).scalar_one()
            prod = await FabricProductionService(db).create_for_lot(lot.id, lm.id, D("60"), s.company, s.user)
            assert prod.workflow == "staged" and prod.production_lot_id == lot.id and prod.style_id == style.id
            assert len(prod.fabrics) == 1 and prod.fabrics[0].style_fabric_id is not None
            assert [(p.planned_qty, p.product_id) for p in prod.yarn_plans] == [(D("60.000"), s.yarn)]
        finally:
            await db.rollback()


def test_lot_make_fabric_starts_a_staged_production():
    asyncio.run(_scenario_lot_make_fabric_is_staged())


async def _scenario_sizable_packing():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            size_s = (await db.execute(select(Size.id).where(Size.company_id == s.company, Size.name == "S").limit(1))).scalar_one()
            size_m = (await db.execute(select(Size.id).where(Size.company_id == s.company, Size.name == "M").limit(1))).scalar_one()
            psvc = ProductionService(db)
            style = await psvc.create_style(StyleCreate(
                name=f"Pack {uuid4().hex[:6]}", final_output_unit="Pieces",
                sizes=[StyleSizeIn(size_id=size_s, sort_order=1), StyleSizeIn(size_id=size_m, sort_order=2)],
                packing_materials=[
                    StylePackingMaterialIn(material_name="Cover", quantity=D("1"), unit="pcs", category="Sizable", size_materials=[
                        StylePackingMaterialSizeIn(size_id=size_s, material_name="Cover-S"),
                        StylePackingMaterialSizeIn(size_id=size_m, material_name="Cover-M")]),
                    StylePackingMaterialIn(material_name="Carton", quantity=D("0.1"), unit="pcs", category="Non-Sizable"),
                ],
            ), s.company, s.user)
            detail = await psvc.get_style(style.id, s.company)
            cover = next(p for p in detail.packing_materials if p.material_name == "Cover")
            assert cover.category == "Sizable" and sorted(m.material_name for m in cover.size_materials) == ["Cover-M", "Cover-S"]

            lot = await psvc.create_lot(ProductionLotCreate(style_id=style.id, planned_qty=30, sizes=[
                LotSizeCreate(size_id=size_s, planned_qty=10), LotSizeCreate(size_id=size_m, planned_qty=20)]), s.company, s.user)
            rows = (await db.execute(select(LotPackingMaterial).where(LotPackingMaterial.production_lot_id == lot.id))).scalars().all()
            got = sorted((r.material_name, r.size_id is not None, D(r.planned_qty).quantize(D("0.01"))) for r in rows)
            assert got == [("Carton", False, D("3.00")), ("Cover-M", True, D("20.00")), ("Cover-S", True, D("10.00"))]

            # Copying the style keeps the per-size materials.
            copy = await psvc.clone_style(style.id, s.company, s.user)
            copy = await psvc.get_style(copy.id, s.company)
            assert sorted(m.material_name for p in copy.packing_materials for m in p.size_materials) == ["Cover-M", "Cover-S"]
        finally:
            await db.rollback()


def test_sizable_packing_gives_each_size_its_own_material():
    asyncio.run(_scenario_sizable_packing())


def test_vendor_address_joins_the_filled_fields():
    v = SimpleNamespace(address_line1="12 Mill Road", address_line2=None, city="Tiruppur", state="Tamil Nadu", pincode="641604")
    assert vendor_address(v) == "12 Mill Road, Tiruppur, Tamil Nadu 641604"
    assert vendor_address(SimpleNamespace(address_line1=None, address_line2=None, city=None, state=None, pincode=None)) is None

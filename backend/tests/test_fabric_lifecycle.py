"""Fabric lifecycle and FIFO costing (the business scenarios we were given).

1. Fabric made in-house: yarn bought 100 kg @ 100 then 100 kg @ 110; a fabric
   production uses 150 kg -> FIFO takes 100 @ 100 + 50 @ 110 = 15,500; plus
   3,000 processing over 140 kg usable = 18,500 -> 132.14 / kg, and the yarn
   batches are left with 0 and 50 kg.
2. Fabric bought ready: a GRN of 200 kg @ 150 becomes its own batch that's
   issuable straight away (no yarn production).
3. Garment lot: a fabric batch is reserved for a lot (others can't take it),
   issued to the lot at that batch's own cost, and yarn can't be issued to
   a garment lot.
Also: cancelling a fabric production puts the yarn back into the batches it
came from at the original cost; a second session can't take the stock lock
while the first holds it.

Each scenario runs in one transaction and is rolled back. Run one at a time:
python -m pytest tests/test_fabric_lifecycle.py::<test> -q
"""
import asyncio
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select, text

from app.db.session import AsyncSessionLocal
from app.domain.business_rules import BusinessRulesError
from app.models.inventory import InventoryLot
from app.models.master import Product, Unit, Warehouse
from app.models.purchase import Vendor
from app.models.user import User
from app.schemas.purchase import GRNItemCreate, PurchaseEntryCreate
from app.services.fabric_production import FabricProductionService
from app.services.inventory import InventoryService
from app.services.purchase import PurchaseService

D = Decimal


async def _setup(db):
    user_id, company_id = (await db.execute(select(User.id, User.company_id).order_by(User.created_at).limit(1))).one()
    vendor = (await db.execute(select(Vendor.id).where(Vendor.company_id == company_id).limit(1))).scalar_one()
    warehouse = (await db.execute(select(Warehouse.id).where(Warehouse.company_id == company_id).limit(1))).scalar_one()
    kg = (await db.execute(select(Unit.id).where(Unit.company_id == company_id).limit(1))).scalar_one()
    tag = uuid4().hex[:6]
    yarn = Product(company_id=company_id, code=f"YRN-{tag}", name=f"30s Combed {tag}", product_type="yarn", unit_id=kg)
    fabric = Product(company_id=company_id, code=f"FAB-{tag}", name=f"30sVL-S/J {tag}", product_type="fabric", unit_id=kg)
    db.add_all([yarn, fabric])
    await db.flush()
    return SimpleNamespace(user=user_id, company=company_id, vendor=vendor, wh=warehouse, kg=kg,
                           yarn=yarn.id, fabric=fabric.id)


async def _grn(db, s, product_id, qty, rate, when):
    entry = await PurchaseService(db).create_purchase_entry(PurchaseEntryCreate(
        vendor_id=s.vendor, warehouse_id=s.wh, entry_date=when, invoice_number=f"INV-{uuid4().hex[:5]}",
        items=[GRNItemCreate(product_id=product_id, unit_id=s.kg, received_qty=qty, accepted_qty=qty, unit_price=rate)],
    ), s.company, s.user)
    return entry.items[0].lot_id


async def _left(db, lot_id):
    return D((await db.execute(text("SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions WHERE lot_id = :l"),
                               {"l": str(lot_id)})).scalar())


async def _scenario_internal():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            y1 = await _grn(db, s, s.yarn, D("100"), D("100"), date.today() - timedelta(days=20))
            y2 = await _grn(db, s, s.yarn, D("100"), D("110"), date.today() - timedelta(days=10))

            svc = FabricProductionService(db)
            prod = await svc.create(SimpleNamespace(
                product_id=s.fabric, dia=D("30"), colour_id=None, gsm=D("160"), knit_type="S/J",
                planned_output_qty=D("140"), output_warehouse_id=s.wh, notes=None, processes=[],
            ), s.company, s.user)
            assert [p.process_name for p in prod.processes] == ["Knitting", "Dyeing", "Compacting"]
            prod_id = prod.id

            await svc.issue_yarn(prod_id, SimpleNamespace(warehouse_id=s.wh, issue_date=None, lines=[
                SimpleNamespace(product_id=s.yarn, variant_id=None, inventory_lot_id=None, quantity=D("150"))]),
                s.company, s.user)
            prod = await svc.get(prod_id, s.company)
            layers = sorted((i.quantity, i.unit_cost) for i in prod.inputs)
            assert layers == [(D("50"), D("110")), (D("100"), D("100"))]
            assert svc.yarn_cost(prod) == D("15500.00")

            # Processing charges: knitting 1,800 + compacting 1,200, dyeing not needed.
            procs = {p.process_name: p.id for p in prod.processes}
            await svc.update_process(procs["Knitting"], _upd(input_qty=D("150"), output_qty=D("145"), cost=D("1800"), status="completed"), s.company)
            await svc.update_process(procs["Dyeing"], _upd(status="skipped"), s.company)
            await svc.update_process(procs["Compacting"], _upd(input_qty=D("145"), output_qty=D("140"), cost=D("1200"), status="completed"), s.company)

            prod = await svc.complete(prod_id, SimpleNamespace(
                output_qty=D("140"), rejected_qty=D("0"), other_cost=None, output_warehouse_id=s.wh, location_id=None,
                completed_date=None, quality_status="passed", gsm=None, dia=None, colour_id=None, knit_type=None,
                close_open_processes=False,
            ), s.company, s.user)
            assert prod.total_cost == D("18500.00")
            assert prod.cost_per_unit.quantize(D("0.01")) == D("132.14")
            assert prod.status == "completed"

            batch = (await db.execute(select(InventoryLot).where(InventoryLot.id == prod.output_lot_id))).scalar_one()
            assert batch.source_type == "production" and batch.unit_cost.quantize(D("0.01")) == D("132.14")
            assert await _left(db, batch.id) == D("140")
            assert await _left(db, y1) == D("0") and await _left(db, y2) == D("50")

            # The fabric's FIFO value is exactly what went in.
            layers = await InventoryService(db).fifo_layers(s.company, s.fabric, s.wh)
            assert sum(c * q for _, c, q in layers).quantize(D("1")) == D("18500")
        finally:
            await db.rollback()


def _upd(**kw):
    """A ProcessUpdate-like body: only the given fields count as set."""
    return SimpleNamespace(model_dump=lambda exclude_unset=True: kw)


def test_internal_fabric_costs_fifo_yarn_plus_processing():
    asyncio.run(_scenario_internal())


async def _scenario_cancel_restores_yarn():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            y1 = await _grn(db, s, s.yarn, D("100"), D("100"), date.today() - timedelta(days=5))
            svc = FabricProductionService(db)
            prod = await svc.create(SimpleNamespace(
                product_id=s.fabric, dia=None, colour_id=None, gsm=None, knit_type=None, planned_output_qty=None,
                output_warehouse_id=s.wh, notes=None, processes=[{"process_name": "Knitting"}],
            ), s.company, s.user)
            await svc.issue_yarn(prod.id, SimpleNamespace(warehouse_id=s.wh, issue_date=None, lines=[
                SimpleNamespace(product_id=s.yarn, variant_id=None, inventory_lot_id=None, quantity=D("60"))]), s.company, s.user)
            assert await _left(db, y1) == D("40")
            await svc.cancel(prod.id, s.company, s.user)
            assert await _left(db, y1) == D("100")
            layers = await InventoryService(db).fifo_layers(s.company, s.yarn, s.wh)
            assert [(lid, c, q) for lid, c, q in layers if lid == y1] == [(y1, D("100.0000"), D("100"))]
        finally:
            await db.rollback()


def test_cancel_returns_yarn_to_its_batches_at_original_cost():
    asyncio.run(_scenario_cancel_restores_yarn())


async def _scenario_purchase_and_lot():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            f1 = await _grn(db, s, s.fabric, D("200"), D("150"), date.today())
            batch = (await db.execute(select(InventoryLot).where(InventoryLot.id == f1))).scalar_one()
            assert batch.source_type == "purchase" and batch.unit_cost == D("150")
            inv = InventoryService(db)
            layers = await inv.fifo_layers(s.company, s.fabric, s.wh)
            assert [(lid, q) for lid, _, q in layers if lid] == [(f1, D("200"))]
            no_yarn_orders = (await db.execute(text(
                "SELECT COUNT(*) FROM fabric_productions WHERE product_id = :p"), {"p": str(s.fabric)})).scalar()
            assert no_yarn_orders == 0

            # Garment lot: reserve 120 kg of this batch, then issue it.
            from app.services.lot_allocation import LotAllocationService
            lot_id = (await db.execute(text("SELECT id FROM production_lots WHERE company_id = :c LIMIT 1"),
                                       {"c": str(s.company)})).scalar_one()
            alloc_svc = LotAllocationService(db)
            alloc = await alloc_svc.reserve(lot_id, SimpleNamespace(
                product_id=s.fabric, variant_id=None, inventory_lot_id=f1, warehouse_id=s.wh,
                quantity=D("120"), lot_material_id=None), s.company, s.user)
            # Only 80 kg is free for anyone else now.
            free = await inv.fifo_layers(s.company, s.fabric, s.wh)
            assert sum(q for _, _, q in free) == D("80")
            try:
                await alloc_svc.reserve(lot_id, SimpleNamespace(
                    product_id=s.fabric, variant_id=None, inventory_lot_id=f1, warehouse_id=s.wh,
                    quantity=D("100"), lot_material_id=None), s.company, s.user)
                raise AssertionError("over-reserving a batch should fail")
            except BusinessRulesError as e:
                assert e.code == "INSUFFICIENT_STOCK"

            mis = await alloc_svc.issue(alloc.id, D("120"), s.company, s.user)
            assert [(i.lot_id, i.issued_qty, i.unit_cost) for i in mis.items] == [(f1, D("120"), D("150"))]
            assert await _left(db, f1) == D("80")
            await db.refresh(alloc)
            assert alloc.status == "issued"

            # Yarn never goes to a garment lot.
            await _grn(db, s, s.yarn, D("10"), D("100"), date.today())
            from app.schemas.production import MaterialIssueCreate, MISItemCreate
            from app.services.production import ProductionService
            try:
                await ProductionService(db).create_mis(MaterialIssueCreate(
                    production_lot_id=lot_id, warehouse_id=s.wh, issue_date=date.today(),
                    items=[MISItemCreate(product_id=s.yarn, unit_id=s.kg, issued_qty=D("5"))],
                ), s.company, s.user)
                raise AssertionError("issuing yarn to a garment lot should fail")
            except BusinessRulesError as e:
                assert e.code == "YARN_NOT_FOR_LOTS"
        finally:
            await db.rollback()


def test_bought_fabric_is_a_batch_reserved_and_issued_to_a_lot():
    asyncio.run(_scenario_purchase_and_lot())


async def _scenario_lock():
    async with AsyncSessionLocal() as a, AsyncSessionLocal() as b:
        try:
            s = await _setup(a)
            await InventoryService(a).lock_stock(s.company, s.fabric, s.wh)
            got = (await b.execute(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:k, 0))"),
                                   {"k": f"stock:{s.company}:{s.fabric}:{s.wh}"})).scalar()
            assert got is False   # a second request waits instead of taking the same stock
        finally:
            await b.rollback()
            await a.rollback()


def test_stock_lock_blocks_a_concurrent_issue():
    asyncio.run(_scenario_lock())


# ── Finished goods are FIFO too; batches survive transfers ───────────────────

async def _scenario_finished_goods():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            from app.schemas.inventory import IssueParams, ReceiveParams, TransferParams
            fg = Product(company_id=s.company, code=f"FG-{uuid4().hex[:6]}", name="IC-298", product_type="finished_good", unit_id=s.kg)
            db.add(fg)
            await db.flush()
            fg_id = fg.id
            inv = InventoryService(db)
            for days, cost in ((10, D("100")), (5, D("120"))):
                await inv.receive(ReceiveParams(
                    company_id=s.company, product_id=fg_id, warehouse_id=s.wh, quantity=D("10"), unit_id=s.kg,
                    unit_cost=cost, material_type="finished_good", transaction_date=date.today() - timedelta(days=days),
                    reference_type="production_output"), s.user)
            txs, cost = await inv.issue_costed(IssueParams(
                company_id=s.company, product_id=fg_id, warehouse_id=s.wh, quantity=D("15"), unit_id=s.kg, unit_cost=D("0"),
                material_type="finished_good", transaction_date=date.today(), reference_type="delivery"), s.user)
            assert [(t.quantity, t.unit_cost) for t in txs] == [(D("10"), D("100")), (D("5"), D("120"))]
            assert cost == D("106.6667")   # (1000 + 600) / 15

            other = (await db.execute(select(Warehouse.id).where(Warehouse.company_id == s.company, Warehouse.id != s.wh).limit(1))).scalar_one()
            await inv.transfer(TransferParams(
                company_id=s.company, product_id=fg_id, from_warehouse_id=s.wh, to_warehouse_id=other, quantity=D("3"),
                unit_id=s.kg, unit_cost=D("0"), material_type="finished_good", transaction_date=date.today()), s.user)
            moved = await inv.fifo_layers(s.company, fg_id, other)
            assert [(c, q) for _, c, q in moved] == [(D("120.0000"), D("3"))]   # the batch and its cost moved with it
        finally:
            await db.rollback()


def test_finished_goods_issue_fifo_and_transfer_keeps_batches():
    asyncio.run(_scenario_finished_goods())


# ── Style yarn blend plans the fabric a lot needs; steps come from the master

async def _scenario_make_for_lot():
    async with AsyncSessionLocal() as db:
        try:
            s = await _setup(db)
            from app.models.production import LotMaterial, ProcessMaster
            from app.schemas.production import ProductionLotCreate, StyleCreate, StyleFabricIn, StyleYarnIn
            from app.services.production import ProductionService
            tag = uuid4().hex[:5]
            cotton = Product(company_id=s.company, code=f"Y1-{tag}", name=f"Cotton {tag}", product_type="yarn", unit_id=s.kg)
            poly = Product(company_id=s.company, code=f"Y2-{tag}", name=f"Poly {tag}", product_type="yarn", unit_id=s.kg)
            db.add_all([cotton, poly])
            knit = ProcessMaster(company_id=s.company, name=f"Knit {tag}", default_planned_rate=D("12"), default_tolerance_pct=D("3"),
                                 default_unit="kg", sort_order=0, is_active=True, used_for="fabric",
                                 created_at=__import__("datetime").datetime.now())
            db.add(knit)
            await db.flush()
            fabric_name = (await db.execute(select(Product.name).where(Product.id == s.fabric))).scalar_one()
            psvc = ProductionService(db)
            style = await psvc.create_style(StyleCreate(
                name=f"Style {tag}", final_output_unit="Pieces",
                fabrics=[StyleFabricIn(fabric_name=fabric_name, consumption="0.5", unit="kg")],
                yarns=[StyleYarnIn(yarn_name=f"Cotton {tag}", fabric_index=0, consumption_pct=65, unit="kg"),
                       StyleYarnIn(yarn_name=f"Poly {tag}", fabric_index=0, consumption_pct=35, unit="kg")],
            ), s.company, s.user)
            lot = await psvc.create_lot(ProductionLotCreate(style_id=style.id, planned_qty=100), s.company, s.user)
            # Creating the lot already put the style's fabric on its material list.
            lm = (await db.execute(select(LotMaterial).where(
                LotMaterial.production_lot_id == lot.id, LotMaterial.product_id == s.fabric))).scalar_one()

            svc = FabricProductionService(db)
            prod = await svc.create_for_lot(lot.id, lm.id, D("200"), s.company, s.user, staged=False)
            plans = sorted((p.yarn_name, p.planned_qty, p.product_id) for p in prod.yarn_plans)
            assert plans == [(f"Cotton {tag}", D("130.000"), cotton.id), (f"Poly {tag}", D("70.000"), poly.id)]
            assert prod.production_lot_id == lot.id and prod.planned_output_qty == D("200")
            assert [p.process_name for p in prod.processes] == ["Knitting", "Dyeing", "Compacting"]
            assert all(p.process_master_id for p in prod.processes)   # from the Process master

            step = await svc.add_process(prod.id, SimpleNamespace(model_dump=lambda: {"process_master_id": knit.id}), s.company)
            assert (step.process_name, step.rate, step.tolerance_pct) == (f"Knit {tag}", D("12"), D("3"))
        finally:
            await db.rollback()


def test_lot_fabric_from_yarn_uses_style_blend_and_master_steps():
    asyncio.run(_scenario_make_for_lot())

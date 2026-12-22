"""Yarn to Fabric Production.

Yarn Inventory -> Yarn Issue -> Knitting -> Dyeing -> Compacting / Finishing
-> Fabric Quality Check -> Fabric Inventory, with only the processes a fabric
actually needs.

Costing: the yarn is issued FIFO (one input row per yarn batch consumed, at
that batch's own cost), each process carries its own charge, and the finished
fabric batch is valued at

    (yarn issued - yarn returned) + process charges + other costs
    -------------------------------------------------------------
                      usable fabric output

e.g. 100 kg @ 100 + 50 kg @ 110 = 15,500 yarn, + 3,000 processing = 18,500,
over 140 kg usable = 132.14 / kg. That becomes the fabric batch's FIFO cost.
"""
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.business_rules import BusinessRulesError
from app.models.inventory import (
    FabricProduction, FabricProductionInput, FabricProductionProcess, FabricProductionYarnPlan, InventoryLot, InventoryTransaction,
)
from app.models.production import ProcessMaster
from app.models.master import Colour, Product, Unit
from app.schemas.inventory import IssueParams, ReceiveParams
from app.services.inventory import InventoryService
from app.services.sku import ensure_variant
from app.services.numbering import hold_numbering

DEFAULT_PROCESSES = ["Knitting", "Dyeing", "Compacting"]


def today_ist() -> date:
    """Today's date in India, where the business runs (the server clock is UTC)."""
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()
P2, Q3 = Decimal("0.01"), Decimal("0.001")


async def stock_unit_id(db: AsyncSession, product: Product, company_id: UUID) -> UUID:
    """The product's unit, else the unit its stock was booked in, else kg."""
    if product.unit_id:
        return product.unit_id
    booked = (await db.execute(
        select(InventoryTransaction.unit_id).where(InventoryTransaction.product_id == product.id).limit(1)
    )).scalar_one_or_none()
    if booked:
        return booked
    kg = (await db.execute(
        select(Unit.id).where(Unit.company_id == company_id, func.lower(Unit.abbreviation).in_(["kg", "kgs"])).limit(1)
    )).scalar_one_or_none()
    if not kg:
        raise BusinessRulesError("NO_UNIT", f"Give {product.name} a unit (e.g. kg) in Inventory > Products first")
    return kg


class FabricProductionService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.inv = InventoryService(db)

    async def _next_number(self, company_id: UUID) -> str:
        await hold_numbering(self.db, company_id, "fabric_productions")
        last = (await self.db.execute(
            select(func.max(FabricProduction.production_number)).where(
                FabricProduction.company_id == company_id, FabricProduction.production_number.like("FP%"))
        )).scalar()
        seq = int(last[2:]) + 1 if last and last[2:].isdigit() else 1
        return f"FP{seq:05d}"

    async def get(self, production_id: UUID, company_id: UUID, *, lock: bool = False) -> FabricProduction:
        q = select(FabricProduction).where(FabricProduction.id == production_id, FabricProduction.company_id == company_id)
        if lock:
            q = q.with_for_update()
        prod = (await self.db.execute(q)).scalar_one_or_none()
        if not prod:
            raise BusinessRulesError("NOT_FOUND", "Fabric production not found")
        return prod

    @staticmethod
    def _open(prod: FabricProduction) -> None:
        if prod.status in ("completed", "cancelled"):
            raise BusinessRulesError("CLOSED", f"{prod.production_number} is {prod.status} and can't be changed")

    async def _fabric(self, product_id: UUID, company_id: UUID) -> Product:
        product = (await self.db.execute(
            select(Product).where(Product.id == product_id, Product.company_id == company_id)
        )).scalar_one_or_none()
        if not product or product.product_type != "fabric":
            raise BusinessRulesError("NOT_FABRIC", "Choose a fabric from the Fabric master")
        return product

    async def _target_variant(self, product: Product, company_id: UUID, dia, colour_id) -> UUID | None:
        if dia in (None, "") and not colour_id:
            return None
        return (await ensure_variant(self.db, product, dia=dia, colour_id=colour_id)).id

    async def create(self, body, company_id: UUID, user_id: UUID) -> FabricProduction:
        product = await self._fabric(body.product_id, company_id)
        colour_name = None
        if body.colour_id:
            colour_name = (await self.db.execute(
                select(Colour.name).where(Colour.id == body.colour_id, Colour.company_id == company_id))).scalar_one_or_none()
        now = datetime.now(timezone.utc)
        prod = FabricProduction(
            company_id=company_id, production_number=await self._next_number(company_id),
            product_id=product.id, variant_id=await self._target_variant(product, company_id, body.dia, body.colour_id),
            output_warehouse_id=body.output_warehouse_id, planned_output_qty=body.planned_output_qty,
            status="draft", gsm=body.gsm if body.gsm is not None else product.gsm, dia=body.dia, colour=colour_name,
            knit_type=body.knit_type or product.fabric_type or product.construction, notes=body.notes,
            created_at=now, updated_at=now, created_by=user_id,
        )
        self.db.add(prod)
        await self.db.flush()
        steps = body.processes if body.processes else await self._default_steps(company_id)
        for i, step in enumerate(steps, start=1):
            data = step if isinstance(step, dict) else step.model_dump()
            self.db.add(await self._step(prod.id, i, data, company_id))
        await self.db.flush()
        await self.db.refresh(prod, ["processes", "inputs", "yarn_plans"])
        return prod

    async def update(self, production_id: UUID, body, company_id: UUID) -> FabricProduction:
        prod = await self.get(production_id, company_id, lock=True)
        self._open(prod)
        fields = body.model_dump(exclude_unset=True)
        for key in ("output_warehouse_id", "planned_output_qty", "gsm", "knit_type", "notes", "start_date"):
            if key in fields:
                setattr(prod, key, fields[key])
        if "dia" in fields or "colour_id" in fields:
            await self._set_dia_colour(prod, company_id, fields.get("dia", prod.dia),
                                       fields["colour_id"] if "colour_id" in fields else await self._colour_id(prod, company_id))
        prod.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return prod

    async def _colour_id(self, prod: FabricProduction, company_id: UUID) -> UUID | None:
        if not prod.colour:
            return None
        return (await self.db.execute(
            select(Colour.id).where(Colour.company_id == company_id, Colour.name == prod.colour))).scalars().first()

    async def _set_dia_colour(self, prod: FabricProduction, company_id: UUID, dia, colour_id) -> None:
        """Dia and colour decide the fabric SKU the output goes into."""
        product = await self._fabric(prod.product_id, company_id)
        prod.dia = dia
        prod.colour = (await self.db.execute(select(Colour.name).where(Colour.id == colour_id))).scalar_one_or_none() if colour_id else None
        prod.variant_id = await self._target_variant(product, company_id, dia, colour_id)

    # ── Processes ──────────────────────────────────────────────────────────

    async def add_process(self, production_id: UUID, body, company_id: UUID) -> FabricProductionProcess:
        prod = await self.get(production_id, company_id, lock=True)
        self._open(prod)
        seq = (max((p.seq for p in prod.processes), default=0)) + 1
        proc = await self._step(prod.id, seq, body.model_dump(), company_id)
        self.db.add(proc)
        await self.db.flush()
        return proc

    async def _master(self, company_id: UUID, master_id: UUID | None = None, name: str | None = None) -> ProcessMaster | None:
        q = select(ProcessMaster).where(ProcessMaster.company_id == company_id)
        if master_id:
            q = q.where(ProcessMaster.id == master_id)
        elif name:
            q = q.where(func.lower(ProcessMaster.name) == name.strip().lower())
        else:
            return None
        return (await self.db.execute(q)).scalars().first()

    async def _step(self, production_id: UUID, seq: int, data: dict, company_id: UUID) -> FabricProductionProcess:
        """A step from the Process master (its name, default rate and
        tolerance), or a named one-off when it isn't in the master."""
        master = await self._master(company_id, data.get("process_master_id"), data.get("process_name"))
        if data.get("process_master_id") and master is None:
            raise BusinessRulesError("BAD_PROCESS", "That process isn't in the Process master")
        name = master.name if master else (data.get("process_name") or "").strip()
        if not name:
            raise BusinessRulesError("BAD_PROCESS", "Name the step or pick it from the Process master")
        return FabricProductionProcess(
            production_id=production_id, seq=seq, process_name=name, process_master_id=master.id if master else None,
            mode=data.get("mode") or "internal", vendor_id=data.get("vendor_id"),
            tolerance_pct=data.get("tolerance_pct") if data.get("tolerance_pct") is not None else (master.default_tolerance_pct if master else None),
            rate=data.get("rate") if data.get("rate") is not None else (master.default_planned_rate if master else None),
            input_unit=master.default_unit if master else None, output_unit=master.default_unit if master else None,
            status="pending",
        )

    async def create_for_lot(self, lot_id: UUID, lot_material_id: UUID, quantity: Decimal | None,
                             company_id: UUID, user_id: UUID, *, staged: bool = True) -> FabricProduction:
        """Starts making a garment lot's fabric from yarn: the fabric and the
        quantity still needed, with the style's yarn blend for that fabric
        turned into planned yarn (blend % x kg wanted)."""
        from types import SimpleNamespace
        from app.models.production import LotMaterial, ProductionLot, Style, StyleFabric, StyleYarn
        lot = (await self.db.execute(select(ProductionLot).where(
            ProductionLot.id == lot_id, ProductionLot.company_id == company_id))).scalar_one_or_none()
        material = (await self.db.execute(select(LotMaterial).where(
            LotMaterial.id == lot_material_id, LotMaterial.production_lot_id == lot_id))).scalar_one_or_none()
        if not lot or not material:
            raise BusinessRulesError("NOT_FOUND", "That fabric isn't on this lot")
        product = await self._fabric(material.product_id, company_id)
        qty = Decimal(quantity) if quantity else (material.planned_qty or None)
        if staged:
            # Knitting -> dyeing per colour & dia -> compacting -> fabric GRN.
            from app.services.fabric_stages import FabricStageService
            return await FabricStageService(self.db).create_staged_for_lot(lot, product, qty, company_id, user_id)

        plan: list[tuple[UUID | None, str, Decimal | None]] = []
        if lot.style_id:
            fabrics = (await self.db.execute(select(StyleFabric).where(StyleFabric.style_id == lot.style_id))).scalars().all()
            batch_product = {}
            ids = [f.lot_id for f in fabrics if f.lot_id]
            if ids:
                batch_product = dict((await self.db.execute(select(InventoryLot.id, InventoryLot.product_id).where(InventoryLot.id.in_(ids)))).all())
            mine = [f for f in fabrics if batch_product.get(f.lot_id) == product.id or f.fabric_name.strip().lower() == product.name.strip().lower()]
            yarns = (await self.db.execute(select(StyleYarn).where(StyleYarn.style_id == lot.style_id))).scalars().all()
            if mine:
                linked = [y for y in yarns if y.style_fabric_id in {f.id for f in mine}]
                yarns = linked or ([y for y in yarns if y.style_fabric_id is None] if len(fabrics) == 1 else [])
            elif len(fabrics) > 1:
                yarns = []
            yarn_batch = {}
            yids = [y.lot_id for y in yarns if y.lot_id]
            if yids:
                yarn_batch = dict((await self.db.execute(select(InventoryLot.id, InventoryLot.product_id).where(InventoryLot.id.in_(yids)))).all())
            yarn_products = {n.strip().lower(): i for i, n in (await self.db.execute(select(Product.id, Product.name).where(
                Product.company_id == company_id, Product.product_type == "yarn"))).all()}
            for y in yarns:
                pct = y.consumption_pct if y.consumption_pct is not None else (Decimal("100") if len(yarns) == 1 else None)
                pid = yarn_batch.get(y.lot_id) or yarn_products.get(y.yarn_name.strip().lower())
                plan.append((pid, y.yarn_name, pct))

        prod = await self.create(SimpleNamespace(
            product_id=product.id, dia=None, colour_id=None, gsm=None, knit_type=None, planned_output_qty=qty,
            output_warehouse_id=None, notes=f"For garment lot {lot.lot_number}", processes=await self._default_steps(company_id),
        ), company_id, user_id)
        prod.production_lot_id = lot.id
        for pid, name, pct in plan:
            self.db.add(FabricProductionYarnPlan(
                production_id=prod.id, product_id=pid, yarn_name=name, consumption_pct=pct,
                planned_qty=(qty * pct / 100).quantize(Q3) if qty and pct is not None else None,
            ))
        await self.db.flush()
        await self.db.refresh(prod, ["yarn_plans"])
        return prod

    async def _default_steps(self, company_id: UUID) -> list[dict]:
        """Knitting, dyeing, compacting from the master (with their defaults)."""
        steps = []
        for name in DEFAULT_PROCESSES:
            m = await self._master(company_id, name=name)
            steps.append({"process_master_id": m.id} if m else {"process_name": name})
        return steps

    async def _process(self, process_id: UUID, company_id: UUID) -> tuple[FabricProductionProcess, FabricProduction]:
        proc = (await self.db.execute(select(FabricProductionProcess).where(FabricProductionProcess.id == process_id))).scalar_one_or_none()
        if not proc:
            raise BusinessRulesError("NOT_FOUND", "Process not found")
        prod = await self.get(proc.production_id, company_id, lock=True)
        self._open(prod)
        return proc, prod

    async def update_process(self, process_id: UUID, body, company_id: UUID) -> FabricProductionProcess:
        proc, prod = await self._process(process_id, company_id)
        fields = body.model_dump(exclude_unset=True)
        for key, value in fields.items():
            setattr(proc, key, value)
        if proc.mode == "internal":
            proc.vendor_id = None
        # Wastage is what went in and didn't come out good or rejected, unless entered.
        if "wastage_qty" not in fields and proc.input_qty is not None and proc.output_qty is not None:
            proc.wastage_qty = max(Decimal("0"), proc.input_qty - proc.output_qty - (proc.rejected_qty or Decimal("0")))
        # The charge is entered, or rate x the quantity processed.
        if "cost" not in fields and proc.rate is not None:
            basis = proc.output_qty if proc.output_qty is not None else proc.input_qty
            if basis is not None:
                proc.cost = (proc.rate * basis).quantize(P2, ROUND_HALF_UP)
        if proc.status == "in_process" and not proc.start_date:
            proc.start_date = today_ist()
        if proc.status == "completed" and not proc.completed_date:
            proc.completed_date = today_ist()
        if proc.status in ("in_process", "completed") and prod.status == "draft":
            prod.status = "in_process"
        await self.db.flush()
        return proc

    async def delete_process(self, process_id: UUID, company_id: UUID) -> None:
        proc, _ = await self._process(process_id, company_id)
        await self.db.delete(proc)
        await self.db.flush()

    def process_warnings(self, proc: FabricProductionProcess) -> str | None:
        """Loss beyond the process tolerance, if any."""
        if proc.tolerance_pct is None or not proc.input_qty or proc.output_qty is None:
            return None
        loss_pct = (proc.input_qty - proc.output_qty) / proc.input_qty * 100
        if loss_pct > proc.tolerance_pct:
            return f"Loss {loss_pct.quantize(P2)}% is over the {proc.tolerance_pct.normalize():f}% tolerance"
        return None

    # ── Yarn ───────────────────────────────────────────────────────────────

    async def issue_yarn(self, production_id: UUID, body, company_id: UUID, user_id: UUID) -> FabricProduction:
        prod = await self.get(production_id, company_id, lock=True)
        self._open(prod)
        when = body.issue_date or today_ist()
        now = datetime.now(timezone.utc)
        for line in body.lines:
            if line.quantity <= 0:
                continue
            yarn = (await self.db.execute(
                select(Product).where(Product.id == line.product_id, Product.company_id == company_id))).scalar_one_or_none()
            if not yarn or yarn.product_type != "yarn":
                raise BusinessRulesError("NOT_YARN", "Only yarn is issued to fabric production")
            unit_id = await stock_unit_id(self.db, yarn, company_id)
            txs = await self.inv.issue_fifo(IssueParams(
                company_id=company_id, product_id=yarn.id, variant_id=line.variant_id, warehouse_id=body.warehouse_id,
                quantity=Decimal(line.quantity).quantize(Q3), unit_id=unit_id, unit_cost=Decimal("0"),
                material_type="yarn", transaction_date=when, reference_type="fabric_production",
                reference_id=prod.id, notes=f"{prod.production_number}: {yarn.name} issued",
            ), user_id=user_id, from_lot_id=line.inventory_lot_id)
            for tx in txs:
                self.db.add(FabricProductionInput(
                    production_id=prod.id, product_id=yarn.id, variant_id=line.variant_id, inventory_lot_id=tx.lot_id,
                    warehouse_id=body.warehouse_id, quantity=tx.quantity, unit_id=unit_id, unit_cost=tx.unit_cost,
                    total_cost=tx.total_cost, inv_transaction_id=tx.id, issue_date=when, created_at=now,
                ))
        if prod.status == "draft":
            prod.status = "in_process"
        prod.start_date = prod.start_date or when
        prod.updated_at = now
        await self.db.flush()
        await self.db.refresh(prod, ["inputs"])
        return prod

    async def return_yarn(self, input_id: UUID, quantity: Decimal, company_id: UUID, user_id: UUID) -> FabricProduction:
        inp = (await self.db.execute(select(FabricProductionInput).where(FabricProductionInput.id == input_id))).scalar_one_or_none()
        if not inp:
            raise BusinessRulesError("NOT_FOUND", "Yarn issue not found")
        prod = await self.get(inp.production_id, company_id, lock=True)
        self._open(prod)
        await self._return(prod, inp, Decimal(quantity).quantize(Q3), user_id)
        await self.db.flush()
        return prod

    async def _return(self, prod: FabricProduction, inp: FabricProductionInput, qty: Decimal, user_id: UUID) -> None:
        left = inp.quantity - inp.returned_qty
        if qty <= 0 or qty > left:
            raise BusinessRulesError("BAD_QTY", f"Up to {left.normalize():f} of this yarn can be returned")
        # Back into the batch it came from, at that batch's cost: the
        # reversal restores the original valuation exactly.
        await self.inv.receive(ReceiveParams(
            company_id=prod.company_id, product_id=inp.product_id, variant_id=inp.variant_id,
            warehouse_id=inp.warehouse_id, lot_id=inp.inventory_lot_id, quantity=qty, unit_id=inp.unit_id,
            unit_cost=inp.unit_cost, material_type="yarn", transaction_date=today_ist(),
            reference_type="fabric_production_return", reference_id=prod.id,
            notes=f"{prod.production_number}: yarn returned",
        ), user_id=user_id)
        inp.returned_qty = inp.returned_qty + qty

    # ── Close ──────────────────────────────────────────────────────────────

    @staticmethod
    def yarn_cost(prod: FabricProduction) -> Decimal:
        return sum(((i.quantity - i.returned_qty) * i.unit_cost for i in prod.inputs), Decimal("0")).quantize(P2, ROUND_HALF_UP)

    @staticmethod
    def yarn_net_qty(prod: FabricProduction) -> Decimal:
        return sum((i.quantity - i.returned_qty for i in prod.inputs), Decimal("0"))

    async def complete(self, production_id: UUID, body, company_id: UUID, user_id: UUID) -> FabricProduction:
        prod = await self.get(production_id, company_id, lock=True)
        self._open(prod)
        if prod.workflow == "staged":
            raise BusinessRulesError("STAGED", "Receive this fabric colour by colour through the fabric GRN")
        if self.yarn_net_qty(prod) <= 0:
            raise BusinessRulesError("NO_YARN", "Issue the yarn before completing the fabric")
        output = Decimal(body.output_qty).quantize(Q3)
        if output <= 0:
            raise BusinessRulesError("NO_OUTPUT", "Enter the usable fabric received")
        warehouse_id = body.output_warehouse_id or prod.output_warehouse_id
        if not warehouse_id:
            raise BusinessRulesError("NO_WAREHOUSE", "Choose the warehouse the fabric goes into")
        open_steps = [p.process_name for p in prod.processes if p.status in ("pending", "in_process")]
        if open_steps and not body.close_open_processes:
            raise BusinessRulesError("PROCESSES_OPEN", f"Still open: {', '.join(open_steps)}. Complete or skip them first.")
        for p in prod.processes:
            if p.status in ("pending", "in_process"):
                p.status = "completed"
                p.completed_date = p.completed_date or (body.completed_date or today_ist())

        product = await self._fabric(prod.product_id, company_id)
        if body.dia is not None or body.colour_id is not None:
            await self._set_dia_colour(
                prod, company_id, body.dia if body.dia is not None else prod.dia,
                body.colour_id if body.colour_id is not None else await self._colour_id(prod, company_id))
        when = body.completed_date or today_ist()
        prod.yarn_cost = self.yarn_cost(prod)
        prod.process_cost = sum((p.cost or Decimal("0") for p in prod.processes if p.status != "skipped"), Decimal("0")).quantize(P2)
        prod.other_cost = Decimal(body.other_cost or 0).quantize(P2)
        prod.total_cost = prod.yarn_cost + prod.process_cost + prod.other_cost
        prod.cost_per_unit = (prod.total_cost / output).quantize(Decimal("0.0001"), ROUND_HALF_UP)
        prod.output_qty = output
        prod.rejected_qty = Decimal(body.rejected_qty or 0).quantize(Q3)
        prod.quality_status = body.quality_status or "passed"
        prod.output_warehouse_id = warehouse_id
        if body.gsm is not None:
            prod.gsm = body.gsm
        if body.knit_type:
            prod.knit_type = body.knit_type

        blend = await self._blend(prod)
        unit_id = await stock_unit_id(self.db, product, company_id)
        batch = await self.inv.create_batch(
            company_id=company_id, product_id=product.id, variant_id=prod.variant_id, material_type="fabric",
            unit_cost=prod.cost_per_unit, source_type="production", source_id=prod.id, received_date=when,
            warehouse_id=warehouse_id, user_id=user_id, manufactured_date=when,
            location_id=body.location_id, quality_status=prod.quality_status, rejected_qty=prod.rejected_qty,
            gsm=prod.gsm, diameter_inches=prod.dia, colour=prod.colour, construction=prod.knit_type,
            blend_composition=blend, notes=f"Made in {prod.production_number}",
        )
        await self.inv.receive(ReceiveParams(
            company_id=company_id, product_id=product.id, variant_id=prod.variant_id, warehouse_id=warehouse_id,
            lot_id=batch.id, quantity=output, unit_id=unit_id, unit_cost=prod.cost_per_unit, material_type="fabric",
            transaction_date=when, reference_type="fabric_production", reference_id=prod.id,
            notes=f"{prod.production_number}: fabric received into batch {batch.lot_number}",
        ), user_id=user_id)
        prod.output_lot_id = batch.id
        prod.status = "completed"
        prod.completed_date = when
        prod.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return prod

    async def _blend(self, prod: FabricProduction) -> str | None:
        by_yarn: dict[UUID, Decimal] = {}
        for i in prod.inputs:
            by_yarn[i.product_id] = by_yarn.get(i.product_id, Decimal("0")) + (i.quantity - i.returned_qty)
        total = sum(by_yarn.values(), Decimal("0"))
        if not total:
            return None
        names = dict((await self.db.execute(select(Product.id, Product.name).where(Product.id.in_(by_yarn)))).all())
        return " / ".join(f"{names.get(pid, 'Yarn')} {(q / total * 100).quantize(Decimal('0.1'))}%" for pid, q in by_yarn.items())

    async def cancel(self, production_id: UUID, company_id: UUID, user_id: UUID) -> FabricProduction:
        """Cancels an unfinished production and returns every kg of yarn still
        out to the batch it came from, at its original cost."""
        prod = await self.get(production_id, company_id, lock=True)
        self._open(prod)
        for inp in prod.inputs:
            left = inp.quantity - inp.returned_qty
            if left > 0:
                await self._return(prod, inp, left, user_id)
        prod.status = "cancelled"
        prod.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return prod

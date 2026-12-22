"""Fabric dyeing: grey fabric goes out, coloured fabric comes back.

One dyeing record takes kg out of a grey SKU (30s-VL-S/J-34dia, or the
fabric's general stock when it has no SKU yet) and puts kg into one SKU per
colour received (30s-VL-S/J-34dia-Grey, ...-34dia-Navy), creating those SKUs
when they're new. The dyed fabric is valued at what the grey fabric cost plus
the dyeing charge, spread evenly over the kg received, so a weight gain or
loss in dyeing is reflected in the per-kg cost.
"""
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.business_rules import BusinessRulesError
from app.models.inventory import FabricDyeing, FabricDyeingLine, InventoryLot, InventoryTransaction, LotMaterialAllocation
from app.models.master import Colour, Product, ProductVariant, Unit
from app.models.purchase import Vendor
from app.schemas.inventory import IssueParams, ReceiveParams
from app.services.inventory import InventoryService
from app.services.fabric_production import today_ist
from app.services.audit import record_audit
from app.services.sku import ensure_variant
from app.utils.dates import future_date_error
from app.services.numbering import hold_numbering

Q3 = Decimal("0.001")
# Most a dyeing may gain in weight (moisture, finish); more is a typing mistake.
MAX_GAIN_PCT = Decimal("10")
# Vendor types that are never the dyer.
NOT_DYERS = ("supplier", "transporter", "agent")
P2 = Decimal("0.01")


class DyeingService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.inv = InventoryService(db)

    async def _next_number(self, company_id: UUID) -> str:
        await hold_numbering(self.db, company_id, "fabric_dyeings")
        last = (await self.db.execute(
            select(func.max(FabricDyeing.dyeing_number)).where(
                FabricDyeing.company_id == company_id, FabricDyeing.dyeing_number.like("DY%"))
        )).scalar()
        seq = int(last[2:]) + 1 if last and last[2:].isdigit() else 1
        return f"DY{seq:05d}"

    async def _unit_id(self, product: Product, company_id: UUID) -> UUID:
        """The product's unit, else whatever unit its stock was booked in, else kg."""
        if product.unit_id:
            return product.unit_id
        booked = (await self.db.execute(
            select(InventoryTransaction.unit_id).where(InventoryTransaction.product_id == product.id).limit(1)
        )).scalar_one_or_none()
        if booked:
            return booked
        kg = (await self.db.execute(
            select(Unit.id).where(Unit.company_id == company_id, func.lower(Unit.abbreviation).in_(["kg", "kgs"])).limit(1)
        )).scalar_one_or_none()
        if not kg:
            raise BusinessRulesError("NO_UNIT", "Give this fabric a unit (e.g. kg) in Inventory > Products first")
        return kg

    async def _grey_balance(self, company_id: UUID, product_id: UUID, warehouse_id: UUID, variant_id: UUID | None) -> Decimal:
        # Stock with no SKU is counted on its own: the product's total would
        # also include fabric already dyed into colour SKUs.
        row = await self.db.execute(text("""
            SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions
            WHERE company_id = :c AND product_id = :p AND warehouse_id = :w
              AND ((CAST(:v AS uuid) IS NULL AND variant_id IS NULL) OR variant_id = CAST(:v AS uuid))
        """), {"c": str(company_id), "p": str(product_id), "w": str(warehouse_id), "v": str(variant_id) if variant_id else None})
        return Decimal(row.scalar() or 0)

    async def _check(self, body, company_id: UUID):
        """Everything a dyeing must satisfy before stock moves. Returns
        (product, grey SKU or None, lines, input kg, output kg, date)."""
        product = (await self.db.execute(
            select(Product).where(Product.id == body.product_id, Product.company_id == company_id)
        )).scalar_one_or_none()
        if not product or product.product_type != "fabric":
            raise BusinessRulesError("NOT_FABRIC", "Choose a fabric to dye")
        grey = None
        if body.from_variant_id:
            grey = (await self.db.execute(
                select(ProductVariant).where(ProductVariant.id == body.from_variant_id, ProductVariant.product_id == product.id)
            )).scalar_one_or_none()
            if not grey:
                raise BusinessRulesError("BAD_SKU", "That SKU doesn't belong to this fabric")
        lines = [l for l in body.lines if l.quantity and l.quantity > 0]
        if not lines:
            raise BusinessRulesError("NO_COLOURS", "Add at least one colour with the kg received")
        colour_ids = [l.colour_id for l in lines]
        if len(set(colour_ids)) != len(colour_ids):
            raise BusinessRulesError("DUP_COLOUR", "Each colour can appear once; add its kg together")
        known = set((await self.db.execute(
            select(Colour.id).where(Colour.company_id == company_id, Colour.id.in_(colour_ids))
        )).scalars().all())
        if len(known) != len(colour_ids):
            raise BusinessRulesError("BAD_COLOUR", "Pick colours from the Colour master")
        if body.vendor_id:
            vtype = (await self.db.execute(
                select(Vendor.vendor_type).where(Vendor.id == body.vendor_id, Vendor.company_id == company_id)
            )).scalar_one_or_none()
            if vtype is None:
                raise BusinessRulesError("BAD_VENDOR", "Dyer not found")
            if vtype in NOT_DYERS:
                raise BusinessRulesError("NOT_A_DYER", "Pick a job worker as the dyer, not a supplier, transporter or agent")

        when = body.dyeing_date or today_ist()
        if (msg := future_date_error(when, "The dyeing date")):
            raise BusinessRulesError("FUTURE_DATE", msg)
        input_qty = Decimal(body.input_qty).quantize(Q3)
        if input_qty <= 0:
            raise BusinessRulesError("NO_INPUT", "Enter the kg of grey fabric sent for dyeing")
        output_qty = sum((Decimal(l.quantity) for l in lines), Decimal("0")).quantize(Q3)
        available = await self._grey_balance(company_id, product.id, body.warehouse_id, grey.id if grey else None)
        if input_qty > available:
            raise BusinessRulesError(
                "INSUFFICIENT_STOCK",
                f"Only {available.normalize():f} of {grey.sku if grey else product.name} is in that warehouse",
                available=available, shortage=input_qty - available,
            )
        # Dyeing usually loses weight; a small gain (moisture, finish) is fine,
        # more than that is a typing mistake that would create fabric from nothing.
        most = (input_qty * (1 + MAX_GAIN_PCT / 100)).quantize(Q3)
        if output_qty > most:
            raise BusinessRulesError(
                "TOO_MUCH_GAIN",
                f"{output_qty.normalize():f} kg received from {input_qty.normalize():f} kg sent is more than a "
                f"{MAX_GAIN_PCT.normalize():f}% gain (at most {most.normalize():f} kg). Check the kg sent and received.",
            )
        return product, grey, lines, input_qty, output_qty, when

    async def create(self, body, company_id: UUID, user_id: UUID) -> FabricDyeing:
        product, grey, lines, input_qty, output_qty, when = await self._check(body, company_id)
        dyeing = FabricDyeing(
            company_id=company_id, dyeing_number=await self._next_number(company_id), dyeing_date=when,
            product_id=product.id, warehouse_id=body.warehouse_id, input_qty=input_qty, output_qty=output_qty,
            created_by=user_id,
        )
        self.db.add(dyeing)
        await self.db.flush()
        await self._apply(dyeing, body, product, grey, lines, input_qty, output_qty, when, user_id)
        await record_audit(self.db, company_id=company_id, user_id=user_id, entity_type="fabric_dyeing",
                           entity_id=dyeing.id, action="create", new=self._snapshot(dyeing))
        return dyeing

    async def _apply(self, dyeing: FabricDyeing, body, product, grey, lines, input_qty, output_qty, when, user_id) -> None:
        """Move the stock: grey kg out (FIFO, at batch cost), one colour SKU
        batch in per line at (grey cost + dyeing charge) / kg received."""
        company_id = dyeing.company_id
        charge = Decimal(body.dyeing_charge) if body.dyeing_charge is not None else (
            Decimal(body.rate_per_kg or 0) * output_qty)
        charge = charge.quantize(P2, ROUND_HALF_UP)
        unit_id = await self._unit_id(product, company_id)
        dyeing.dyeing_date = when
        dyeing.product_id = product.id
        dyeing.from_variant_id = grey.id if grey else None
        dyeing.warehouse_id = body.warehouse_id
        dyeing.vendor_id = body.vendor_id
        dyeing.input_qty, dyeing.output_qty = input_qty, output_qty
        dyeing.rate_per_kg = body.rate_per_kg
        dyeing.dyeing_charge = charge
        dyeing.notes = body.notes

        label = grey.sku if grey else product.name
        outs = await self.inv.issue_fifo(IssueParams(
            company_id=company_id, product_id=product.id, variant_id=grey.id if grey else None,
            warehouse_id=body.warehouse_id, quantity=input_qty, unit_id=unit_id, unit_cost=Decimal("0"),
            material_type="fabric", transaction_date=when, reference_type="fabric_dyeing",
            reference_id=dyeing.id, notes=f"Dyeing {dyeing.dyeing_number}: {label} sent for dyeing",
        ), user_id=user_id, negative_stock_allowed=True)   # checked above against grey stock only
        grey_cost = sum((Decimal(t.total_cost or 0) for t in outs), Decimal("0")).quantize(P2, ROUND_HALF_UP)
        dyeing.grey_cost = grey_cost
        unit_cost = ((grey_cost + charge) / output_qty).quantize(Decimal("0.0001"), ROUND_HALF_UP)

        for l in lines:
            variant = await ensure_variant(self.db, product, colour_id=l.colour_id, dia=grey.dia if grey else None)
            qty = Decimal(l.quantity).quantize(Q3)
            self.db.add(FabricDyeingLine(
                dyeing_id=dyeing.id, colour_id=l.colour_id, variant_id=variant.id, quantity=qty, unit_cost=unit_cost,
            ))
            await self.inv.receive(ReceiveParams(
                company_id=company_id, product_id=product.id, variant_id=variant.id,
                warehouse_id=body.warehouse_id, quantity=qty, unit_id=unit_id, unit_cost=unit_cost,
                material_type="fabric", transaction_date=when, reference_type="fabric_dyeing",
                reference_id=dyeing.id, notes=f"Dyeing {dyeing.dyeing_number}: received as {variant.sku}",
            ), user_id=user_id)
        await self.db.flush()
        await self.db.refresh(dyeing, ["lines"])

    # ── Correct / cancel ────────────────────────────────────────────────────

    @staticmethod
    def _snapshot(d: FabricDyeing) -> dict:
        return {
            "dyeing_date": d.dyeing_date, "product_id": d.product_id, "from_variant_id": d.from_variant_id,
            "warehouse_id": d.warehouse_id, "vendor_id": d.vendor_id, "input_qty": d.input_qty, "output_qty": d.output_qty,
            "grey_cost": d.grey_cost, "rate_per_kg": d.rate_per_kg, "dyeing_charge": d.dyeing_charge, "notes": d.notes,
            "status": d.status, "lines": [f"{l.colour_id}: {l.quantity} kg" for l in d.lines],
        }

    async def _get(self, dyeing_id: UUID, company_id: UUID) -> FabricDyeing:
        dyeing = (await self.db.execute(
            select(FabricDyeing).where(FabricDyeing.id == dyeing_id, FabricDyeing.company_id == company_id)
        )).scalar_one_or_none()
        if dyeing is None:
            raise BusinessRulesError("NOT_FOUND", "Dyeing not found")
        if dyeing.status == "cancelled":
            raise BusinessRulesError("CANCELLED", f"Dyeing {dyeing.dyeing_number} is cancelled")
        return dyeing

    async def _take_back(self, dyeing: FabricDyeing) -> None:
        """Undo the dyeing's stock movements: only while none of the dyed
        fabric has been used, moved or reserved."""
        receipts = (await self.db.execute(
            select(InventoryTransaction.id, InventoryTransaction.lot_id).where(
                InventoryTransaction.reference_type == "fabric_dyeing", InventoryTransaction.reference_id == dyeing.id,
                InventoryTransaction.direction == 1)
        )).all()
        receipt_ids = [r.id for r in receipts]
        batch_ids = [r.lot_id for r in receipts if r.lot_id]
        if batch_ids:
            used = (await self.db.execute(
                select(InventoryLot.lot_number).join(InventoryTransaction, InventoryTransaction.lot_id == InventoryLot.id)
                .where(InventoryLot.id.in_(batch_ids), InventoryTransaction.id.notin_(receipt_ids)).limit(1)
            )).scalar_one_or_none()
            if used is None:
                used = (await self.db.execute(
                    select(InventoryLot.lot_number).join(LotMaterialAllocation, LotMaterialAllocation.inventory_lot_id == InventoryLot.id)
                    .where(InventoryLot.id.in_(batch_ids)).limit(1)
                )).scalar_one_or_none()
            if used is not None:
                raise BusinessRulesError(
                    "DYED_FABRIC_USED",
                    f"Dyed fabric from {dyeing.dyeing_number} (batch {used}) has already been used, moved or reserved, "
                    "so this dyeing can't be changed. Record a stock adjustment instead.",
                )
        await self.db.execute(delete(InventoryTransaction).where(
            InventoryTransaction.reference_type == "fabric_dyeing", InventoryTransaction.reference_id == dyeing.id))
        if batch_ids:
            await self.db.execute(delete(InventoryLot).where(InventoryLot.id.in_(batch_ids)))
        await self.db.execute(delete(FabricDyeingLine).where(FabricDyeingLine.dyeing_id == dyeing.id))
        await self.db.flush()
        self.db.expire(dyeing, ["lines"])

    async def update(self, dyeing_id: UUID, body, company_id: UUID, user_id: UUID) -> FabricDyeing:
        """Correct a dyeing: its stock is taken back and booked again from the
        corrected figures, under the same number."""
        dyeing = await self._get(dyeing_id, company_id)
        old = self._snapshot(dyeing)
        await self._take_back(dyeing)
        product, grey, lines, input_qty, output_qty, when = await self._check(body, company_id)
        await self._apply(dyeing, body, product, grey, lines, input_qty, output_qty, when, user_id)
        dyeing.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        await record_audit(self.db, company_id=company_id, user_id=user_id, entity_type="fabric_dyeing",
                           entity_id=dyeing.id, action="update", old=old, new=self._snapshot(dyeing))
        return dyeing

    async def cancel(self, dyeing_id: UUID, reason: str | None, company_id: UUID, user_id: UUID) -> FabricDyeing:
        """Cancel a dyeing: grey fabric goes back, the colour batches go; the
        record stays, marked cancelled."""
        dyeing = await self._get(dyeing_id, company_id)
        old = self._snapshot(dyeing)
        await self._take_back(dyeing)
        dyeing.status = "cancelled"
        dyeing.cancelled_at = datetime.now(timezone.utc)
        dyeing.cancelled_by = user_id
        dyeing.cancel_reason = (reason or "").strip() or None
        dyeing.updated_at = dyeing.cancelled_at
        await self.db.flush()
        await self.db.refresh(dyeing, ["lines"])
        await record_audit(self.db, company_id=company_id, user_id=user_id, entity_type="fabric_dyeing",
                           entity_id=dyeing.id, action="cancel", old=old,
                           new={"status": "cancelled", "cancel_reason": dyeing.cancel_reason})
        return dyeing

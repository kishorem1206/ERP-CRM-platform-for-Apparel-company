"""Fabric dyeing: grey fabric goes out, coloured fabric comes back.

One dyeing record takes kg out of a grey SKU (30s-VL-S/J-34dia, or the
fabric's general stock when it has no SKU yet) and puts kg into one SKU per
colour received (30s-VL-S/J-34dia-Grey, ...-34dia-Navy), creating those SKUs
when they're new. The dyed fabric is valued at what the grey fabric cost plus
the dyeing charge, spread evenly over the kg received, so a weight gain or
loss in dyeing is reflected in the per-kg cost.
"""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.business_rules import BusinessRulesError
from app.models.inventory import FabricDyeing, FabricDyeingLine, InventoryTransaction
from app.models.master import Colour, Product, ProductVariant, Unit
from app.schemas.inventory import IssueParams, ReceiveParams
from app.services.inventory import InventoryService
from app.services.fabric_production import today_ist
from app.services.sku import ensure_variant

Q3 = Decimal("0.001")
P2 = Decimal("0.01")


class DyeingService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.inv = InventoryService(db)

    async def _next_number(self, company_id: UUID) -> str:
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

    async def create(self, body, company_id: UUID, user_id: UUID) -> FabricDyeing:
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

        input_qty = Decimal(body.input_qty).quantize(Q3)
        available = await self._grey_balance(company_id, product.id, body.warehouse_id, grey.id if grey else None)
        if input_qty <= 0:
            raise BusinessRulesError("NO_INPUT", "Enter the kg of grey fabric sent for dyeing")
        if input_qty > available:
            raise BusinessRulesError(
                "INSUFFICIENT_STOCK",
                f"Only {available.normalize():f} of {grey.sku if grey else product.name} is in that warehouse",
                available=available, shortage=input_qty - available,
            )

        output_qty = sum((Decimal(l.quantity) for l in lines), Decimal("0")).quantize(Q3)
        charge = Decimal(body.dyeing_charge) if body.dyeing_charge is not None else (
            Decimal(body.rate_per_kg or 0) * output_qty)
        charge = charge.quantize(P2, ROUND_HALF_UP)
        unit_id = await self._unit_id(product, company_id)
        when = body.dyeing_date or today_ist()

        dyeing = FabricDyeing(
            company_id=company_id, dyeing_number=await self._next_number(company_id), dyeing_date=when,
            product_id=product.id, from_variant_id=grey.id if grey else None, warehouse_id=body.warehouse_id,
            vendor_id=body.vendor_id, input_qty=input_qty, output_qty=output_qty, rate_per_kg=body.rate_per_kg,
            dyeing_charge=charge, notes=body.notes, created_by=user_id,
        )
        self.db.add(dyeing)
        await self.db.flush()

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
        return dyeing

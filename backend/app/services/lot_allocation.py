"""Fabric (and other material) batches reserved for a garment lot.

Production lot -> fabric requirement -> pick batches (shown oldest first with
each batch's FIFO cost and what's free) -> reserve -> issue when the floor
needs it. Reserved quantity is held out of every other FIFO pick; issuing
draws from exactly the reserved batch at its own cost.
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.business_rules import BusinessRulesError
from app.models.inventory import InventoryLot, LotMaterialAllocation
from app.models.master import Product
from app.models.production import LotMaterial, ProductionLot
from app.schemas.production import MaterialIssueCreate, MISItemCreate
from app.services.fabric_production import stock_unit_id, today_ist
from app.services.inventory import InventoryService


class LotAllocationService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.inv = InventoryService(db)

    async def _lot(self, lot_id: UUID, company_id: UUID) -> ProductionLot:
        lot = (await self.db.execute(
            select(ProductionLot).where(ProductionLot.id == lot_id, ProductionLot.company_id == company_id))).scalar_one_or_none()
        if not lot:
            raise BusinessRulesError("NOT_FOUND", "Production lot not found")
        if lot.status in ("completed", "cancelled"):
            raise BusinessRulesError("LOT_CLOSED", f"Lot {lot.lot_number} is {lot.status}")
        return lot

    async def options(self, lot_id: UUID, product_id: UUID, company_id: UUID, variant_id: UUID | None = None) -> list[dict]:
        """Every batch of this material with stock free to reserve, in FIFO
        order per warehouse, with its cost and age."""
        await self._lot(lot_id, company_id)
        whs = (await self.db.execute(text("""
            SELECT DISTINCT t.warehouse_id, w.name FROM inventory_transactions t JOIN warehouses w ON w.id = t.warehouse_id
            WHERE t.company_id = :c AND t.product_id = :p
        """), {"c": str(company_id), "p": str(product_id)})).all()
        out = []
        for wh_id, wh_name in whs:
            for lot_layer_id, cost, qty in await self.inv.fifo_layers(company_id, product_id, wh_id, variant_id):
                if not lot_layer_id:
                    continue   # reservations are per batch
                b = (await self.db.execute(text("""
                    SELECT l.lot_number, l.supplier_batch_no, l.source_type, l.colour, l.gsm, l.diameter_inches AS dia,
                           l.quality_status, v.sku, COALESCE(l.received_date, l.invoice_date, l.created_at::date) AS received_date
                    FROM inventory_lots l LEFT JOIN product_variants v ON v.id = l.variant_id WHERE l.id = :l
                """), {"l": str(lot_layer_id)})).mappings().one()
                out.append({
                    "inventory_lot_id": lot_layer_id, "warehouse_id": wh_id, "warehouse_name": wh_name,
                    "unit_cost": cost, "available": qty, **dict(b),
                    "age_days": max(0, (today_ist() - b["received_date"]).days) if b["received_date"] else None,
                })
        return out

    async def reserve(self, lot_id: UUID, body, company_id: UUID, user_id: UUID) -> LotMaterialAllocation:
        lot = await self._lot(lot_id, company_id)
        product = (await self.db.execute(
            select(Product).where(Product.id == body.product_id, Product.company_id == company_id))).scalar_one_or_none()
        if not product or product.product_type == "finished_good":
            raise BusinessRulesError("BAD_MATERIAL", "Choose a material")
        if product.product_type == "yarn":
            raise BusinessRulesError("YARN_NOT_FOR_LOTS", "Garment lots use fabric; yarn goes to Yarn to Fabric Production")
        batch = (await self.db.execute(
            select(InventoryLot).where(InventoryLot.id == body.inventory_lot_id, InventoryLot.company_id == company_id,
                                       InventoryLot.product_id == product.id))).scalar_one_or_none()
        if not batch:
            raise BusinessRulesError("BAD_BATCH", "That batch isn't stock of this material")
        if batch.quality_status in ("hold", "failed"):
            raise BusinessRulesError("BATCH_ON_HOLD", f"Batch {batch.lot_number} is {batch.quality_status} in quality check")
        qty = Decimal(body.quantity)
        await self.inv.lock_stock(company_id, product.id, body.warehouse_id)
        free = sum((q for lid, _, q in await self.inv.fifo_layers(company_id, product.id, body.warehouse_id)
                    if lid == batch.id), Decimal("0"))
        if qty <= 0 or qty > free:
            raise BusinessRulesError(
                "INSUFFICIENT_STOCK", f"Only {free.normalize():f} of batch {batch.lot_number} is free in that warehouse",
                available=free, shortage=max(qty - free, Decimal("0")))
        if body.lot_material_id:
            ok = (await self.db.execute(select(LotMaterial.id).where(
                LotMaterial.id == body.lot_material_id, LotMaterial.production_lot_id == lot.id))).scalar_one_or_none()
            if not ok:
                raise BusinessRulesError("BAD_LINE", "That material line isn't on this lot")
        alloc = LotMaterialAllocation(
            company_id=company_id, production_lot_id=lot.id, lot_material_id=body.lot_material_id,
            product_id=product.id, variant_id=batch.variant_id, inventory_lot_id=batch.id,
            warehouse_id=body.warehouse_id, quantity=qty, status="reserved",
            created_at=datetime.now(timezone.utc), created_by=user_id,
        )
        self.db.add(alloc)
        await self.db.flush()
        return alloc

    async def _alloc(self, alloc_id: UUID, company_id: UUID) -> LotMaterialAllocation:
        alloc = (await self.db.execute(
            select(LotMaterialAllocation).where(LotMaterialAllocation.id == alloc_id, LotMaterialAllocation.company_id == company_id)
            .with_for_update())).scalar_one_or_none()
        if not alloc:
            raise BusinessRulesError("NOT_FOUND", "Reservation not found")
        return alloc

    async def release(self, alloc_id: UUID, company_id: UUID) -> LotMaterialAllocation:
        """Frees what's still reserved; anything already issued stays issued."""
        alloc = await self._alloc(alloc_id, company_id)
        if alloc.status != "reserved":
            raise BusinessRulesError("ALLOCATION_CLOSED", "This reservation is already closed")
        if alloc.issued_qty > 0:
            alloc.quantity = alloc.issued_qty
            alloc.status = "issued"
        else:
            alloc.status = "released"
        await self.db.flush()
        return alloc

    async def issue(self, alloc_id: UUID, quantity: Decimal | None, company_id: UUID, user_id: UUID,
                    issue_date: date | None = None, stage_id: UUID | None = None):
        """Issues reserved stock to the lot on a Material Issue Slip, at the
        reserved batch's own cost."""
        from app.services.production import ProductionService
        alloc = await self._alloc(alloc_id, company_id)
        if alloc.status != "reserved":
            raise BusinessRulesError("ALLOCATION_CLOSED", "This reservation is already issued or released")
        open_qty = alloc.quantity - alloc.issued_qty
        qty = Decimal(quantity) if quantity else open_qty
        if qty <= 0 or qty > open_qty:
            raise BusinessRulesError("BAD_QTY", f"Up to {open_qty.normalize():f} is reserved")
        product = (await self.db.execute(select(Product).where(Product.id == alloc.product_id))).scalar_one()
        return await ProductionService(self.db).create_mis(MaterialIssueCreate(
            production_lot_id=alloc.production_lot_id, stage_id=stage_id, warehouse_id=alloc.warehouse_id,
            issue_date=issue_date or today_ist(), notes="Reserved batch issued",
            items=[MISItemCreate(product_id=alloc.product_id, variant_id=alloc.variant_id, issued_qty=qty,
                                 unit_id=await stock_unit_id(self.db, product, company_id), allocation_id=alloc.id)],
        ), company_id, user_id)

    async def list_for_lot(self, lot_id: UUID, company_id: UUID) -> list[dict]:
        rows = (await self.db.execute(text("""
            SELECT a.id, a.lot_material_id, a.product_id, p.name AS product_name, a.variant_id, v.sku,
                   a.inventory_lot_id, l.lot_number, l.supplier_batch_no, l.source_type, l.unit_cost,
                   a.warehouse_id, w.name AS warehouse_name, a.quantity, a.issued_qty, a.status, a.created_at,
                   ROUND((a.quantity) * COALESCE(l.unit_cost, 0), 2) AS value, u.abbreviation AS unit
            FROM lot_material_allocations a
            JOIN products p ON p.id = a.product_id
            JOIN inventory_lots l ON l.id = a.inventory_lot_id
            LEFT JOIN product_variants v ON v.id = a.variant_id
            LEFT JOIN warehouses w ON w.id = a.warehouse_id
            LEFT JOIN units u ON u.id = p.unit_id
            WHERE a.production_lot_id = :lot AND a.company_id = :c AND a.status <> 'released'
            ORDER BY a.created_at
        """), {"lot": str(lot_id), "c": str(company_id)})).mappings().all()
        return [dict(r) for r in rows]

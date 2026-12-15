"""MaterialsService: create yarn, fabric, trim lots and fabric runs."""
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, text, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.business_rules import BusinessRulesError
from app.models.inventory import FabricRun, FabricVariant, InventoryLot, InventoryTransaction, MaterialCompositionItem, TrimVariant
from app.models.master import Product
from app.models.production import MaterialIssueItem
from app.models.purchase import PurchaseEntryItem
from app.models.sales import DeliveryItem
from app.schemas.inventory import ReceiveParams
from app.schemas.materials import FabricCreate, FabricRunCreate, TrimCreate, YarnCreate
from app.services.inventory import InventoryService
from app.services.sku import colour_id_for, ensure_variant


class MaterialsService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.inv = InventoryService(db)

    async def _next_number(self, company_id: UUID, document_type: str) -> str:
        """Concurrency-safe sequence number using document_sequences SELECT FOR UPDATE."""
        result = await self.db.execute(
            text("""
                SELECT prefix, separator, year_format, next_number, padding
                FROM document_sequences
                WHERE company_id = :cid AND document_type = :dtype
                FOR UPDATE
            """),
            {"cid": str(company_id), "dtype": document_type},
        )
        row = result.mappings().first()
        if row is None:
            # Fallback: count existing lots of this type
            count_result = await self.db.execute(
                text("SELECT COUNT(*) FROM inventory_lots WHERE company_id = :cid AND material_type = :mtype"),
                {"cid": str(company_id), "mtype": document_type},
            )
            seq = (count_result.scalar() or 0) + 1
            prefix = {"yarn": "YRN", "fabric": "FAB", "trim": "TRM", "fabric_run": "FR"}.get(document_type, "LOT")
            return f"{prefix}{seq:05d}"

        prefix = row["prefix"] or ""
        sep = row["separator"] or ""
        next_num = row["next_number"]
        padding = row["padding"] or 5
        year_format = row["year_format"] or ""

        year_part = ""
        if year_format:
            now = datetime.now(timezone.utc)
            year_part = now.strftime(year_format) + sep

        number_part = str(next_num).zfill(padding)
        lot_number = f"{prefix}{sep}{year_part}{number_part}"

        await self.db.execute(
            text("UPDATE document_sequences SET next_number = next_number + 1 WHERE company_id = :cid AND document_type = :dtype"),
            {"cid": str(company_id), "dtype": document_type},
        )
        return lot_number

    def _blend_summary(self, compositions: list) -> str:
        return " / ".join(f"{c.fibre_name} {c.percentage}%" for c in compositions) if compositions else ""

    async def create_yarn(self, body: YarnCreate, company_id: UUID, user_id: UUID) -> InventoryLot:
        lot_number = body.lot_number or await self._next_number(company_id, "yarn")
        blend_summary = self._blend_summary(body.compositions)
        fibre_type = body.compositions[0].fibre_name if len(body.compositions) == 1 else ("blend" if body.compositions else None)

        lot = InventoryLot(
            company_id=company_id,
            lot_number=lot_number,
            material_type="yarn",
            source_type="purchase" if body.supplier_id else "manual",
            received_date=body.invoice_date or body.transaction_date or date.today(),
            warehouse_id=body.warehouse_id,
            product_id=body.product_id,
            brand_id=body.brand_id,
            supplier_id=body.supplier_id,
            invoice_number=body.invoice_number,
            invoice_date=body.invoice_date,
            yarn_count=body.yarn_count,
            ply=body.ply,
            mill=body.mill,
            spinning_type=body.spinning_type,
            treatment=body.treatment,
            colour=body.colour,
            fibre_type=fibre_type,
            blend_composition=blend_summary,
            bags=body.bags,
            kg_per_bag=body.kg_per_bag,
            unit_cost=body.unit_cost,
            notes=body.notes,
            created_by=user_id,
        )
        self.db.add(lot)
        await self.db.flush()

        for comp in body.compositions:
            self.db.add(MaterialCompositionItem(
                inventory_lot_id=lot.id,
                fibre_name=comp.fibre_name,
                percentage=comp.percentage,
            ))

        if body.warehouse_id and body.product_id and body.unit_id and body.bags and body.kg_per_bag:
            quantity = body.bags * body.kg_per_bag
            await self.inv.receive(
                ReceiveParams(
                    company_id=company_id,
                    product_id=body.product_id,
                    warehouse_id=body.warehouse_id,
                    lot_id=lot.id,
                    quantity=quantity,
                    unit_id=body.unit_id,
                    unit_cost=body.unit_cost or Decimal("0"),
                    material_type="yarn",
                    transaction_date=body.transaction_date or date.today(),
                    reference_type="lot",
                    reference_id=lot.id,
                    notes=f"Yarn lot {lot_number} received",
                ),
                user_id=user_id,
            )

        await self.db.flush()
        return lot

    async def create_fabric(self, body: FabricCreate, company_id: UUID, user_id: UUID) -> InventoryLot:
        lot_number = body.lot_number or await self._next_number(company_id, "fabric")
        blend_summary = self._blend_summary(body.compositions)
        fibre_type = body.compositions[0].fibre_name if len(body.compositions) == 1 else ("blend" if body.compositions else None)

        lot = InventoryLot(
            company_id=company_id,
            lot_number=lot_number,
            material_type="fabric",
            source_type="purchase" if body.supplier_id else "manual",
            received_date=body.invoice_date or body.transaction_date or date.today(),
            warehouse_id=body.warehouse_id,
            product_id=body.product_id,
            brand_id=body.brand_id,
            supplier_id=body.supplier_id,
            invoice_number=body.invoice_number,
            invoice_date=body.invoice_date,
            construction=body.construction,
            gsm=body.gsm,
            diameter_inches=body.diameter_inches,
            colour=body.colour,
            finish=body.finish,
            fibre_type=fibre_type,
            blend_composition=blend_summary,
            split_by_colour=body.split_by_colour,
            split_by_dia=body.split_by_dia,
            unit_cost=body.unit_cost,
            notes=body.notes,
            created_by=user_id,
        )
        self.db.add(lot)
        await self.db.flush()

        for comp in body.compositions:
            self.db.add(MaterialCompositionItem(
                inventory_lot_id=lot.id,
                fibre_name=comp.fibre_name,
                percentage=comp.percentage,
            ))

        for fv in body.fabric_variants:
            self.db.add(FabricVariant(
                inventory_lot_id=lot.id,
                colour=fv.colour,
                dia_inches=fv.dia_inches,
                notes=fv.notes,
            ))

        # A lot of one dia / colour is stocked under its own SKU
        # (30s-VL-S/J-34dia, or ...-34dia-Grey when it arrives dyed).
        variant_id = None
        if body.product_id and not body.split_by_colour and not body.split_by_dia and (body.diameter_inches or body.colour):
            product = (await self.db.execute(
                select(Product).where(Product.id == body.product_id, Product.company_id == company_id)
            )).scalar_one_or_none()
            if product is not None:
                variant = await ensure_variant(
                    self.db, product, dia=body.diameter_inches,
                    colour_id=await colour_id_for(self.db, company_id, body.colour),
                )
                variant_id = lot.variant_id = variant.id

        if body.warehouse_id and body.product_id and body.unit_id and body.quantity:
            await self.inv.receive(
                ReceiveParams(
                    company_id=company_id,
                    product_id=body.product_id,
                    variant_id=variant_id,
                    warehouse_id=body.warehouse_id,
                    lot_id=lot.id,
                    quantity=body.quantity,
                    unit_id=body.unit_id,
                    unit_cost=body.unit_cost or Decimal("0"),
                    material_type="fabric",
                    transaction_date=body.transaction_date or date.today(),
                    reference_type="lot",
                    reference_id=lot.id,
                    notes=f"Fabric lot {lot_number} received",
                ),
                user_id=user_id,
            )

        await self.db.flush()
        return lot

    async def create_trim(self, body: TrimCreate, company_id: UUID, user_id: UUID) -> InventoryLot:
        lot_number = body.lot_number or await self._next_number(company_id, "trim")

        lot = InventoryLot(
            company_id=company_id,
            lot_number=lot_number,
            material_type="trim",
            source_type="purchase" if body.supplier_id else "manual",
            received_date=body.invoice_date or body.transaction_date or date.today(),
            warehouse_id=body.warehouse_id,
            product_id=body.product_id,
            brand_id=body.brand_id,
            trim_type=body.trim_type,
            trim_unit=body.trim_unit,
            supplier_id=body.supplier_id,
            invoice_number=body.invoice_number,
            invoice_date=body.invoice_date,
            colour=body.colour,
            split_by_colour=body.split_by_colour,
            unit_cost=body.unit_cost,
            notes=body.notes,
            created_by=user_id,
        )
        self.db.add(lot)
        await self.db.flush()

        for tv in body.trim_variants:
            self.db.add(TrimVariant(
                inventory_lot_id=lot.id,
                colour=tv.colour,
                notes=tv.notes,
            ))

        if body.warehouse_id and body.product_id and body.unit_id and body.quantity:
            await self.inv.receive(
                ReceiveParams(
                    company_id=company_id,
                    product_id=body.product_id,
                    warehouse_id=body.warehouse_id,
                    lot_id=lot.id,
                    quantity=body.quantity,
                    unit_id=body.unit_id,
                    unit_cost=body.unit_cost or Decimal("0"),
                    material_type="trim",
                    transaction_date=body.transaction_date or date.today(),
                    reference_type="lot",
                    reference_id=lot.id,
                    notes=f"Trim lot {lot_number} received",
                ),
                user_id=user_id,
            )

        await self.db.flush()
        return lot

    async def create_fabric_run(self, body: FabricRunCreate, company_id: UUID, user_id: UUID) -> FabricRun:
        run_number = body.run_number or await self._next_number(company_id, "fabric_run")
        run = FabricRun(
            company_id=company_id,
            run_number=run_number,
            construction=body.construction,
            input_lot_id=body.input_lot_id,
            input_qty=body.input_qty,
            machine=body.machine,
            started_at=body.started_at,
            notes=body.notes,
            status="open",
            created_by=user_id,
        )
        self.db.add(run)
        await self.db.flush()
        return run

    async def lot_stock_product_ids(self, lot_id: UUID) -> list[UUID]:
        """Products this lot's stock records are under. Each record keeps its
        own product, independent of the lot's link."""
        result = await self.db.execute(union(*(
            select(model.product_id).where(model.lot_id == lot_id)
            for model in (InventoryTransaction, MaterialIssueItem, PurchaseEntryItem, DeliveryItem)
        )))
        return list(result.scalars().all())

    async def link_lot_product(self, lot_id: UUID, product_id: UUID | None, company_id: UUID) -> InventoryLot | None:
        """Sets the catalog product a lot belongs to. Stock records are never
        rewritten, so a lot that has any can only point at the product they
        are under: _get_fifo_layers treats a lot as a cost layer of its linked
        product, and a different one would issue this stock under that product."""
        lot = (await self.db.execute(
            select(InventoryLot).where(InventoryLot.id == lot_id, InventoryLot.company_id == company_id)
        )).scalar_one_or_none()
        if lot is None:
            return None

        if product_id is not None:
            product = (await self.db.execute(
                select(Product).where(Product.id == product_id, Product.company_id == company_id)
            )).scalar_one_or_none()
            if product is None or product.product_type != lot.material_type:
                raise BusinessRulesError("INVALID_LOT_PRODUCT", f"Choose a {lot.material_type} product for this lot.")

        stock_products = await self.lot_stock_product_ids(lot_id)
        if stock_products and set(stock_products) != {product_id}:
            raise BusinessRulesError(
                "LOT_HAS_STOCK",
                "This lot already has stock records, so it can only be linked to the product they are under.",
            )

        lot.product_id = product_id
        await self.db.flush()
        return lot

    async def list_lots(
        self, company_id: UUID, material_type: str | None = None,
        trim_type: str | None = None,
        page: int = 1, page_size: int = 50, q: str | None = None, sort: str = "newest",
    ) -> tuple[list[InventoryLot], int]:
        """One page of lots. `q` matches the lot number, item, SKU, colour,
        invoice, supplier and specification (typed % and _ are literal)."""
        from sqlalchemy import func, or_
        from app.models.master import Product, ProductVariant
        from app.models.purchase import Vendor
        from app.utils.search import like_contains
        stmt = select(InventoryLot).where(InventoryLot.company_id == company_id)
        if material_type:
            stmt = stmt.where(InventoryLot.material_type == material_type)
        if trim_type:
            stmt = stmt.where(InventoryLot.trim_type == trim_type)
        if q and q.strip():
            pat = like_contains(q.strip())
            fields = [InventoryLot.lot_number, InventoryLot.colour, InventoryLot.invoice_number, InventoryLot.yarn_count,
                      InventoryLot.blend_composition, InventoryLot.fibre_type, InventoryLot.construction,
                      InventoryLot.trim_type, InventoryLot.supplier_batch_no]
            stmt = stmt.where(or_(
                *[f.ilike(pat, escape="\\") for f in fields],
                InventoryLot.product_id.in_(select(Product.id).where(
                    Product.company_id == company_id,
                    or_(Product.name.ilike(pat, escape="\\"), Product.code.ilike(pat, escape="\\")))),
                InventoryLot.variant_id.in_(select(ProductVariant.id).where(ProductVariant.sku.ilike(pat, escape="\\"))),
                InventoryLot.supplier_id.in_(select(Vendor.id).where(
                    Vendor.company_id == company_id, Vendor.name.ilike(pat, escape="\\"))),
            ))
        total = (await self.db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
        order = {
            "lot": [InventoryLot.lot_number.asc()],
            "-lot": [InventoryLot.lot_number.desc()],
            "oldest": [InventoryLot.created_at.asc()],
        }.get(sort, [InventoryLot.created_at.desc()])
        stmt = stmt.order_by(*order, InventoryLot.id).offset((page - 1) * page_size).limit(page_size)
        rows = (await self.db.execute(stmt)).scalars().all()
        return list(rows), total

    async def list_trim_types(self, company_id: UUID) -> list[tuple[str, int]]:
        """Distinct trim types with lot counts, for filter chips on the Trims tab."""
        result = await self.db.execute(
            text("""
                SELECT trim_type, COUNT(*) AS cnt
                FROM inventory_lots
                WHERE company_id = :cid AND material_type = 'trim' AND trim_type IS NOT NULL
                GROUP BY trim_type
                ORDER BY trim_type
            """),
            {"cid": str(company_id)},
        )
        return [(row.trim_type, row.cnt) for row in result.all()]

    async def list_fabric_runs(
        self, company_id: UUID, status: str | None = None,
        page: int = 1, page_size: int = 50,
    ) -> tuple[list[FabricRun], int]:
        q = select(FabricRun).where(FabricRun.company_id == company_id)
        if status:
            q = q.where(FabricRun.status == status)
        from sqlalchemy import func
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(FabricRun.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        rows = (await self.db.execute(q)).scalars().all()
        return list(rows), total

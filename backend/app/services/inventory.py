from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.business_rules import business_rules, BusinessRulesError
from app.models.inventory import InventoryLot, InventoryTransaction
from app.models.master import Product, ProductVariant, Warehouse
from app.models.user import User
from app.schemas.inventory import AdjustParams, IssueParams, ReceiveParams, TransferParams


class InventoryService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.layer_variant: dict = {}   # batch -> its SKU, from the last fifo_layers() call

    async def get_balance(
        self,
        company_id: UUID,
        product_id: UUID,
        warehouse_id: UUID,
        variant_id: UUID | None = None,
    ) -> Decimal:
        result = await self.db.execute(
            text("""
                SELECT COALESCE(SUM(quantity * direction), 0)
                FROM inventory_transactions
                WHERE company_id = :company_id
                  AND product_id = :product_id
                  AND warehouse_id = :warehouse_id
                  AND (CAST(:variant_id AS UUID) IS NULL OR variant_id = CAST(:variant_id AS UUID))
            """),
            {
                "company_id": str(company_id),
                "product_id": str(product_id),
                "warehouse_id": str(warehouse_id),
                "variant_id": str(variant_id) if variant_id else None,
            },
        )
        return Decimal(result.scalar() or 0)

    async def get_lot_balance(self, lot_id: UUID) -> Decimal:
        """Remaining physical quantity of one specific InventoryLot batch,
        across all warehouses — used by BOM (Phase 6) to show "available
        stock" against a material requirement that's linked to a specific
        received batch (StyleFabric/StyleTrim/StyleYarn.lot_id).
        """
        result = await self.db.execute(
            text("SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions WHERE lot_id = :lot_id"),
            {"lot_id": str(lot_id)},
        )
        return Decimal(result.scalar() or 0)

    async def get_weighted_avg_cost(
        self,
        company_id: UUID,
        product_id: UUID,
        warehouse_id: UUID,
        variant_id: UUID | None = None,
    ) -> Decimal:
        """Weighted-average cost of this product's receipts into this warehouse
        (stock_in/transfer_in), used to value stock leaving via issue/transfer-out
        at its real cost instead of whatever price it's being sold for — see the
        16-item request item #13 (finished-goods -> warehouse -> sold pricing).
        Not true FIFO (reserved for item #10's cost-layer work); a defensible
        simpler approximation in the meantime.
        """
        # Only receipts that carry a rate: a ₹0 receipt (no price entered)
        # would otherwise drag the average down. If this warehouse has none,
        # use the product's priced receipts anywhere, then its cost price.
        result = await self.db.execute(
            text("""
                SELECT
                    (SELECT SUM(quantity * unit_cost) / NULLIF(SUM(quantity), 0)
                     FROM inventory_transactions
                     WHERE company_id = :company_id AND product_id = :product_id
                       AND warehouse_id = :warehouse_id
                       AND (CAST(:variant_id AS UUID) IS NULL OR variant_id = CAST(:variant_id AS UUID))
                       AND direction = 1 AND unit_cost > 0) AS here,
                    (SELECT SUM(quantity * unit_cost) / NULLIF(SUM(quantity), 0)
                     FROM inventory_transactions
                     WHERE company_id = :company_id AND product_id = :product_id
                       AND (CAST(:variant_id AS UUID) IS NULL OR variant_id = CAST(:variant_id AS UUID))
                       AND direction = 1 AND unit_cost > 0) AS anywhere,
                    (SELECT cost_price FROM products WHERE id = :product_id) AS cost_price
            """),
            {
                "company_id": str(company_id),
                "product_id": str(product_id),
                "warehouse_id": str(warehouse_id),
                "variant_id": str(variant_id) if variant_id else None,
            },
        )
        row = result.one()
        return Decimal(row.here or row.anywhere or row.cost_price or 0)

    async def get_total_balance(
        self,
        company_id: UUID,
        product_id: UUID,
        variant_id: UUID | None = None,
    ) -> Decimal:
        """Physical balance across ALL warehouses - used for the Sales Order
        availability check (ERP Upgrade §2), where a warehouse hasn't been
        chosen yet (that only happens at Delivery time)."""
        result = await self.db.execute(
            text("""
                SELECT COALESCE(SUM(quantity * direction), 0)
                FROM inventory_transactions
                WHERE company_id = :company_id
                  AND product_id = :product_id
                  AND (CAST(:variant_id AS UUID) IS NULL OR variant_id = CAST(:variant_id AS UUID))
            """),
            {
                "company_id": str(company_id),
                "product_id": str(product_id),
                "variant_id": str(variant_id) if variant_id else None,
            },
        )
        return Decimal(result.scalar() or 0)

    _SOURCE_BY_REFERENCE = {
        "purchase_entry": "purchase", "lot": "purchase", "fabric_dyeing": "dyeing",
        "fabric_production": "production", "mis_return": "return", "manual": "manual",
        "production_output": "production", "sales_return": "return", "retail_return": "return",
        "retail_invoice_cancel": "return", "delivery_cancel": "return",
    }

    async def receive(self, params: ReceiveParams, user_id: UUID) -> InventoryTransaction:
        # Every receipt is its own batch, so it keeps its own cost and place
        # in FIFO order (raw materials and finished goods alike).
        if params.lot_id is None and params.quantity > 0:
            kind = (await self.db.execute(select(Product.product_type).where(Product.id == params.product_id))).scalar_one_or_none()
            if kind:
                lot = await self.create_batch(
                    company_id=params.company_id, product_id=params.product_id, variant_id=params.variant_id,
                    material_type=kind, unit_cost=params.unit_cost,
                    source_type=self._SOURCE_BY_REFERENCE.get(params.reference_type or "manual", params.reference_type or "manual"),
                    source_id=params.reference_id, received_date=params.transaction_date,
                    warehouse_id=params.warehouse_id, user_id=user_id, notes=params.notes,
                )
                params = params.model_copy(update={"lot_id": lot.id})
        elif params.lot_id is not None and params.variant_id is None:
            # Back into an existing batch with no SKU given (e.g. a material
            # return whose issue line named only the batch): the batch's SKU,
            # as a stock-out from it takes, so the SKU's balance stays right.
            batch_variant = (await self.db.execute(
                select(InventoryLot.variant_id).where(InventoryLot.id == params.lot_id))).scalar_one_or_none()
            if batch_variant is not None:
                params = params.model_copy(update={"variant_id": batch_variant})
        tx = InventoryTransaction(
            company_id=params.company_id,
            transaction_type="stock_in",
            reference_type=params.reference_type,
            reference_id=params.reference_id,
            material_type=params.material_type,
            product_id=params.product_id,
            variant_id=params.variant_id,
            warehouse_id=params.warehouse_id,
            lot_id=params.lot_id,
            quantity=params.quantity,
            unit_id=params.unit_id,
            unit_cost=params.unit_cost,
            total_cost=params.quantity * params.unit_cost,
            direction=1,
            transaction_date=params.transaction_date,
            notes=params.notes,
            created_by=user_id,
        )
        self.db.add(tx)
        await self.db.flush()
        return tx

    async def issue(
        self,
        params: IssueParams,
        user_id: UUID,
        negative_stock_allowed: bool = False,
    ) -> InventoryTransaction:
        """Single-row stock-out kept for older callers: it now goes FIFO and
        returns the first row (see issue_fifo for all of them)."""
        if params.quantity <= 0:
            raise BusinessRulesError("INVALID_QUANTITY", "Quantity to issue must be more than 0")
        txs = await self.issue_fifo(params, user_id, negative_stock_allowed, from_lot_id=params.lot_id)
        if not txs:
            raise BusinessRulesError("INVALID_QUANTITY", "Nothing was issued")
        return txs[0]

    async def issue_costed(
        self, params: IssueParams, user_id: UUID, negative_stock_allowed: bool = False, exact_variant: bool = False,
    ) -> tuple[list[InventoryTransaction], Decimal]:
        """FIFO stock-out plus the cost per unit it came to (value / quantity),
        for documents that keep one cost per line (delivery, retail bill)."""
        txs = await self.issue_fifo(params, user_id, negative_stock_allowed, from_lot_id=params.lot_id, exact_variant=exact_variant)
        qty = sum((t.quantity for t in txs), Decimal("0"))
        value = sum((t.total_cost for t in txs), Decimal("0"))
        return txs, (value / qty).quantize(Decimal("0.0001")) if qty else Decimal("0")

    # ── FIFO core ────────────────────────────────────────────────────────────
    # A batch (InventoryLot) is a FIFO layer: its remaining quantity in a
    # warehouse is the sum of the stock rows that carry its lot_id, and every
    # stock_out row that names a lot_id is the FIFO ledger entry for that
    # layer, at that layer's own unit_cost. Stock booked before batches
    # existed for every receipt (lot_id NULL) is treated as the oldest layer
    # and valued at the average of those untracked receipts.

    async def lock_stock(self, company_id: UUID, product_id: UUID, warehouse_id: UUID) -> None:
        """Serialises stock-outs of one product in one warehouse until the
        transaction ends, so two requests can't both take the same layer."""
        await self.db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"stock:{company_id}:{product_id}:{warehouse_id}"},
        )

    async def reserved_by_batch(
        self, company_id: UUID, product_id: UUID, warehouse_id: UUID, exclude_allocation_id: UUID | None = None,
    ) -> dict[UUID, Decimal]:
        """Open reservations (reserved, not yet issued) per batch."""
        rows = await self.db.execute(text("""
            SELECT inventory_lot_id, SUM(quantity - issued_qty) AS open_qty
            FROM lot_material_allocations
            WHERE company_id = :c AND product_id = :p AND warehouse_id = :w AND status = 'reserved'
              AND (CAST(:x AS uuid) IS NULL OR id <> CAST(:x AS uuid))
            GROUP BY inventory_lot_id
        """), {"c": str(company_id), "p": str(product_id), "w": str(warehouse_id),
               "x": str(exclude_allocation_id) if exclude_allocation_id else None})
        return {r.inventory_lot_id: Decimal(r.open_qty) for r in rows if Decimal(r.open_qty) > 0}

    async def fifo_layers(
        self, company_id: UUID, product_id: UUID, warehouse_id: UUID, variant_id: UUID | None = None,
        *, skip_reserved: bool = True, exclude_allocation_id: UUID | None = None, exact_variant: bool = False,
    ) -> list[tuple[UUID | None, Decimal, Decimal]]:
        """(batch id or None for untracked stock, unit cost, quantity free to
        issue), oldest first. With no variant, any of the product's batches
        qualify (fabric issued by product) unless exact_variant asks for stock
        that has no variant at all."""
        params = {"c": str(company_id), "p": str(product_id), "w": str(warehouse_id),
                  "v": str(variant_id) if variant_id else None}
        variant_sql = "l.variant_id IS NULL" if exact_variant and variant_id is None else \
            "(CAST(:v AS uuid) IS NULL OR l.variant_id = CAST(:v AS uuid))"
        rows = (await self.db.execute(text(f"""
            SELECT l.id AS lot_id, l.unit_cost, l.variant_id,
                   COALESCE((SELECT SUM(t.quantity * t.direction) FROM inventory_transactions t
                             WHERE t.lot_id = l.id AND t.warehouse_id = :w), 0) AS remaining
            FROM inventory_lots l
            WHERE l.company_id = :c AND l.product_id = :p AND {variant_sql}
            ORDER BY COALESCE(l.received_date, l.invoice_date, l.created_at::date), l.created_at, l.id
        """), params)).fetchall()
        self.layer_variant = {r.lot_id: r.variant_id for r in rows}
        tracked = [(r.lot_id, r.unit_cost, Decimal(r.remaining)) for r in rows if Decimal(r.remaining) > 0]

        if exact_variant and variant_id is None:
            balance = Decimal((await self.db.execute(text(
                "SELECT COALESCE(SUM(quantity * direction), 0) FROM inventory_transactions "
                "WHERE company_id = :c AND product_id = :p AND warehouse_id = :w AND variant_id IS NULL"), params)).scalar() or 0)
        else:
            balance = await self.get_balance(company_id, product_id, warehouse_id, variant_id)
        untracked = balance - sum((q for _, _, q in tracked), Decimal("0"))
        avg = None
        layers: list[tuple[UUID | None, Decimal, Decimal]] = []
        if untracked > 0:
            row = (await self.db.execute(text("""
                SELECT SUM(quantity * unit_cost) / NULLIF(SUM(quantity), 0) FROM inventory_transactions
                WHERE company_id = :c AND product_id = :p AND warehouse_id = :w AND lot_id IS NULL
                  AND (CAST(:v AS uuid) IS NULL OR variant_id = CAST(:v AS uuid))
                  AND direction = 1 AND unit_cost > 0
            """), params)).scalar()
            avg = Decimal(row) if row is not None else await self.get_weighted_avg_cost(company_id, product_id, warehouse_id, variant_id)
            layers.append((None, avg.quantize(Decimal("0.0001")), untracked))
        for lot_id, cost, qty in tracked:
            if cost is None:
                avg = avg if avg is not None else await self.get_weighted_avg_cost(company_id, product_id, warehouse_id, variant_id)
                cost = avg
            layers.append((lot_id, Decimal(cost), qty))

        if skip_reserved:
            reserved = await self.reserved_by_batch(company_id, product_id, warehouse_id, exclude_allocation_id)
            if reserved:
                layers = [(lid, c, q - reserved.get(lid, Decimal("0"))) for lid, c, q in layers]
                layers = [l for l in layers if l[2] > 0]
        return layers

    async def _get_fifo_layers(self, company_id, product_id, warehouse_id, variant_id):
        """Back-compat name for the batches with stock left, oldest first."""
        return [(lid, c, q) for lid, c, q in await self.fifo_layers(company_id, product_id, warehouse_id, variant_id) if lid]

    async def issue_fifo(
        self,
        params: IssueParams,
        user_id: UUID,
        negative_stock_allowed: bool = False,
        *,
        from_lot_id: UUID | None = None,
        exclude_allocation_id: UUID | None = None,
        transaction_type: str = "stock_out",
        exact_variant: bool = False,
    ) -> list[InventoryTransaction]:
        """Takes stock out oldest batch first, one row per batch consumed, each
        at that batch's own cost (10 @ ₹100 + 5 @ ₹200 for 15, not a blend).
        Stock reserved for production lots is skipped. With from_lot_id, takes
        only from that batch (a reserved batch being issued to its lot)."""
        await self.lock_stock(params.company_id, params.product_id, params.warehouse_id)
        layers = await self.fifo_layers(
            params.company_id, params.product_id, params.warehouse_id, params.variant_id,
            exclude_allocation_id=exclude_allocation_id, exact_variant=exact_variant,
        )
        if from_lot_id:
            layers = [l for l in layers if l[0] == from_lot_id]
        available = sum((q for _, _, q in layers), Decimal("0"))
        if params.quantity > available and not negative_stock_allowed:
            on_hand = await self.get_balance(params.company_id, params.product_id, params.warehouse_id, params.variant_id)
            reason = (f"Only {available.normalize():f} available from this batch" if from_lot_id
                      else f"Only {available.normalize():f} available"
                      + (f" ({(on_hand - available).normalize():f} more is reserved for production lots)" if on_hand > available else ""))
            raise BusinessRulesError(
                "INSUFFICIENT_STOCK", reason,
                available=available, shortage=max(params.quantity - available, Decimal("0")),
            )

        remaining = params.quantity
        transactions: list[InventoryTransaction] = []

        def row(lot_id, qty, cost):
            return InventoryTransaction(
                company_id=params.company_id, transaction_type=transaction_type,
                reference_type=params.reference_type, reference_id=params.reference_id,
                material_type=params.material_type, product_id=params.product_id,
                # A stock-out names the batch's own SKU, so per-SKU balances
                # stay right when stock is issued by product.
                variant_id=params.variant_id or self.layer_variant.get(lot_id), warehouse_id=params.warehouse_id,
                lot_id=lot_id, quantity=qty, unit_id=params.unit_id,
                unit_cost=cost, total_cost=(qty * cost).quantize(Decimal("0.01")), direction=-1,
                transaction_date=params.transaction_date, notes=params.notes, created_by=user_id,
            )

        for lot_id, unit_cost, layer_qty in layers:
            if remaining <= 0:
                break
            take = min(layer_qty, remaining)
            tx = row(lot_id, take, unit_cost)
            self.db.add(tx)
            transactions.append(tx)
            remaining -= take

        if remaining > 0:   # only when negative stock is explicitly allowed
            cost = await self.get_weighted_avg_cost(
                params.company_id, params.product_id, params.warehouse_id, params.variant_id)
            tx = row(from_lot_id, remaining, cost)
            self.db.add(tx)
            transactions.append(tx)

        await self.db.flush()
        return transactions

    _BATCH_PREFIX = {"packing": "PKG", "raw_material": "RM", "finished_good": "FG"}

    async def _batch_number(self, company_id: UUID, material_type: str) -> str:
        """Next batch number: the yarn / fabric / trim sequences, else a
        prefix per kind; never one already used."""
        from app.models.inventory import InventoryLot
        from app.services.materials import MaterialsService
        exists = lambda n: self.db.execute(select(InventoryLot.id).where(
            InventoryLot.company_id == company_id, InventoryLot.lot_number == n).limit(1))
        if material_type in ("yarn", "fabric", "trim"):
            number = await MaterialsService(self.db)._next_number(company_id, material_type)
            if (await exists(number)).first() is None:
                return number
        prefix = self._BATCH_PREFIX.get(material_type, material_type[:3].upper())
        count = (await self.db.execute(select(func.count()).select_from(InventoryLot).where(
            InventoryLot.company_id == company_id, InventoryLot.lot_number.like(f"{prefix}-%")))).scalar() or 0
        while True:
            count += 1
            number = f"{prefix}-{count:05d}"
            if (await exists(number)).first() is None:
                return number

    async def create_batch(
        self, *, company_id: UUID, product_id: UUID, variant_id: UUID | None, material_type: str,
        unit_cost: Decimal, source_type: str, source_id: UUID | None, received_date: date,
        warehouse_id: UUID | None, user_id: UUID | None, **attrs,
    ):
        """Opens a batch (FIFO layer) for a receipt. Stock is booked to it by
        passing its id as lot_id on the receipt."""
        from app.models.inventory import InventoryLot
        number = await self._batch_number(company_id, material_type)
        lot = InventoryLot(
            company_id=company_id, lot_number=number, material_type=material_type,
            product_id=product_id, variant_id=variant_id, unit_cost=unit_cost,
            source_type=source_type, source_id=source_id, received_date=received_date,
            warehouse_id=warehouse_id, created_by=user_id, **attrs,
        )
        self.db.add(lot)
        await self.db.flush()
        return lot

    async def transfer(
        self,
        params: TransferParams,
        user_id: UUID,
        negative_stock_allowed: bool = False,
    ) -> tuple[InventoryTransaction, InventoryTransaction]:
        """Moves stock batch by batch, oldest first: each batch leaves one
        warehouse and arrives in the other with its own lot and cost, so FIFO
        order and valuation carry over. Returns the first out/in pair."""
        await self.lock_stock(params.company_id, params.product_id, params.from_warehouse_id)
        if params.from_warehouse_id == params.to_warehouse_id:
            raise BusinessRulesError("TRANSFER_INVALID", "Source and destination warehouse must differ")
        pairs = await self._transfer_layers(params, user_id)
        return pairs[0]

    async def is_raw_material(self, product_id: UUID) -> bool:
        kind = (await self.db.execute(select(Product.product_type).where(Product.id == product_id))).scalar_one_or_none()
        return kind is not None and kind != "finished_good"

    async def _transfer_layers(self, params: TransferParams, user_id: UUID) -> list[tuple[InventoryTransaction, InventoryTransaction]]:
        """A raw-material transfer moves batches, oldest first: each batch
        leaves one warehouse and arrives in the other with its own lot and
        cost, so FIFO order and valuation carry over."""
        layers = await self.fifo_layers(params.company_id, params.product_id, params.from_warehouse_id, params.variant_id)
        available = sum((q for _, _, q in layers), Decimal("0"))
        if params.quantity > available:
            raise BusinessRulesError(
                "TRANSFER_INVALID", f"Only {available.normalize():f} can be moved (the rest is short or reserved)")
        group_id = uuid4()
        remaining = params.quantity
        pairs = []
        for lot_id, cost, qty in layers:
            if remaining <= 0:
                break
            take = min(qty, remaining)
            remaining -= take
            common = dict(
                company_id=params.company_id, material_type=params.material_type, product_id=params.product_id,
                variant_id=params.variant_id or self.layer_variant.get(lot_id), lot_id=lot_id, quantity=take, unit_id=params.unit_id,
                unit_cost=cost, total_cost=(take * cost).quantize(Decimal("0.01")),
                transaction_date=params.transaction_date, notes=params.notes,
                transfer_group_id=group_id, created_by=user_id,
            )
            out_tx = InventoryTransaction(transaction_type="transfer_out", warehouse_id=params.from_warehouse_id, direction=-1, **common)
            in_tx = InventoryTransaction(transaction_type="transfer_in", warehouse_id=params.to_warehouse_id, direction=1, **common)
            self.db.add(out_tx)
            self.db.add(in_tx)
            pairs.append((out_tx, in_tx))
        await self.db.flush()
        return pairs

    async def adjust(self, params: AdjustParams, user_id: UUID) -> InventoryTransaction | None:
        """Unified Add/Reduce/Replace (ERP Upgrade §8) - one workflow, one
        endpoint. `quantity` means the amount to add/reduce, or the target
        balance itself for `replace`. Both directions keep FIFO intact."""
        await self.lock_stock(params.company_id, params.product_id, params.warehouse_id)
        current = await self.get_balance(
            params.company_id, params.product_id, params.warehouse_id, params.variant_id
        )
        if params.adjustment_type == "add":
            new_balance = current + params.quantity
        elif params.adjustment_type == "reduce":
            new_balance = current - params.quantity
        else:  # replace
            new_balance = params.quantity

        result = business_rules.validate_stock_adjustment(new_balance)
        if not result.valid:
            raise BusinessRulesError("NEGATIVE_BALANCE", result.reason)

        delta = new_balance - current
        if delta == Decimal("0"):
            return None
        return await self._adjust_layers(params, user_id, current, new_balance, delta)

    async def _adjust_layers(self, params: AdjustParams, user_id: UUID, current: Decimal, new_balance: Decimal, delta: Decimal):
        """Adjustments keep FIFO intact: a reduction takes the
        oldest batches at their own cost; an addition opens a new batch (at
        the cost given, else the current average) so it has its own layer."""
        material = (await self.db.execute(select(Product.product_type).where(Product.id == params.product_id))).scalar_one()
        common = dict(
            company_id=params.company_id, transaction_type="adjustment", material_type=params.material_type,
            product_id=params.product_id, variant_id=params.variant_id, warehouse_id=params.warehouse_id,
            unit_id=params.unit_id, transaction_date=params.transaction_date, notes=params.reason,
            adjustment_type=params.adjustment_type, created_by=user_id,
        )
        if delta > 0:
            cost = params.unit_cost or await self.get_weighted_avg_cost(
                params.company_id, params.product_id, params.warehouse_id, params.variant_id)
            lot = await self.create_batch(
                company_id=params.company_id, product_id=params.product_id, variant_id=params.variant_id,
                material_type=material, unit_cost=cost, source_type="adjustment", source_id=None,
                received_date=params.transaction_date, warehouse_id=params.warehouse_id, user_id=user_id,
                notes=params.reason,
            )
            tx = InventoryTransaction(lot_id=lot.id, quantity=delta, unit_cost=cost, total_cost=(delta * cost).quantize(Decimal("0.01")),
                                      direction=1, previous_balance=current, new_balance=new_balance, **common)
            self.db.add(tx)
            await self.db.flush()
            return tx
        txs = await self.issue_fifo(IssueParams(
            company_id=params.company_id, product_id=params.product_id, variant_id=params.variant_id,
            warehouse_id=params.warehouse_id, quantity=-delta, unit_id=params.unit_id, unit_cost=Decimal("0"),
            material_type=params.material_type, transaction_date=params.transaction_date,
            reference_type="adjustment", notes=params.reason,
        ), user_id, transaction_type="adjustment")
        for t in txs:
            t.adjustment_type = params.adjustment_type
        txs[0].previous_balance, txs[-1].new_balance = current, new_balance
        await self.db.flush()
        return txs[0]

    async def list_transactions(
        self,
        company_id: UUID,
        product_id: UUID | None = None,
        warehouse_id: UUID | None = None,
        transaction_type: str | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        page: int = 1,
        page_size: int = 50,
        search: str | None = None,
    ) -> tuple[list, int]:
        """Returns (InventoryTransaction, product_name, sku, warehouse_name,
        created_by_name, unit_name) tuples, newest first, and the total.
        `search` matches product name / code, variant SKU and notes."""
        from app.models.master import Unit
        from app.utils.search import like_contains

        conds = [InventoryTransaction.company_id == company_id]
        if product_id:
            conds.append(InventoryTransaction.product_id == product_id)
        if warehouse_id:
            conds.append(InventoryTransaction.warehouse_id == warehouse_id)
        if transaction_type:
            conds.append(InventoryTransaction.transaction_type == transaction_type)
        if from_date:
            conds.append(InventoryTransaction.transaction_date >= from_date)
        if to_date:
            conds.append(InventoryTransaction.transaction_date <= to_date)
        if search and search.strip():
            pat = like_contains(search.strip())
            conds.append(
                Product.name.ilike(pat, escape="\\") | Product.code.ilike(pat, escape="\\")
                | ProductVariant.sku.ilike(pat, escape="\\") | InventoryTransaction.notes.ilike(pat, escape="\\")
            )

        def joined(cols):
            return (
                select(*cols)
                .select_from(InventoryTransaction)
                .join(Product, Product.id == InventoryTransaction.product_id)
                .outerjoin(ProductVariant, ProductVariant.id == InventoryTransaction.variant_id)
                .join(Warehouse, Warehouse.id == InventoryTransaction.warehouse_id)
                .where(*conds)
            )

        total = (await self.db.execute(joined([func.count()]))).scalar() or 0
        q = (
            joined([InventoryTransaction, Product.name, ProductVariant.sku, Warehouse.name, User.full_name, Unit.abbreviation])
            .outerjoin(User, User.id == InventoryTransaction.created_by)
            .outerjoin(Unit, Unit.id == InventoryTransaction.unit_id)
            .order_by(InventoryTransaction.transaction_date.desc(), InventoryTransaction.created_at.desc(),
                      InventoryTransaction.id)
            .offset((page - 1) * page_size).limit(page_size)
        )
        rows = (await self.db.execute(q)).all()
        return rows, total

    async def get_stock_balance(
        self,
        company_id: UUID,
        product_id: UUID | None = None,
        category_id: UUID | None = None,
        warehouse_id: UUID | None = None,
        customer_id: UUID | None = None,
        status: str = "all",
    ) -> list[dict]:
        having = {
            "in_stock": "HAVING SUM(it.quantity * it.direction) > 0",
            "out_of_stock": "HAVING SUM(it.quantity * it.direction) <= 0",
        }.get(status, "")
        result = await self.db.execute(
            text(f"""
                SELECT
                    p.id::text   AS product_id,
                    p.name       AS product_name,
                    p.product_type,
                    p.category_id::text AS category_id,
                    c.name       AS category_name,
                    it.variant_id::text AS variant_id,
                    v.sku        AS sku,
                    w.id::text   AS warehouse_id,
                    w.name       AS warehouse_name,
                    u.abbreviation     AS unit_symbol,
                    SUM(it.quantity * it.direction) AS balance,
                    SUM(it.quantity * it.direction * it.unit_cost) AS stock_value
                FROM inventory_transactions it
                JOIN products   p ON p.id = it.product_id
                JOIN warehouses w ON w.id = it.warehouse_id
                JOIN units      u ON u.id = it.unit_id
                LEFT JOIN categories        c ON c.id = p.category_id
                LEFT JOIN product_variants  v ON v.id = it.variant_id
                WHERE it.company_id = :cid
                  AND (CAST(:product_id AS UUID) IS NULL OR p.id = CAST(:product_id AS UUID))
                  AND (CAST(:category_id AS UUID) IS NULL OR p.category_id = CAST(:category_id AS UUID))
                  AND (CAST(:warehouse_id AS UUID) IS NULL OR w.id = CAST(:warehouse_id AS UUID))
                  AND (
                    CAST(:customer_id AS UUID) IS NULL OR EXISTS (
                        SELECT 1 FROM sales_order_items soi
                        JOIN sales_orders so ON so.id = soi.sales_order_id
                        WHERE so.customer_id = CAST(:customer_id AS UUID)
                          AND so.status != 'cancelled'
                          AND soi.product_id = p.id
                    )
                  )
                GROUP BY p.id, p.name, p.product_type, p.category_id, c.name,
                         it.variant_id, v.sku, w.id, w.name, u.abbreviation
                {having}
                ORDER BY w.name, p.name
            """),
            {
                "cid": str(company_id),
                "product_id": str(product_id) if product_id else None,
                "category_id": str(category_id) if category_id else None,
                "warehouse_id": str(warehouse_id) if warehouse_id else None,
                "customer_id": str(customer_id) if customer_id else None,
            },
        )
        return [dict(row._mapping) for row in result]

    async def correct_transaction_date(
        self, tx_id: UUID, corrected_date: date, company_id: UUID, user_id: UUID,
    ) -> InventoryTransaction | None:
        """Manual inventory-ageing date correction (Phase 10). Never
        overwrites `transaction_date` itself — stores the override
        separately with who/when, so ageing can use it while the original
        transaction record stays an unaltered audit trail."""
        result = await self.db.execute(
            select(InventoryTransaction).where(
                InventoryTransaction.id == tx_id, InventoryTransaction.company_id == company_id,
            )
        )
        tx = result.scalar_one_or_none()
        if not tx:
            return None
        tx.corrected_date = corrected_date
        tx.date_corrected_by = user_id
        tx.date_corrected_at = datetime.now(timezone.utc)
        await self.db.flush()
        return tx

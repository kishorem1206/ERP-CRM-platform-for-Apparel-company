"""SalesService: customers, quotations, sales orders, deliveries, invoices."""
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import cast, func, Numeric, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.utils.search import like_contains
from app.domain.business_rules import business_rules, BusinessRulesError
from app.models.sales import (
    Customer, CustomerAddress, CustomerContact, CustomerDetail,
    Delivery, DeliveryItem, Invoice,
    Quotation, QuotationItem,
    SalesOrder, SalesOrderItem,
    SalesReturn, SalesReturnItem,
)
from app.schemas.inventory import IssueParams, ReceiveParams
from app.schemas.sales import (
    CustomerCreate, CustomerUpdate,
    DeliveryCreate,
    InvoiceCreate,
    QuotationCreate, QuotationUpdate,
    SalesOrderCreate, SalesOrderUpdate, SOItemCreate,
    SalesReturnCreate,
)
from app.services.inventory import InventoryService


class QuantityValidationError(ValueError):
    """Raised when a Sales Return would credit more than was ever
    delivered on the referenced DeliveryItem line (Phase 10's "prevent the
    same remainder from being returned or credited twice")."""


def _item_amounts(
    unit_price: Decimal,
    quantity: Decimal,
    discount_pct: Decimal,
    gst_rate: Decimal,
    intrastate: bool,
) -> dict:
    gross = (unit_price * quantity).quantize(Decimal("0.01"))
    discount_amount = (gross * discount_pct / 100).quantize(Decimal("0.01"))
    taxable = (gross - discount_amount).quantize(Decimal("0.01"))
    half = (gst_rate / 2).quantize(Decimal("0.01"))

    if intrastate:
        cgst = (taxable * half / 100).quantize(Decimal("0.01"))
        sgst = cgst
        igst = Decimal("0")
    else:
        cgst = sgst = Decimal("0")
        igst = (taxable * gst_rate / 100).quantize(Decimal("0.01"))

    return {
        "discount_amount": discount_amount,
        "taxable_amount": taxable,
        "cgst_amount": cgst,
        "sgst_amount": sgst,
        "igst_amount": igst,
        "total_amount": (taxable + cgst + sgst + igst).quantize(Decimal("0.01")),
    }


_NUMBER_COLUMNS = {
    "quotation_number", "order_number", "delivery_number", "return_number", "invoice_number",
    "payment_number", "credit_note_number", "debit_note_number",
}


async def _next_seq(db: AsyncSession, prefix: str, company_id: UUID, model_cls) -> str:
    """Next number after the highest one used (or the count, if higher), so a
    deleted record never makes a number come round again and hit the unique
    index."""
    number_field = next(c for c in model_cls.__table__.columns if c.name in _NUMBER_COLUMNS)
    count = (await db.execute(select(func.count()).where(model_cls.company_id == company_id))).scalar() or 0
    highest = (await db.execute(
        select(func.max(cast(func.substring(number_field, f"^{prefix}([0-9]+)$"), Numeric)))
        .where(model_cls.company_id == company_id)
    )).scalar() or 0
    return f"{prefix}{max(count, int(highest)) + 1:05d}"


class SalesService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.inv = InventoryService(db)

    # ── Customers ──────────────────────────────────────────────────────────

    async def list_customers(
        self, company_id: UUID, active_only: bool = True,
        search: str | None = None, page: int = 1, page_size: int = 50,
    ) -> tuple[list[Customer], int]:
        q = (
            select(Customer)
            .where(Customer.company_id == company_id, Customer.deleted_at.is_(None))
            .options(selectinload(Customer.addresses), selectinload(Customer.contacts))
        )
        if active_only:
            q = q.where(Customer.is_active.is_(True))
        if search:
            pat = like_contains(search.strip())   # % and _ taken literally
            q = q.where(Customer.legal_name.ilike(pat, escape="\\") | Customer.code.ilike(pat, escape="\\"))

        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(Customer.code).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_customer(self, cid: UUID, company_id: UUID) -> Customer | None:
        result = await self.db.execute(
            select(Customer)
            .where(Customer.id == cid, Customer.company_id == company_id, Customer.deleted_at.is_(None))
            .options(
                selectinload(Customer.addresses),
                selectinload(Customer.contacts),
                selectinload(Customer.details),
            )
        )
        return result.scalar_one_or_none()

    async def create_customer(self, body: CustomerCreate, company_id: UUID, user_id: UUID) -> Customer:
        now = datetime.now(timezone.utc)
        exclude = {"addresses", "contacts", "details"}
        c = Customer(
            **{k: v for k, v in body.model_dump(exclude=exclude).items()},
            company_id=company_id,
            created_by=user_id,
            created_at=now,
            updated_at=now,
        )
        self.db.add(c)
        await self.db.flush()
        for a in body.addresses:
            self.db.add(CustomerAddress(customer_id=c.id, **a.model_dump()))
        for ct in body.contacts:
            self.db.add(CustomerContact(customer_id=c.id, created_at=now, updated_at=now, **ct.model_dump()))
        for d in body.details:
            self.db.add(CustomerDetail(customer_id=c.id, created_at=now, updated_at=now, **d.model_dump()))
        await self.db.flush()
        result = await self.db.execute(
            select(Customer).where(Customer.id == c.id)
            .options(
                selectinload(Customer.addresses),
                selectinload(Customer.contacts),
                selectinload(Customer.details),
            )
        )
        return result.scalar_one()

    async def update_customer(self, cid: UUID, body: CustomerUpdate, company_id: UUID) -> Customer | None:
        c = await self.get_customer(cid, company_id)
        if not c:
            return None
        now = datetime.now(timezone.utc)
        scalar_fields = body.model_dump(exclude_unset=True, exclude={"addresses", "contacts", "details"})
        for f, v in scalar_fields.items():
            setattr(c, f, v)
        c.updated_at = now
        if body.addresses is not None:
            for addr in c.addresses:
                await self.db.delete(addr)
            for a in body.addresses:
                self.db.add(CustomerAddress(customer_id=c.id, **a.model_dump()))
        if body.contacts is not None:
            for ct in c.contacts:
                await self.db.delete(ct)
            for ct in body.contacts:
                self.db.add(CustomerContact(customer_id=c.id, created_at=now, updated_at=now, **ct.model_dump()))
        if body.details is not None:
            for d in c.details:
                await self.db.delete(d)
            for d in body.details:
                self.db.add(CustomerDetail(customer_id=c.id, created_at=now, updated_at=now, **d.model_dump()))
        await self.db.flush()
        result = await self.db.execute(
            select(Customer).where(Customer.id == c.id)
            .options(
                selectinload(Customer.addresses),
                selectinload(Customer.contacts),
                selectinload(Customer.details),
            )
        )
        return result.scalar_one()

    # ── Quotations ─────────────────────────────────────────────────────────

    async def list_quotations(
        self, company_id: UUID, status: str | None = None,
        customer_id: UUID | None = None, page: int = 1, page_size: int = 50,
    ) -> tuple[list[Quotation], int]:
        q = (
            select(Quotation)
            .where(Quotation.company_id == company_id)
            .options(selectinload(Quotation.customer), selectinload(Quotation.items))
        )
        if status:
            q = q.where(Quotation.status == status)
        if customer_id:
            q = q.where(Quotation.customer_id == customer_id)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(Quotation.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_quotation(self, qid: UUID, company_id: UUID) -> Quotation | None:
        result = await self.db.execute(
            select(Quotation)
            .where(Quotation.id == qid, Quotation.company_id == company_id)
            .options(selectinload(Quotation.customer), selectinload(Quotation.items))
        )
        return result.scalar_one_or_none()

    async def create_quotation(self, body: QuotationCreate, company_id: UUID, user_id: UUID) -> Quotation:
        now = datetime.now(timezone.utc)
        number = await _next_seq(self.db, "QT", company_id, Quotation)
        q = Quotation(
            company_id=company_id, quotation_number=number, customer_id=body.customer_id,
            quotation_date=body.quotation_date, valid_until=body.valid_until,
            notes=body.notes, terms=body.terms, created_by=user_id, created_at=now, updated_at=now,
        )
        self.db.add(q)
        await self.db.flush()

        totals = {"subtotal": Decimal("0"), "discount_amount": Decimal("0"),
                  "taxable_amount": Decimal("0"), "cgst_amount": Decimal("0"),
                  "sgst_amount": Decimal("0"), "igst_amount": Decimal("0"), "total_amount": Decimal("0")}

        for i, item_data in enumerate(body.items):
            amounts = _item_amounts(item_data.unit_price, item_data.quantity,
                                    item_data.discount_pct, item_data.gst_rate, body.intrastate)
            self.db.add(QuotationItem(
                quotation_id=q.id, product_id=item_data.product_id, variant_id=item_data.variant_id,
                description=item_data.description, quantity=item_data.quantity, unit_id=item_data.unit_id,
                unit_price=item_data.unit_price, discount_pct=item_data.discount_pct,
                gst_rate=item_data.gst_rate, hsn_code=item_data.hsn_code,
                sort_order=item_data.sort_order or i, **amounts,
            ))
            gross = (item_data.unit_price * item_data.quantity).quantize(Decimal("0.01"))
            totals["subtotal"] += gross
            for k in ("discount_amount", "taxable_amount", "cgst_amount", "sgst_amount", "igst_amount", "total_amount"):
                totals[k] += amounts[k]

        for k, v in totals.items():
            setattr(q, k, v)
        await self.db.flush()

        result = await self.db.execute(
            select(Quotation).where(Quotation.id == q.id)
            .options(selectinload(Quotation.customer), selectinload(Quotation.items))
        )
        return result.scalar_one()

    async def update_quotation(self, qid: UUID, body: QuotationUpdate, company_id: UUID) -> Quotation | None:
        q = await self.get_quotation(qid, company_id)
        if not q or q.status not in ("draft", "sent"):
            return None
        changes = body.model_dump(exclude_unset=True)
        if changes.get("valid_until") and changes["valid_until"] < q.quotation_date:
            raise BusinessRulesError("BAD_DATE", "Valid until can't be before the quotation date")
        for f, v in changes.items():
            setattr(q, f, v)
        q.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return q

    async def send_quotation(self, qid: UUID, company_id: UUID) -> Quotation | None:
        q = await self.get_quotation(qid, company_id)
        if not q or q.status != "draft":
            return None
        q.status = "sent"
        q.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return q

    async def approve_quotation(self, qid: UUID, company_id: UUID, user_id: UUID) -> Quotation | None:
        q = await self.get_quotation(qid, company_id)
        if not q or q.status not in ("draft", "sent"):
            return None
        q.status = "approved"
        q.approved_by = user_id
        q.approved_at = datetime.now(timezone.utc)
        q.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return q

    async def reject_quotation(self, qid: UUID, company_id: UUID) -> Quotation | None:
        q = await self.get_quotation(qid, company_id)
        if not q or q.status not in ("draft", "sent", "approved"):
            return None
        q.status = "rejected"
        q.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return q

    async def convert_quotation_to_so(
        self, qid: UUID, company_id: UUID, user_id: UUID, order_date: date,
        expected_delivery: date | None, intrastate: bool | None,
    ) -> SalesOrder | None:
        q = await self.get_quotation(qid, company_id)
        if not q or q.status not in ("draft", "sent", "approved"):
            return None
        if not q.items:
            raise BusinessRulesError("NO_LINES", "This quotation has no lines to order")
        if order_date < q.quotation_date:
            raise BusinessRulesError("BAD_DATE", "The order date can't be before the quotation date")
        # A quotation doesn't store its tax type; IGST on it means it was interstate.
        if intrastate is None:
            intrastate = not (q.igst_amount or Decimal("0")) > 0

        lines = []
        for n, i in enumerate(sorted(q.items, key=lambda x: x.sort_order or 0), 1):
            try:
                lines.append(SOItemCreate(
                    product_id=i.product_id, variant_id=i.variant_id,
                    quantity=i.quantity, unit_id=i.unit_id,
                    unit_price=i.unit_price, discount_pct=i.discount_pct or Decimal("0"),
                    gst_rate=i.gst_rate or Decimal("0"), hsn_code=i.hsn_code,
                ))
            except ValidationError as e:
                err = e.errors()[0]
                field = str(err["loc"][0]).replace("_", " ") if err.get("loc") else "a value"
                raise BusinessRulesError(
                    "BAD_LINE", f"Line {n} of this quotation can't go on an order ({field}: {err['msg']}). Fix the quotation first.",
                ) from None
        so = await self.create_sales_order(
            SalesOrderCreate(
                customer_id=q.customer_id, quotation_id=q.id,
                order_date=order_date, expected_delivery=expected_delivery,
                notes=q.notes, intrastate=intrastate, items=lines,
            ),
            company_id, user_id, intrastate=intrastate,
        )
        q.status = "converted"
        q.converted_order_id = so.id
        q.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return so

    # ── Sales Orders ───────────────────────────────────────────────────────

    async def list_sales_orders(
        self, company_id: UUID, status: str | None = None,
        customer_id: UUID | None = None, page: int = 1, page_size: int = 50,
    ) -> tuple[list[SalesOrder], int]:
        q = (
            select(SalesOrder)
            .where(SalesOrder.company_id == company_id)
            .options(selectinload(SalesOrder.customer), selectinload(SalesOrder.items))
        )
        if status:
            q = q.where(SalesOrder.status == status)
        if customer_id:
            q = q.where(SalesOrder.customer_id == customer_id)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(SalesOrder.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_sales_order(self, so_id: UUID, company_id: UUID) -> SalesOrder | None:
        result = await self.db.execute(
            select(SalesOrder)
            .where(SalesOrder.id == so_id, SalesOrder.company_id == company_id)
            .options(selectinload(SalesOrder.customer), selectinload(SalesOrder.items))
        )
        return result.scalar_one_or_none()

    async def get_committed_quantity(
        self, company_id: UUID, product_id: UUID, variant_id: UUID | None = None,
    ) -> Decimal:
        """Outstanding (undelivered) quantity committed across all open Sales
        Orders for a product/variant - ERP Upgrade §2's 'already committed to
        other orders'. Cancelled orders are excluded; delivered_qty is kept
        current by create_delivery(), so this is a live aggregate, not a
        separate reservation ledger."""
        result = await self.db.execute(
            text("""
                SELECT COALESCE(SUM(GREATEST(soi.quantity - soi.delivered_qty, 0)), 0)
                FROM sales_order_items soi
                JOIN sales_orders so ON so.id = soi.sales_order_id
                WHERE so.company_id = :company_id
                  AND so.status != 'cancelled'
                  AND soi.product_id = :product_id
                  AND (CAST(:variant_id AS UUID) IS NULL OR soi.variant_id = CAST(:variant_id AS UUID))
            """),
            {
                "company_id": str(company_id),
                "product_id": str(product_id),
                "variant_id": str(variant_id) if variant_id else None,
            },
        )
        return Decimal(result.scalar() or 0)

    async def create_sales_order(
        self, body: SalesOrderCreate, company_id: UUID, user_id: UUID, intrastate: bool = True,
    ) -> SalesOrder:
        now = datetime.now(timezone.utc)

        # ERP Upgrade §5: validate against the customer PO's quantity
        # tolerance BEFORE creating any row, so a rejected order leaves no
        # partial state. Only runs when a PO quantity was actually given -
        # a Sales Order "may" reference a PO, it isn't required to.
        if body.customer_po_quantity:
            total_qty = sum(item.quantity for item in body.items)
            result = business_rules.validate_po_quantity(
                body.customer_po_quantity, total_qty, body.po_tolerance_pct or Decimal("5"),
            )
            if not result.valid:
                raise BusinessRulesError("PO_QUANTITY_TOLERANCE", result.reason)

        number = await _next_seq(self.db, "SO", company_id, SalesOrder)
        so = SalesOrder(
            company_id=company_id, order_number=number, customer_id=body.customer_id,
            quotation_id=body.quotation_id, order_date=body.order_date,
            expected_delivery=body.expected_delivery, notes=body.notes,
            customer_po_number=body.customer_po_number, customer_po_quantity=body.customer_po_quantity,
            po_tolerance_pct=body.po_tolerance_pct,
            created_by=user_id, created_at=now, updated_at=now,
        )
        self.db.add(so)
        await self.db.flush()

        totals = {k: Decimal("0") for k in ("subtotal", "discount_amount", "taxable_amount",
                                              "cgst_amount", "sgst_amount", "igst_amount", "total_amount")}
        use_intrastate = getattr(body, "intrastate", intrastate)

        for item_data in body.items:
            amounts = _item_amounts(item_data.unit_price, item_data.quantity,
                                    item_data.discount_pct, item_data.gst_rate, use_intrastate)
            self.db.add(SalesOrderItem(
                sales_order_id=so.id, product_id=item_data.product_id,
                variant_id=item_data.variant_id, quantity=item_data.quantity,
                unit_id=item_data.unit_id, unit_price=item_data.unit_price,
                discount_pct=item_data.discount_pct, gst_rate=item_data.gst_rate,
                hsn_code=item_data.hsn_code, **amounts,
            ))
            totals["subtotal"] += (item_data.unit_price * item_data.quantity).quantize(Decimal("0.01"))
            for k in ("discount_amount", "taxable_amount", "cgst_amount", "sgst_amount", "igst_amount", "total_amount"):
                totals[k] += amounts[k]

        for k, v in totals.items():
            setattr(so, k, v)
        await self.db.flush()

        result = await self.db.execute(
            select(SalesOrder).where(SalesOrder.id == so.id)
            .options(selectinload(SalesOrder.customer), selectinload(SalesOrder.items))
        )
        return result.scalar_one()

    async def update_sales_order(self, so_id: UUID, body: SalesOrderUpdate, company_id: UUID) -> SalesOrder | None:
        """Expected delivery, notes and the buyer's PO number; not once the order is closed."""
        so = await self.get_sales_order(so_id, company_id)
        if not so or so.status in ("completed", "cancelled"):
            return None
        changes = body.model_dump(exclude_unset=True)
        if changes.get("expected_delivery") and changes["expected_delivery"] < so.order_date:
            raise BusinessRulesError("BAD_DATE", "Expected delivery can't be before the order date")
        for f, v in changes.items():
            setattr(so, f, v)
        so.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return so

    async def cancel_sales_order(self, so_id: UUID, company_id: UUID) -> SalesOrder | None:
        so = await self.get_sales_order(so_id, company_id)
        if not so or so.status not in ("confirmed", "processing"):
            return None
        so.status = "cancelled"
        so.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return so

    # ── Deliveries ─────────────────────────────────────────────────────────

    async def list_deliveries(
        self, company_id: UUID, status: str | None = None,
        sales_order_id: UUID | None = None, page: int = 1, page_size: int = 50,
    ) -> tuple[list[Delivery], int]:
        q = (
            select(Delivery)
            .where(Delivery.company_id == company_id)
            .options(selectinload(Delivery.customer), selectinload(Delivery.items), selectinload(Delivery.sales_order))
        )
        if status:
            q = q.where(Delivery.status == status)
        if sales_order_id:
            q = q.where(Delivery.sales_order_id == sales_order_id)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(Delivery.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_delivery(self, did: UUID, company_id: UUID) -> Delivery | None:
        result = await self.db.execute(
            select(Delivery)
            .where(Delivery.id == did, Delivery.company_id == company_id)
            .options(
                selectinload(Delivery.customer).selectinload(Customer.addresses),
                selectinload(Delivery.items),
                selectinload(Delivery.sales_order),
            )
        )
        return result.scalar_one_or_none()

    async def list_sales_returns_for_delivery(self, delivery_id: UUID, company_id: UUID) -> list[SalesReturn]:
        result = await self.db.execute(
            select(SalesReturn)
            .where(SalesReturn.delivery_id == delivery_id, SalesReturn.company_id == company_id)
            .options(selectinload(SalesReturn.items))
        )
        return result.scalars().all()

    async def create_delivery(self, body: DeliveryCreate, company_id: UUID, user_id: UUID) -> Delivery:
        now = datetime.now(timezone.utc)
        so = (await self.db.execute(
            select(SalesOrder).where(SalesOrder.id == body.sales_order_id, SalesOrder.company_id == company_id)
            .options(selectinload(SalesOrder.items))
        )).scalar_one_or_none()
        if not so:
            raise LookupError("Sales order not found")

        # Check everything before any stock moves: an open order, a date on or
        # after it, and lines that are this order's, for its product, within
        # what is still to be delivered.
        if so.status not in ("confirmed", "processing", "partial"):
            raise BusinessRulesError(
                "ORDER_CLOSED", f"Sales order {so.order_number} is {so.status}, so nothing more can be delivered on it.")
        if body.delivery_date < so.order_date:
            raise BusinessRulesError("BAD_DATE", "The delivery date can't be before the order date")
        lines = {i.id: i for i in so.items}
        asked: dict[UUID, Decimal] = {}
        for n, item in enumerate(body.items, 1):
            sol = lines.get(item.so_item_id)
            if sol is None:
                raise BusinessRulesError("BAD_LINE", f"Line {n} isn't a line of sales order {so.order_number}")
            if item.product_id != sol.product_id or (item.variant_id and item.variant_id != sol.variant_id):
                raise BusinessRulesError("BAD_LINE", f"Line {n}: the product doesn't match the order line")
            asked[sol.id] = asked.get(sol.id, Decimal("0")) + item.quantity
        for n, (sol_id, qty) in enumerate(asked.items(), 1):
            sol = lines[sol_id]
            pending = max(sol.quantity - sol.delivered_qty, Decimal("0"))
            if qty > pending:
                raise BusinessRulesError(
                    "OVER_DELIVERY",
                    f"Only {pending.normalize():f} of that order line is left to deliver, but {qty.normalize():f} was entered.")

        number = await _next_seq(self.db, "DC", company_id, Delivery)
        d = Delivery(
            company_id=company_id, delivery_number=number, sales_order_id=body.sales_order_id,
            customer_id=so.customer_id, warehouse_id=body.warehouse_id,
            delivery_date=body.delivery_date, purpose=body.purpose, transporter=body.transporter,
            lr_number=body.lr_number, vehicle_number=body.vehicle_number,
            notes=body.notes, status="dispatched", dispatched_at=now,
            carton_count=body.carton_count, package_count=body.package_count,
            packing_marks=body.packing_marks, gross_weight=body.gross_weight,
            net_weight=body.net_weight,
            created_by=user_id, created_at=now, updated_at=now,
        )
        self.db.add(d)
        await self.db.flush()

        for item_data in body.items:
            sol = lines[item_data.so_item_id]
            # The order line decides what leaves: its product, its SKU
            # (variant) and its unit. Value the stock at its real cost, oldest
            # batch first (FIFO), never at the selling price.
            inv_txns, _cost = await self.inv.issue_costed(
                IssueParams(
                    company_id=company_id, product_id=sol.product_id,
                    variant_id=sol.variant_id, warehouse_id=body.warehouse_id,
                    lot_id=item_data.lot_id,
                    quantity=item_data.quantity, unit_id=sol.unit_id,
                    unit_cost=Decimal("0"), material_type="finished_good",
                    transaction_date=body.delivery_date, reference_type="delivery",
                    reference_id=d.id, notes=f"DC {number}",
                ),
                user_id=user_id,
            )
            inv_txn = inv_txns[0]
            await self.db.flush()

            price = item_data.unit_price if item_data.unit_price is not None else sol.unit_price
            self.db.add(DeliveryItem(
                delivery_id=d.id, so_item_id=sol.id,
                product_id=sol.product_id, variant_id=sol.variant_id,
                lot_id=inv_txn.lot_id,
                quantity=item_data.quantity, unit_id=sol.unit_id,
                unit_price=price,
                total_amount=(price * item_data.quantity).quantize(Decimal("0.01")),
                inv_transaction_id=inv_txn.id,
                returnable=item_data.returnable, weight_kg=item_data.weight_kg,
            ))
            sol.delivered_qty += item_data.quantity

        await self.db.flush()
        fully = all(i.delivered_qty >= i.quantity for i in so.items)
        so.status = "completed" if fully else "partial"
        so.updated_at = now
        await self.db.flush()

        result = await self.db.execute(
            select(Delivery).where(Delivery.id == d.id)
            .options(selectinload(Delivery.customer), selectinload(Delivery.items), selectinload(Delivery.sales_order))
        )
        return result.scalar_one()

    # ── Sales Returns ────────────────────────────────────────────────────────
    # Customer returning finished goods — distinct from the raw-material MIS
    # return (production -> warehouse). Double-credit protection mirrors the
    # MIS-return pattern: rather than a single running counter, each new
    # return's quantity is checked against SUM(prior returns) for the same
    # delivery_item_id, so the same remainder can never be returned twice.

    async def list_sales_returns(
        self, company_id: UUID, customer_id: UUID | None = None,
        page: int = 1, page_size: int = 50,
    ) -> tuple[list[SalesReturn], int]:
        q = (
            select(SalesReturn)
            .where(SalesReturn.company_id == company_id)
            .options(selectinload(SalesReturn.customer), selectinload(SalesReturn.items), selectinload(SalesReturn.delivery))
        )
        if customer_id:
            q = q.where(SalesReturn.customer_id == customer_id)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(SalesReturn.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_sales_return(self, rid: UUID, company_id: UUID) -> SalesReturn | None:
        result = await self.db.execute(
            select(SalesReturn)
            .where(SalesReturn.id == rid, SalesReturn.company_id == company_id)
            .options(selectinload(SalesReturn.customer), selectinload(SalesReturn.items), selectinload(SalesReturn.delivery))
        )
        return result.scalar_one_or_none()

    async def _delivered_cost(self, delivery_item_id) -> Decimal | None:
        """Cost per unit a delivery line actually left stock at (its FIFO rows)."""
        item = (await self.db.execute(select(DeliveryItem).where(DeliveryItem.id == delivery_item_id))).scalar_one_or_none()
        if item is None:
            return None
        row = (await self.db.execute(text("""
            SELECT SUM(total_cost) / NULLIF(SUM(quantity), 0) FROM inventory_transactions
            WHERE reference_type = 'delivery' AND reference_id = :d AND product_id = :p AND direction = -1
              AND (CAST(:v AS uuid) IS NULL OR variant_id = CAST(:v AS uuid))
        """), {"d": str(item.delivery_id), "p": str(item.product_id), "v": str(item.variant_id) if item.variant_id else None})).scalar()
        return Decimal(row).quantize(Decimal("0.0001")) if row is not None else None

    async def create_sales_return(
        self, body: SalesReturnCreate, company_id: UUID, user_id: UUID,
    ) -> SalesReturn:
        """Take goods back. Against a challan, every line is one of that
        challan's lines: its product, SKU and unit come from the challan line,
        and no more than is left on it (delivered less earlier returns) can
        come back. Everything is checked before any stock moves."""
        now = datetime.now(timezone.utc)
        ZERO = Decimal("0")

        delivery: Delivery | None = None
        if body.delivery_id:
            # Locked so two returns at once can't both take the last pieces.
            delivery = (await self.db.execute(
                select(Delivery).where(Delivery.id == body.delivery_id, Delivery.company_id == company_id)
                .options(selectinload(Delivery.items)).with_for_update()
            )).scalar_one_or_none()
            if delivery is None:
                raise LookupError("Delivery challan not found")
            if body.customer_id and body.customer_id != delivery.customer_id:
                raise BusinessRulesError(
                    "WRONG_CUSTOMER", f"The customer isn't the one on challan {delivery.delivery_number}.")
            if body.return_date < delivery.delivery_date:
                raise BusinessRulesError("BAD_DATE", "The return date can't be before the challan date.")
        customer_id = delivery.customer_id if delivery else body.customer_id

        lines = {i.id: i for i in delivery.items} if delivery else {}
        asked: dict[UUID, Decimal] = {}
        plan = []  # (item_data, delivery_item, product_id, variant_id, unit_id)
        for n, it in enumerate(body.items, 1):
            if delivery is None:
                if it.delivery_item_id:
                    raise BusinessRulesError(
                        "BAD_LINE", f"Line {n} is a challan line; choose that challan for this return.")
                plan.append((it, None, it.product_id, it.variant_id, it.unit_id))
                continue
            di = lines.get(it.delivery_item_id) if it.delivery_item_id else None
            if di is None:
                raise BusinessRulesError(
                    "BAD_LINE", f"Line {n} isn't a line of challan {delivery.delivery_number}.")
            if (it.product_id and it.product_id != di.product_id) or (it.variant_id and it.variant_id != di.variant_id) \
                    or (it.unit_id and it.unit_id != di.unit_id):
                raise BusinessRulesError("BAD_LINE", f"Line {n}: the product doesn't match the challan line.")
            if not di.returnable:
                raise BusinessRulesError("NOT_RETURNABLE", f"Line {n}: that challan line is marked non-returnable.")
            asked[di.id] = asked.get(di.id, ZERO) + it.quantity
            plan.append((it, di, di.product_id, di.variant_id, di.unit_id))

        if asked:
            done = dict((await self.db.execute(
                select(SalesReturnItem.delivery_item_id, func.coalesce(func.sum(SalesReturnItem.quantity), 0))
                .where(SalesReturnItem.delivery_item_id.in_(asked.keys()))
                .group_by(SalesReturnItem.delivery_item_id)
            )).all())
            for di_id, qty in asked.items():
                di = lines[di_id]
                left = max(di.quantity - Decimal(done.get(di_id, 0)), ZERO)
                if qty > left:
                    raise QuantityValidationError(
                        f"Only {left.normalize():f} of that challan line is left to return "
                        f"(delivered {di.quantity.normalize():f}, already returned "
                        f"{Decimal(done.get(di_id, 0)).normalize():f}), but {qty.normalize():f} was entered.")

        for n, (it, di, *_rest) in enumerate(plan, 1):
            restocks = it.disposition in ("usable_stock", "resale_stock")
            if restocks and not (it.warehouse_id or delivery):
                raise BusinessRulesError(
                    "NO_WAREHOUSE", f"Line {n}: choose the warehouse the goods go back to.")

        number = await _next_seq(self.db, "SR", company_id, SalesReturn)
        r = SalesReturn(
            company_id=company_id, return_number=number, delivery_id=body.delivery_id,
            customer_id=customer_id, return_date=body.return_date, reason=body.reason,
            notes=body.notes, status="completed",
            created_by=user_id, created_at=now, updated_at=now,
        )
        self.db.add(r)
        await self.db.flush()

        for it, di, product_id, variant_id, unit_id in plan:
            restocks = it.disposition in ("usable_stock", "resale_stock")
            warehouse_id = it.warehouse_id or (delivery.warehouse_id if delivery else None)
            if restocks:
                # Back at the cost it left at (the delivery's FIFO cost), else
                # the current average for returns not tied to a delivery.
                unit_cost = await self._delivered_cost(di.id) if di else None
                if unit_cost is None:
                    unit_cost = await self.inv.get_weighted_avg_cost(company_id, product_id, warehouse_id, variant_id)
            else:
                # Scrap/wastage carries no inventory value - tracked for
                # record-keeping only, never inflates sellable stock value.
                unit_cost = ZERO
            total_cost = (unit_cost * it.quantity).quantize(Decimal("0.01"))

            inv_txn_id = None
            if restocks:
                inv_txn = await self.inv.receive(
                    ReceiveParams(
                        company_id=company_id, product_id=product_id,
                        variant_id=variant_id, warehouse_id=warehouse_id,
                        quantity=it.quantity, unit_id=unit_id,
                        unit_cost=unit_cost, material_type="finished_good",
                        transaction_date=body.return_date, reference_type="sales_return",
                        reference_id=r.id, notes=f"Return against {number}",
                    ),
                    user_id=user_id,
                )
                inv_txn_id = inv_txn.id

            self.db.add(SalesReturnItem(
                sales_return_id=r.id, delivery_item_id=di.id if di else None,
                product_id=product_id, variant_id=variant_id,
                quantity=it.quantity, unit_id=unit_id,
                disposition=it.disposition, unit_cost=unit_cost, total_cost=total_cost,
                inv_transaction_id=inv_txn_id, notes=it.notes,
            ))

        await self.db.flush()
        return await self.get_sales_return(r.id, company_id)

    # ── Invoices ───────────────────────────────────────────────────────────

    @staticmethod
    def _invoice_loads():
        return (
            selectinload(Invoice.customer),
            selectinload(Invoice.sales_order),
            selectinload(Invoice.delivery),
        )

    async def list_invoices(
        self, company_id: UUID, status: str | None = None,
        customer_id: UUID | None = None, page: int = 1, page_size: int = 50,
    ) -> tuple[list[Invoice], int]:
        q = (
            select(Invoice)
            .where(Invoice.company_id == company_id)
            .options(*self._invoice_loads())
        )
        if status:
            q = q.where(Invoice.status == status)
        if customer_id:
            q = q.where(Invoice.customer_id == customer_id)
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(Invoice.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_invoice(self, inv_id: UUID, company_id: UUID) -> Invoice | None:
        result = await self.db.execute(
            select(Invoice)
            .where(Invoice.id == inv_id, Invoice.company_id == company_id)
            .options(*self._invoice_loads())
        )
        return result.scalar_one_or_none()

    async def create_invoice_from_delivery(
        self, body: InvoiceCreate, company_id: UUID, user_id: UUID,
    ) -> Invoice:
        """Bill one challan (qty × its order line's price, discount and GST) or
        a whole order. Goods are billed once: a challan or an order already on
        an invoice is refused, and an order is billed either whole or by its
        challans, never both."""
        now = datetime.now(timezone.utc)

        delivery = None
        if body.delivery_id:
            delivery = (await self.db.execute(
                select(Delivery).where(Delivery.id == body.delivery_id, Delivery.company_id == company_id)
                .options(selectinload(Delivery.items))
            )).scalar_one_or_none()
            if delivery is None:
                raise LookupError("Delivery challan not found")
            if body.sales_order_id and body.sales_order_id != delivery.sales_order_id:
                raise BusinessRulesError(
                    "WRONG_ORDER", f"Challan {delivery.delivery_number} isn't from the sales order chosen.")
        so_id = delivery.sales_order_id if delivery else body.sales_order_id

        # Lock the order so two invoices for the same goods can't both pass the
        # checks below.
        so = (await self.db.execute(
            select(SalesOrder).where(SalesOrder.id == so_id, SalesOrder.company_id == company_id)
            .with_for_update()
        )).scalar_one_or_none()
        if so is None:
            raise LookupError("Sales order not found")
        customer_id = delivery.customer_id if delivery else so.customer_id
        if body.customer_id and body.customer_id != customer_id:
            what = f"challan {delivery.delivery_number}" if delivery else f"sales order {so.order_number}"
            raise BusinessRulesError("WRONG_CUSTOMER", f"The customer isn't the one on {what}.")
        if delivery is None and so.status in ("draft", "cancelled"):
            raise BusinessRulesError(
                "ORDER_NOT_BILLABLE", f"Sales order {so.order_number} is {so.status}, so it can't be invoiced.")
        billed_from = delivery.delivery_date if delivery else so.order_date
        if body.invoice_date < billed_from:
            what = "challan" if delivery else "order"
            raise BusinessRulesError("BAD_DATE", f"The invoice date can't be before the {what} date.")

        earlier = (await self.db.execute(
            select(Invoice.invoice_number, Invoice.delivery_id)
            .where(
                Invoice.company_id == company_id, Invoice.status != "cancelled",
                # Older challan invoices were saved without their order.
                or_(Invoice.sales_order_id == so.id,
                    Invoice.delivery_id.in_(select(Delivery.id).where(Delivery.sales_order_id == so.id))),
            )
            .order_by(Invoice.created_at)
        )).all()
        whole = next((n for n, d in earlier if d is None), None)
        if whole:
            raise BusinessRulesError(
                "ALREADY_INVOICED", f"Sales order {so.order_number} is already invoiced in full on {whole}.")
        if delivery is not None:
            same = next((n for n, d in earlier if d == delivery.id), None)
            if same:
                raise BusinessRulesError(
                    "ALREADY_INVOICED", f"Challan {delivery.delivery_number} is already on invoice {same}.")
        elif earlier:
            raise BusinessRulesError(
                "ALREADY_INVOICED",
                f"Sales order {so.order_number} is already being billed by challan "
                f"({', '.join(n for n, _ in earlier)}). Invoice its other challans instead.")

        subtotal = taxable = cgst = sgst = igst = total = Decimal("0")
        if delivery is not None:
            # Tax comes from the order lines, pro-rated by delivered quantity -
            # a delivery line carries no GST of its own.
            so_items = {
                si.id: si for si in (await self.db.execute(
                    select(SalesOrderItem).where(SalesOrderItem.id.in_({i.so_item_id for i in delivery.items}))
                )).scalars().all()
            }
            for item in delivery.items:
                si = so_items.get(item.so_item_id)
                if si is None or si.quantity <= 0:
                    continue
                fraction = item.quantity / si.quantity
                subtotal += si.unit_price * item.quantity
                taxable += si.taxable_amount * fraction
                cgst += si.cgst_amount * fraction
                sgst += si.sgst_amount * fraction
                igst += si.igst_amount * fraction
            cent = Decimal("0.01")
            subtotal, taxable, cgst, sgst, igst = (v.quantize(cent) for v in (subtotal, taxable, cgst, sgst, igst))
            total = taxable + cgst + sgst + igst
        else:
            subtotal, taxable = so.subtotal, so.taxable_amount
            cgst, sgst, igst, total = so.cgst_amount, so.sgst_amount, so.igst_amount, so.total_amount

        number = await _next_seq(self.db, "INV", company_id, Invoice)
        inv = Invoice(
            company_id=company_id, invoice_number=number, customer_id=customer_id,
            sales_order_id=so.id, delivery_id=delivery.id if delivery else None,
            invoice_date=body.invoice_date, due_date=body.due_date, notes=body.notes,
            subtotal=subtotal, taxable_amount=taxable,
            cgst_amount=cgst, sgst_amount=sgst, igst_amount=igst,
            total_amount=total, balance_amount=total,
            created_by=user_id, created_at=now, updated_at=now,
        )
        self.db.add(inv)
        await self.db.flush()

        result = await self.db.execute(
            select(Invoice).where(Invoice.id == inv.id).options(*self._invoice_loads())
        )
        return result.scalar_one()

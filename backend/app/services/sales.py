"""SalesService: customers, quotations, sales orders, deliveries, invoices."""
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import cast, func, Numeric, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.utils.dates import business_today
from app.utils.search import like_contains
from app.domain.business_rules import business_rules, BusinessRulesError
from app.models.sales import (
    Customer, CustomerAddress, CustomerContact, CustomerDetail,
    Delivery, DeliveryItem, Invoice,
    Quotation, QuotationItem,
    SalesOrder, SalesOrderCharge, SalesOrderItem,
    SalesReturn, SalesReturnItem,
)
from app.models.finance import Payment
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


CENT = Decimal("0.01")


def line_base(unit_price: Decimal, quantity: Decimal, discount_pct: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """(gross, line discount, value after the line discount) of one line."""
    gross = (unit_price * quantity).quantize(CENT)
    discount = (gross * discount_pct / 100).quantize(CENT)
    return gross, discount, gross - discount


def order_amounts(lines: list[dict], charges: list[dict], intrastate: bool) -> tuple[list[dict], list[Decimal], dict]:
    """An order form's line and order amounts.

    `lines`: unit_price, quantity, discount_pct, gst_rate, is_free.
    `charges`: kind ('discount' | 'charge'), pct or amount, and optionally
    `idxs` (the lines it applies to; all paid lines when left out), `cap`
    (the most it can come to) and `clamp` (a fixed amount above the value
    of its lines is cut to that value rather than refused).

    Each entry comes to pct × the value of its lines (after line discounts)
    or its fixed amount, and is spread over those lines in proportion to
    their value, before tax; the last line takes the rounding, so the
    lines add up to the entry exactly. Free lines carry no price, discount
    or tax. The total is rounded to the rupee, the difference kept as the
    round-off. Returns (per-line amounts, each entry's amount, totals)."""
    out = []
    for l in lines:
        if l.get("is_free"):
            gross = disc = base = Decimal("0")
        else:
            gross, disc, base = line_base(l["unit_price"], l["quantity"], l["discount_pct"])
        out.append({"gross": gross, "discount_amount": disc, "base": base, "order_discount_amount": Decimal("0")})
    paid = [i for i, l in enumerate(lines) if not l.get("is_free") and out[i]["base"] > 0]

    applied: list[Decimal] = []
    for c in charges:
        idxs = [i for i in (c["idxs"] if c.get("idxs") is not None else paid) if i in paid]
        base = sum((out[i]["base"] for i in idxs), Decimal("0"))
        name = c.get("name") or "This entry"
        if not idxs:
            raise BusinessRulesError("NOTHING_TO_APPLY", f"{name} has no priced items to apply to.")
        if c.get("pct") is not None:
            amount = (base * c["pct"] / 100).quantize(CENT)
        else:
            amount = Decimal(c["amount"]).quantize(CENT)
            if c["kind"] == "discount" and amount > base:
                if not c.get("clamp"):
                    raise BusinessRulesError(
                        "DISCOUNT_TOO_BIG", f"{name} (₹{amount:,.2f}) is more than the value of the items (₹{base:,.2f}).")
                amount = base
        if c.get("cap") is not None:
            amount = min(amount, Decimal(c["cap"]).quantize(CENT))
        applied.append(amount)
        signed = amount if c["kind"] == "discount" else -amount
        left = signed
        for n, i in enumerate(idxs):
            share = left if n == len(idxs) - 1 else (signed * out[i]["base"] / base).quantize(CENT)
            out[i]["order_discount_amount"] += share
            left -= share

    totals = {k: Decimal("0") for k in ("subtotal", "discount_amount", "taxable_amount", "cgst_amount",
                                          "sgst_amount", "igst_amount")}
    exact = Decimal("0")
    for l, o in zip(lines, out):
        taxable = o["base"] - o["order_discount_amount"]
        if taxable < 0:
            raise BusinessRulesError("DISCOUNT_TOO_BIG", "The discounts come to more than the value of the items.")
        tax = _item_amounts(taxable, Decimal("1"), Decimal("0"), Decimal("0") if l.get("is_free") else l["gst_rate"], intrastate)
        o.update(taxable_amount=taxable, cgst_amount=tax["cgst_amount"], sgst_amount=tax["sgst_amount"],
                 igst_amount=tax["igst_amount"], total_amount=tax["total_amount"])
        totals["subtotal"] += o["gross"]
        totals["discount_amount"] += o["discount_amount"]
        for k in ("taxable_amount", "cgst_amount", "sgst_amount", "igst_amount"):
            totals[k] += o[k]
        exact += o["total_amount"]
    totals["discount_amount"] += sum((a for c, a in zip(charges, applied) if c["kind"] == "discount"), Decimal("0"))
    totals["charges_amount"] = sum((a for c, a in zip(charges, applied) if c["kind"] == "charge"), Decimal("0"))
    rounded = exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    totals["round_off"] = rounded - exact
    totals["total_amount"] = rounded
    return out, applied, totals


def address_text(a) -> str:
    return ", ".join(p for p in (a.line1, a.line2, a.city, a.state, a.pincode) if p)


def default_ship_to(addresses):
    """A customer's shipping address, else its default, else its first."""
    addresses = list(addresses or [])
    for pick in (lambda a: (a.address_type or "") == "shipping" and a.is_default,
                 lambda a: (a.address_type or "") == "shipping",
                 lambda a: a.is_default):
        found = next((a for a in addresses if pick(a)), None)
        if found:
            return found
    return addresses[0] if addresses else None


def same_state(company_state_code, address) -> bool:
    """Intrastate (CGST + SGST) unless both states are known and differ."""
    if company_state_code is None or address is None or address.state_code is None:
        return True
    return int(company_state_code) == int(address.state_code)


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
        expected_delivery: date | None, intrastate: bool | None, customer_po_number: str | None = None,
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
                customer_po_number=customer_po_number or None,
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
        search: str | None = None,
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
        if search and search.strip():
            pat = like_contains(search.strip())   # % and _ taken literally
            q = q.where(or_(
                SalesOrder.customer_po_number.ilike(pat, escape="\\"),
                SalesOrder.order_number.ilike(pat, escape="\\"),
                SalesOrder.customer_id.in_(select(Customer.id).where(
                    Customer.company_id == company_id, Customer.legal_name.ilike(pat, escape="\\"))),
            ))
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
                  AND so.status != 'cancelled' AND so.closed_short_at IS NULL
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

    # ── Order Booking Form helpers ──────────────────────────────────────────

    async def _buyer_po_taken(
        self, company_id: UUID, customer_id: UUID, po_number: str, exclude_id: UUID | None = None,
    ) -> SalesOrder | None:
        """Another order form of this customer, not cancelled, with the same
        buyer PO number (any case)."""
        q = select(SalesOrder).where(
            SalesOrder.company_id == company_id, SalesOrder.customer_id == customer_id,
            SalesOrder.status != "cancelled",
            func.lower(SalesOrder.customer_po_number) == po_number.strip().lower(),
        )
        if exclude_id:
            q = q.where(SalesOrder.id != exclude_id)
        return (await self.db.execute(q.limit(1))).scalar_one_or_none()

    async def _customer_with_addresses(self, customer_id: UUID, company_id: UUID) -> Customer:
        cust = (await self.db.execute(
            select(Customer).where(Customer.id == customer_id, Customer.company_id == company_id)
            .options(selectinload(Customer.addresses))
        )).scalar_one_or_none()
        if cust is None:
            raise BusinessRulesError("NOT_FOUND", "Customer not found")
        return cust

    async def _company_state_code(self, company_id: UUID) -> int | None:
        from app.models.company import Company
        return (await self.db.execute(select(Company.state_code).where(Company.id == company_id))).scalar()

    async def order_form_context(self, customer_id: UUID, company_id: UUID) -> dict:
        """What an order form fills in for a customer: its price list, agent
        and commission, addresses (ship-to defaults to its shipping, else
        default address), whether the sale is within the state, the transport
        and destination of its last order form, and its unpaid invoices."""
        from app.models.user import User
        cust = await self._customer_with_addresses(customer_id, company_id)
        company_state = await self._company_state_code(company_id)
        ship_to = default_ship_to(cust.addresses)
        last = (await self.db.execute(
            select(SalesOrder.transport_name, SalesOrder.destination)
            .where(SalesOrder.company_id == company_id, SalesOrder.customer_id == customer_id,
                   or_(SalesOrder.transport_name.isnot(None), SalesOrder.destination.isnot(None)))
            .order_by(SalesOrder.created_at.desc()).limit(1)
        )).first()
        unpaid = (await self.db.execute(
            select(func.coalesce(func.sum(Invoice.balance_amount), 0))
            .where(Invoice.company_id == company_id, Invoice.customer_id == customer_id,
                   Invoice.status != "cancelled")
        )).scalar() or Decimal("0")
        price_list_name = None
        if cust.price_list_id:
            from app.models.sales import PriceList
            price_list_name = (await self.db.execute(
                select(PriceList.name).where(PriceList.id == cust.price_list_id))).scalar()
        agents = (await self.db.execute(
            select(User.id, User.full_name, User.email)
            .where(User.company_id == company_id, or_(User.is_active.is_(True), User.id == cust.agent_id))
            .order_by(User.full_name)
        )).all()
        return {
            "company_state_code": company_state,
            "price_list_id": cust.price_list_id, "price_list_name": price_list_name,
            "agent_id": cust.agent_id, "agent_commission_pct": cust.agent_commission_percent,
            "addresses": [
                {"id": a.id, "address_type": a.address_type or "billing", "text": address_text(a),
                 "state": a.state, "state_code": a.state_code, "is_default": bool(a.is_default)}
                for a in sorted(cust.addresses, key=lambda a: (not a.is_default, a.address_type or ""))
            ],
            "ship_to_address_id": ship_to.id if ship_to else None,
            "intrastate": same_state(company_state, ship_to),
            "transport_name": last.transport_name if last else None,
            "destination": last.destination if last else None,
            "unpaid_balance": Decimal(unpaid),
            "agents": [{"id": uid, "name": name or email or "User"} for uid, name, email in agents],
        }

    async def _line_defaults(self, company_id: UUID, product_ids: set[UUID]) -> tuple[dict, dict]:
        """HSN code from the product master and pieces per box from the
        product's style, by product."""
        from app.models.master import HsnCode, Product
        from app.models.production import Style
        hsn = {}
        if product_ids:
            hsn = dict((await self.db.execute(
                select(Product.id, HsnCode.hsn).join(HsnCode, HsnCode.id == Product.hsn_id)
                .where(Product.id.in_(product_ids))
            )).all())
        per_box: dict = {}
        if product_ids:
            for pid, ppb in (await self.db.execute(
                select(Style.product_id, Style.pieces_per_box)
                .where(Style.company_id == company_id, Style.product_id.in_(product_ids),
                       Style.pieces_per_box.isnot(None), Style.pieces_per_box > 0)
                .order_by(Style.created_at.desc())
            )).all():
                per_box.setdefault(pid, ppb)
        return hsn, per_box

    async def _order_charges(self, company_id: UUID, body: SalesOrderCreate) -> list[dict]:
        """The order form's other entries, ready for order_amounts. A coupon
        is checked with the retail coupon rules (switched on, in its dates,
        not used up, minimum purchase, products / categories it covers, its
        cap); one kept for a single retail customer can't be used here."""
        out = []
        cats: dict | None = None
        for c in body.charges:
            if not c.coupon_code:
                out.append({"name": c.name, "kind": c.kind, "pct": c.pct, "amount": c.amount})
                continue
            from app.services.retail import RetailService
            code = c.coupon_code.strip().upper()
            try:
                coupon = await RetailService(self.db).find_usable_coupon(code, company_id, None, business_today())
            except BusinessRulesError as e:
                if e.code in ("COUPON_NOT_YOURS", "CUSTOMER_REQUIRED"):
                    raise BusinessRulesError(
                        "COUPON_RETAIL_ONLY", f"Coupon {code} is kept for retail customers, so it can't be used on an order form.")
                raise
            if cats is None:
                from app.models.master import Product
                cats = dict((await self.db.execute(
                    select(Product.id, Product.category_id).where(Product.id.in_({i.product_id for i in body.items}))
                )).all())
            idxs = [
                n for n, it in enumerate(body.items)
                if not it.is_free and (
                    (not coupon.product_ids and not coupon.category_ids)
                    or it.product_id in (coupon.product_ids or []) or cats.get(it.product_id) in (coupon.category_ids or []))
            ]
            if not idxs:
                raise BusinessRulesError("COUPON_NOT_APPLICABLE", f"Coupon {coupon.code} doesn't apply to any item on this order form.")
            base = sum((line_base(body.items[n].unit_price, body.items[n].quantity, body.items[n].discount_pct)[2]
                        for n in idxs), Decimal("0"))
            if base < (coupon.min_purchase or 0):
                raise BusinessRulesError(
                    "COUPON_MIN_PURCHASE", f"Coupon {coupon.code} needs a purchase of at least ₹{coupon.min_purchase:,.0f}.")
            entry = {"name": c.name or f"Coupon {coupon.code}", "kind": "discount", "idxs": idxs,
                     "cap": coupon.max_discount, "clamp": True, "coupon_id": coupon.id}
            entry["pct" if coupon.discount_type == "percent" else "amount"] = coupon.discount_value
            out.append(entry)
        return out

    async def order_totals(self, company_id: UUID, body) -> dict:
        """What an order form comes to, worked out exactly as saving it would
        (other entries, coupons, free lines, round-off); nothing is saved."""
        charges = await self._order_charges(company_id, body)
        lines, applied, totals = order_amounts(
            [i.model_dump(include={"unit_price", "quantity", "discount_pct", "gst_rate", "is_free"}) for i in body.items],
            charges, body.intrastate)
        return {
            "lines": [{"order_discount_amount": l["order_discount_amount"], "taxable_amount": l["taxable_amount"],
                       "tax_amount": l["cgst_amount"] + l["sgst_amount"] + l["igst_amount"],
                       "total_amount": l["total_amount"]} for l in lines],
            "charges": applied, "charge_names": [c["name"] for c in charges], **totals,
        }

    async def create_sales_order(
        self, body: SalesOrderCreate, company_id: UUID, user_id: UUID, intrastate: bool | None = None,
    ) -> SalesOrder:
        now = datetime.now(timezone.utc)

        # ERP Upgrade §5: validate against the customer PO's quantity
        # tolerance BEFORE creating any row, so a rejected order leaves no
        # partial state. Only runs when a PO quantity was actually given -
        # a Sales Order "may" reference a PO, it isn't required to.
        if body.customer_po_quantity:
            # Free (complement) items aren't part of what the buyer ordered.
            total_qty = sum(item.quantity for item in body.items if not item.is_free)
            result = business_rules.validate_po_quantity(
                body.customer_po_quantity, total_qty, body.po_tolerance_pct or Decimal("5"),
            )
            if not result.valid:
                raise BusinessRulesError("PO_QUANTITY_TOLERANCE", result.reason)

        # Order Booking Form: the buyer's PO number is the form's number, so
        # it is unique for the customer; the ship-to is one of the
        # customer's addresses; price list and agent default from the
        # customer; the tax type from the states.
        cust = await self._customer_with_addresses(body.customer_id, company_id)
        po_number = (body.customer_po_number or "").strip() or None
        if po_number:
            taken = await self._buyer_po_taken(company_id, cust.id, po_number)
            if taken:
                raise BusinessRulesError(
                    "DUPLICATE_PO",
                    f"Buyer PO {po_number} is already booked for {cust.legal_name}. Use the existing order form, or check the number.")
        sent = body.model_fields_set
        ship_to = None
        if body.ship_to_address_id:
            ship_to = next((a for a in cust.addresses if a.id == body.ship_to_address_id), None)
            if ship_to is None:
                raise BusinessRulesError("BAD_SHIP_TO", f"That ship-to address isn't one of {cust.legal_name}'s addresses.")
        elif "ship_to_address_id" not in sent:
            ship_to = default_ship_to(cust.addresses)
        price_list_id = body.price_list_id if "price_list_id" in sent else cust.price_list_id
        agent_id = body.agent_id if "agent_id" in sent else cust.agent_id
        commission = body.agent_commission_pct if "agent_commission_pct" in sent else (
            cust.agent_commission_percent if agent_id else None)
        if agent_id is None:
            commission = None
        if body.intrastate is not None:
            use_intrastate = body.intrastate
        elif intrastate is not None:
            use_intrastate = intrastate
        else:
            use_intrastate = same_state(
                await self._company_state_code(company_id), ship_to or default_ship_to(cust.addresses))

        # Amounts first, so a refused discount or coupon leaves no rows.
        charges = await self._order_charges(company_id, body)
        line_amounts, applied, totals = order_amounts(
            [i.model_dump(include={"unit_price", "quantity", "discount_pct", "gst_rate", "is_free"}) for i in body.items],
            charges, use_intrastate)
        received = body.received_amount
        if received and received > totals["total_amount"]:
            raise BusinessRulesError(
                "RECEIVED_TOO_MUCH",
                f"₹{received:,.2f} received is more than the order total of ₹{totals['total_amount']:,.2f}.")

        number = await _next_seq(self.db, "SO", company_id, SalesOrder)
        so = SalesOrder(
            company_id=company_id, order_number=number, customer_id=body.customer_id,
            quotation_id=body.quotation_id, order_date=body.order_date,
            expected_delivery=body.expected_delivery, notes=body.notes,
            customer_po_number=po_number, customer_po_quantity=body.customer_po_quantity,
            po_tolerance_pct=body.po_tolerance_pct,
            ship_to_address_id=ship_to.id if ship_to else None,
            agent_id=agent_id, agent_commission_pct=commission,
            transport_name=body.transport_name or None, destination=body.destination or None,
            price_list_id=price_list_id, intrastate=use_intrastate,
            created_by=user_id, created_at=now, updated_at=now,
        )
        self.db.add(so)
        await self.db.flush()

        hsn_of, per_box_of = await self._line_defaults(company_id, {i.product_id for i in body.items})
        total_qty = total_boxes = Decimal("0")

        for n, (item_data, amounts) in enumerate(zip(body.items, line_amounts), 1):
            per_box = item_data.pieces_per_box or per_box_of.get(item_data.product_id)
            boxes = item_data.boxes
            if boxes is None and per_box:
                boxes = (item_data.quantity / per_box).quantize(Decimal("0.01"))
            self.db.add(SalesOrderItem(
                sales_order_id=so.id, product_id=item_data.product_id,
                variant_id=item_data.variant_id, quantity=item_data.quantity,
                unit_id=item_data.unit_id, unit_price=item_data.unit_price,
                discount_pct=item_data.discount_pct,
                gst_rate=Decimal("0") if item_data.is_free else item_data.gst_rate,
                hsn_code=item_data.hsn_code or hsn_of.get(item_data.product_id),
                pieces_per_box=per_box, boxes=boxes, line_no=n, is_free=item_data.is_free,
                **{k: amounts[k] for k in ("discount_amount", "order_discount_amount", "taxable_amount",
                                           "cgst_amount", "sgst_amount", "igst_amount", "total_amount")},
            ))
            total_qty += item_data.quantity
            total_boxes += boxes or Decimal("0")

        for seq, (c, amount) in enumerate(zip(charges, applied), 1):
            self.db.add(SalesOrderCharge(
                company_id=company_id, sales_order_id=so.id, seq=seq, name=c["name"][:100], kind=c["kind"],
                pct=c.get("pct"), amount=c.get("amount"), applied_amount=amount,
                coupon_id=c.get("coupon_id"), created_at=now,
            ))
        for k in ("subtotal", "discount_amount", "taxable_amount", "cgst_amount", "sgst_amount",
                  "igst_amount", "round_off", "total_amount"):
            setattr(so, k, totals[k])
        so.total_qty = total_qty
        so.total_boxes = total_boxes
        if received:
            self.db.add(Payment(
                company_id=company_id, payment_number=await _next_seq(self.db, "REC", company_id, Payment),
                customer_id=so.customer_id, payment_date=so.order_date, amount=received,
                payment_mode=body.receipt_mode, reference=body.receipt_reference or None,
                notes=f"Advance with order form {po_number or number}",
                sales_order_id=so.id, created_by=user_id, created_at=now,
            ))
            so.received_amount = received
        await self.db.flush()
        return await self._reload_order(so.id)

    async def _reload_order(self, so_id: UUID) -> SalesOrder:
        result = await self.db.execute(
            select(SalesOrder).where(SalesOrder.id == so_id)
            .options(selectinload(SalesOrder.customer), selectinload(SalesOrder.items))
            .execution_options(populate_existing=True)
        )
        return result.scalar_one()

    async def update_sales_order(self, so_id: UUID, body: SalesOrderUpdate, company_id: UUID) -> SalesOrder | None:
        """Header fields of an open order form: due date, notes, buyer PO
        number, ship-to, agent, transport and destination. Lines, prices and
        the tax type stay as booked."""
        so = await self.get_sales_order(so_id, company_id)
        if not so or so.status in ("completed", "cancelled"):
            return None
        changes = body.model_dump(exclude_unset=True)
        if "expected_delivery" in changes and changes["expected_delivery"] and changes["expected_delivery"] < so.order_date:
            raise BusinessRulesError("BAD_DATE", "Due date can't be before the create date")
        if "customer_po_number" in changes:
            po = (changes["customer_po_number"] or "").strip()
            if not po:
                if so.customer_po_number:
                    raise BusinessRulesError("PO_REQUIRED", "The buyer PO number can't be cleared: it is the order form's number.")
                changes.pop("customer_po_number")
            else:
                taken = await self._buyer_po_taken(company_id, so.customer_id, po, exclude_id=so.id)
                if taken:
                    raise BusinessRulesError("DUPLICATE_PO", f"Buyer PO {po} is already booked for this customer.")
                changes["customer_po_number"] = po
        if changes.get("ship_to_address_id"):
            cust = await self._customer_with_addresses(so.customer_id, company_id)
            if not any(a.id == changes["ship_to_address_id"] for a in cust.addresses):
                raise BusinessRulesError("BAD_SHIP_TO", "That ship-to address isn't one of this customer's addresses.")
        for f in ("transport_name", "destination", "notes"):
            if f in changes and isinstance(changes[f], str):
                changes[f] = changes[f].strip() or None
        if "agent_id" in changes and changes["agent_id"] is None:
            changes["agent_commission_pct"] = None
        for f, v in changes.items():
            setattr(so, f, v)
        so.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return await self._reload_order(so.id)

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
        # Locked, so two packing lists at once can't both take what is left.
        so = (await self.db.execute(
            select(SalesOrder).where(SalesOrder.id == body.sales_order_id, SalesOrder.company_id == company_id)
            .options(selectinload(SalesOrder.items)).with_for_update(of=SalesOrder)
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
            lr_number=body.lr_number, vehicle_number=body.vehicle_number, destination=body.destination,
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
        if not fully and body.close_order:
            # "Mark the order form completed": the rest won't be sent.
            self._close_short(so, body.close_reason, user_id, now)
        so.updated_at = now
        await self.db.flush()

        result = await self.db.execute(
            select(Delivery).where(Delivery.id == d.id)
            .options(selectinload(Delivery.customer), selectinload(Delivery.items), selectinload(Delivery.sales_order))
        )
        return result.scalar_one()

    @staticmethod
    def _close_short(so: SalesOrder, reason: str | None, user_id: UUID, now: datetime) -> None:
        so.status = "completed"
        so.closed_short_at = now
        so.close_reason = (reason or "").strip() or None
        so.closed_by = user_id

    async def close_order_rest(self, so_id: UUID, reason: str | None, company_id: UUID, user_id: UUID) -> SalesOrder:
        """Close what is left of a part-packed order form: it is marked
        completed, what was left stops counting as committed stock and the
        order no longer shows for packing. Nothing packed yet means it should
        be cancelled instead."""
        so = (await self.db.execute(
            select(SalesOrder).where(SalesOrder.id == so_id, SalesOrder.company_id == company_id)
            .options(selectinload(SalesOrder.items)).with_for_update(of=SalesOrder)
        )).scalar_one_or_none()
        if so is None:
            raise LookupError("Sales order not found")
        if so.status not in ("confirmed", "processing", "partial"):
            raise BusinessRulesError("ORDER_CLOSED", f"This order form is {so.status}, so there is nothing left to close.")
        if not any(i.delivered_qty > 0 for i in so.items):
            raise BusinessRulesError(
                "NOTHING_PACKED", "Nothing has been packed on this order form yet. Cancel it instead.")
        now = datetime.now(timezone.utc)
        self._close_short(so, reason, user_id, now)
        so.updated_at = now
        await self.db.flush()
        return await self._reload_order(so.id)

    async def open_for_packing(self, company_id: UUID, customer_id: UUID) -> list[dict]:
        """A customer's order forms with something left to pack: open, not
        closed, and not invoiced as a whole (an order billed whole is packed
        from its own page, not from a packing list)."""
        whole = select(Invoice.sales_order_id).where(
            Invoice.company_id == company_id, Invoice.status != "cancelled",
            Invoice.delivery_id.is_(None), Invoice.sales_order_id.isnot(None))
        orders = (await self.db.execute(
            select(SalesOrder)
            .where(SalesOrder.company_id == company_id, SalesOrder.customer_id == customer_id,
                   SalesOrder.status.in_(("confirmed", "processing", "partial")),
                   SalesOrder.closed_short_at.is_(None), SalesOrder.id.not_in(whole))
            .options(selectinload(SalesOrder.items))
            .order_by(SalesOrder.order_date, SalesOrder.created_at)
        )).scalars().all()
        out = []
        for so in orders:
            left = [(i, max(i.quantity - i.delivered_qty, Decimal("0"))) for i in so.items]
            qty_left = sum((q for _, q in left), Decimal("0"))
            if qty_left <= 0:
                continue
            boxes_left = sum(((q / i.pieces_per_box) for i, q in left if i.pieces_per_box), Decimal("0"))
            out.append({
                "id": so.id, "order_number": so.order_number, "customer_po_number": so.customer_po_number,
                "order_date": so.order_date, "expected_delivery": so.expected_delivery, "status": so.status,
                "qty_ordered": sum((i.quantity for i in so.items), Decimal("0")), "qty_left": qty_left,
                "boxes_left": boxes_left.quantize(Decimal("0.01")),
                "transport_name": so.transport_name, "destination": so.destination,
            })
        return out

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

    async def _apply_order_advances(self, inv: Invoice, so_id: UUID, now: datetime) -> None:
        """Advances received against the order (receipts linked to it, dated
        on or before the invoice) settle the invoice, up to its balance."""
        from app.models.finance import PaymentAllocation
        used = (
            select(PaymentAllocation.payment_id, func.sum(PaymentAllocation.allocated_amount).label("used"))
            .group_by(PaymentAllocation.payment_id).subquery()
        )
        rows = (await self.db.execute(
            select(Payment, func.coalesce(used.c.used, 0))
            .outerjoin(used, used.c.payment_id == Payment.id)
            .where(Payment.sales_order_id == so_id, Payment.company_id == inv.company_id,
                   Payment.status != "cancelled", Payment.payment_date <= inv.invoice_date)
            .order_by(Payment.payment_date, Payment.created_at)
            .with_for_update(of=Payment)
        )).all()
        for payment, already in rows:
            if inv.balance_amount <= 0:
                break
            take = min(payment.amount - Decimal(already), inv.balance_amount)
            if take <= 0:
                continue
            self.db.add(PaymentAllocation(payment_id=payment.id, invoice_id=inv.id, allocated_amount=take))
            inv.paid_amount = (inv.paid_amount or Decimal("0")) + take
            inv.balance_amount -= take
            inv.status = "paid" if inv.balance_amount <= 0 else "partial"
            inv.updated_at = now
        await self.db.flush()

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
        # The whole order carries its discounts and round-off; a challan's
        # lines already carry their share of the order's discounts, and its
        # total is rounded to the rupee like the order's.
        discount = so.discount_amount if delivery is None else Decimal("0")
        if delivery is None:
            round_off = so.round_off or Decimal("0")
        else:
            rounded = total.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            round_off, total = rounded - total, rounded

        number = await _next_seq(self.db, "INV", company_id, Invoice)
        inv = Invoice(
            company_id=company_id, invoice_number=number, customer_id=customer_id,
            sales_order_id=so.id, delivery_id=delivery.id if delivery else None,
            invoice_date=body.invoice_date, due_date=body.due_date, notes=body.notes,
            subtotal=subtotal, discount_amount=discount, taxable_amount=taxable,
            cgst_amount=cgst, sgst_amount=sgst, igst_amount=igst, round_off=round_off,
            total_amount=total, balance_amount=total,
            created_by=user_id, created_at=now, updated_at=now,
        )
        self.db.add(inv)
        await self.db.flush()
        await self._apply_order_advances(inv, so.id, now)

        result = await self.db.execute(
            select(Invoice).where(Invoice.id == inv.id).options(*self._invoice_loads())
        )
        return result.scalar_one()

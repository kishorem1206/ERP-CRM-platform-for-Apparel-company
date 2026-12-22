"""Sales module endpoints: customers, quotations, sales orders, deliveries, invoices."""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import selectinload

from app.api.v1.deps import AuthUser, DBSession
from app.domain.business_rules import BusinessRulesError
from app.models.company import Company
from app.models.master import Product, ProductVariant, Unit
from app.models.sales import Customer, Delivery, Invoice, NatureOfBusiness, PriceHistory, PriceList, PriceListItem, Quotation, SalesOrder, SalesReturn
from app.models.user import User
from app.schemas.base import ApiResponse, PaginatedMeta
from app.schemas.sales import (
    CustomerCreate, CustomerListOut, CustomerOut, CustomerUpdate,
    DeliveryCreate, DeliveryItemOut, DeliveryOut, EwayBillCancelIn, EwayBillGenerateIn, EwayBillOut, EwayBillPartB,
    InvoiceChargeOut, InvoiceCreate, InvoiceFromPackingListsIn, InvoiceItemOut, InvoiceOut,
    InvoicePackingListOut, InvoicePreviewOut, PendingPackingListOut, OpenOrderForPacking, OrderChargeOut, OrderCloseIn, OrderTotalsIn, OrderTotalsOut,
    NatureOfBusinessOut,
    PriceHistoryOut, PriceListCreate, PriceListItemCreate, PriceListItemOut,
    PriceListItemUpdate, PriceListOut, PriceListUpdate, PriceResolveOut,
    QuotationConvert, QuotationCreate, QuotationItemOut, QuotationOut, QuotationUpdate,
    OrderFormContextOut, OrderFormCreate, SalesOrderOut, SalesOrderUpdate, SOItemOut, StockCheckOut,
    SkuPickerOut, SkuPickerQuery, SkuRatesQuery,
    SalesReturnCreate, SalesReturnOut, SalesReturnItemOut,
    InvoiceReturnCreate, InvoiceReturnableOut, ReturnCreditNoteOut,
    ProformaAdvanceIn, ProformaAdvanceOut, ProformaCancelIn, ProformaCreate, ProformaOut,
)
from app.services.inventory import InventoryService
from app.services.packing_slip import packing_slip_filename, render_packing_slip_pdf
from app.services.pricing import PricingService
from app.services.eway_bill import EwayBillService
from app.services.finance import FinanceService
from app.services.sales import SalesService, QuantityValidationError, address_text
from app.services.sku import attach_skus
from app.utils.dates import business_today


def _now() -> datetime:
    return datetime.now(timezone.utc)

router = APIRouter(prefix="/sales", tags=["sales"])


def _customer_out(c: Customer) -> CustomerOut:
    return CustomerOut.model_validate(c)


async def _with_skus(db, data):
    """Each line (and each linked return's lines) gets its product name, code
    and SKU, whichever endpoint returns it."""
    outs = data if isinstance(data, list) else [data]
    lines = [i for o in outs for i in getattr(o, "items", [])]
    lines += [i for o in outs for r in (getattr(o, "returns", None) or []) for i in r.items]
    await attach_skus(db, lines)
    return data


def _quotation_out(q: Quotation) -> QuotationOut:
    return QuotationOut(
        id=q.id, quotation_number=q.quotation_number,
        customer_id=q.customer_id,
        customer_name=q.customer.legal_name if q.customer else None,
        quotation_date=q.quotation_date, valid_until=q.valid_until, status=q.status,
        subtotal=q.subtotal, discount_amount=q.discount_amount, taxable_amount=q.taxable_amount,
        cgst_amount=q.cgst_amount, sgst_amount=q.sgst_amount, igst_amount=q.igst_amount,
        total_amount=q.total_amount, notes=q.notes, terms=q.terms,
        approved_by=q.approved_by, approved_at=q.approved_at,
        converted_order_id=q.converted_order_id,
        items=[QuotationItemOut.model_validate(i) for i in q.items],
    )


def _so_out(so: SalesOrder) -> SalesOrderOut:
    return SalesOrderOut(
        id=so.id, order_number=so.order_number,
        customer_id=so.customer_id,
        customer_name=so.customer.legal_name if so.customer else None,
        quotation_id=so.quotation_id, order_date=so.order_date,
        expected_delivery=so.expected_delivery, status=so.status,
        subtotal=so.subtotal, discount_amount=so.discount_amount, taxable_amount=so.taxable_amount,
        cgst_amount=so.cgst_amount, sgst_amount=so.sgst_amount, igst_amount=so.igst_amount,
        total_amount=so.total_amount, notes=so.notes,
        customer_po_number=so.customer_po_number, customer_po_quantity=so.customer_po_quantity,
        po_tolerance_pct=so.po_tolerance_pct,
        ship_to_address_id=so.ship_to_address_id,
        ship_to=address_text(so.ship_to_address) if so.ship_to_address else None,
        agent_id=so.agent_id, agent_name=(so.agent.full_name or so.agent.email) if so.agent else None,
        agent_commission_pct=so.agent_commission_pct,
        transport_name=so.transport_name, destination=so.destination,
        price_list_id=so.price_list_id, price_list_name=so.price_list.name if so.price_list else None,
        intrastate=so.intrastate, round_off=so.round_off or Decimal("0"),
        received_amount=so.received_amount or Decimal("0"),
        total_qty=so.total_qty or Decimal("0"), total_boxes=so.total_boxes or Decimal("0"),
        closed_short_at=so.closed_short_at, close_reason=so.close_reason,
        items=[SOItemOut.model_validate(i) for i in so.items],
        charges=[OrderChargeOut.model_validate(c) for c in so.charges],
    )


async def _with_invoiced(db, outs: list[SalesOrderOut]) -> list[SalesOrderOut]:
    """Each order's invoiced value: invoices on it (whole or by challan),
    not cancelled."""
    ids = [o.id for o in outs]
    if not ids:
        return outs
    challan_so = select(Delivery.id, Delivery.sales_order_id).where(Delivery.sales_order_id.in_(ids)).subquery()
    rows = (await db.execute(
        select(func.coalesce(Invoice.sales_order_id, challan_so.c.sales_order_id), func.sum(Invoice.total_amount))
        .outerjoin(challan_so, challan_so.c.id == Invoice.delivery_id)
        .where(Invoice.status != "cancelled",
               or_(Invoice.sales_order_id.in_(ids), challan_so.c.sales_order_id.isnot(None)))
        .group_by(func.coalesce(Invoice.sales_order_id, challan_so.c.sales_order_id))
    )).all()
    billed = {so_id: amt for so_id, amt in rows}
    from app.models.sales import InvoiceItem, SalesOrderItem
    for so_id, amt in (await db.execute(
        select(SalesOrderItem.sales_order_id, func.sum(InvoiceItem.total_amount))
        .join(SalesOrderItem, SalesOrderItem.id == InvoiceItem.so_item_id)
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .where(Invoice.status != "cancelled", SalesOrderItem.sales_order_id.in_(ids))
        .group_by(SalesOrderItem.sales_order_id)
    )).all():
        billed[so_id] = billed.get(so_id, Decimal("0")) + amt
    for o in outs:
        o.invoiced_amount = billed.get(o.id, Decimal("0"))
    return outs


def _delivery_out(d: Delivery) -> DeliveryOut:
    return DeliveryOut(
        id=d.id, delivery_number=d.delivery_number, sales_order_id=d.sales_order_id,
        sales_order_number=d.sales_order.order_number if "sales_order" in d.__dict__ and d.sales_order else None,
        customer_id=d.customer_id,
        customer_name=d.customer.legal_name if d.customer else None,
        warehouse_id=d.warehouse_id, delivery_date=d.delivery_date, status=d.status,
        purpose=d.purpose,
        transporter=d.transporter, lr_number=d.lr_number, vehicle_number=d.vehicle_number,
        destination=d.destination,
        sales_order_po=d.sales_order.customer_po_number if "sales_order" in d.__dict__ and d.sales_order else None,
        notes=d.notes, dispatched_at=d.dispatched_at,
        carton_count=d.carton_count, package_count=d.package_count, packing_marks=d.packing_marks,
        gross_weight=d.gross_weight, net_weight=d.net_weight,
        items=[DeliveryItemOut.model_validate(i) for i in d.items],
    )


async def _enrich_delivery_out(db: DBSession, d: Delivery, out: DeliveryOut) -> DeliveryOut:
    """Resolves per-item product/variant/lot names and cumulative returned
    qty, plus linked Sales Return records - the detail-view-only lookups
    `_delivery_out` itself skips to keep the list endpoint light."""
    item_ids = [i.id for i in d.items]
    product_ids = {i.product_id for i in d.items}
    variant_ids = {i.variant_id for i in d.items if i.variant_id}
    lot_ids = {i.lot_id for i in d.items if i.lot_id}

    product_names: dict[UUID, str] = {}
    if product_ids:
        rows = (await db.execute(select(Product.id, Product.name).where(Product.id.in_(product_ids)))).all()
        product_names = {pid: name for pid, name in rows}

    variant_info: dict[UUID, tuple[str | None, str | None, str | None]] = {}
    if variant_ids:
        from app.models.master import Colour, Size
        rows = (await db.execute(
            select(ProductVariant.id, ProductVariant.sku, Size.name, Colour.name)
            .outerjoin(Size, Size.id == ProductVariant.size_id)
            .outerjoin(Colour, Colour.id == ProductVariant.colour_id)
            .where(ProductVariant.id.in_(variant_ids))
        )).all()
        variant_info = {vid: (sku, size_name, colour_name) for vid, sku, size_name, colour_name in rows}

    lot_numbers: dict[UUID, str] = {}
    if lot_ids:
        from app.models.inventory import InventoryLot
        rows = (await db.execute(select(InventoryLot.id, InventoryLot.lot_number).where(InventoryLot.id.in_(lot_ids)))).all()
        lot_numbers = {lid: num for lid, num in rows}

    returned_by_item: dict[UUID, Decimal] = {}
    if item_ids:
        from app.models.sales import SalesReturnItem
        rows = (await db.execute(
            select(SalesReturnItem.delivery_item_id, func.sum(SalesReturnItem.quantity))
            .where(SalesReturnItem.delivery_item_id.in_(item_ids))
            .group_by(SalesReturnItem.delivery_item_id)
        )).all()
        returned_by_item = {did: qty for did, qty in rows}

    for item_out in out.items:
        item_out.product_name = product_names.get(item_out.product_id)
        if item_out.variant_id and item_out.variant_id in variant_info:
            sku, size_name, colour_name = variant_info[item_out.variant_id]
            item_out.sku = sku
            item_out.size_name = size_name
            item_out.colour_name = colour_name
        if item_out.lot_id:
            item_out.lot_number = lot_numbers.get(item_out.lot_id)
        item_out.returned_qty = returned_by_item.get(item_out.id, Decimal("0"))

    svc = SalesService(db)
    returns = await svc.list_sales_returns_for_delivery(d.id, d.company_id)
    out.returns = [_sales_return_out(r) for r in returns]
    billed = (await db.execute(
        select(Invoice.id, Invoice.invoice_number)
        .where(Invoice.company_id == d.company_id, Invoice.status != "cancelled",
               or_(Invoice.delivery_id == d.id, Invoice.id == d.invoice_id,
                   and_(Invoice.delivery_id.is_(None), Invoice.sales_order_id == d.sales_order_id)))
        .order_by(Invoice.created_at).limit(1)
    )).first()
    if billed:
        out.invoice_id, out.invoice_number = billed
    return out


def _return_cn_out(cn) -> ReturnCreditNoteOut:
    out = ReturnCreditNoteOut.model_validate(cn)
    applied = cn.applied_amount if cn.applied_amount is not None else cn.total_amount
    out.on_account = max(cn.total_amount - applied, Decimal("0"))
    return out


def _sales_return_out(r: SalesReturn) -> SalesReturnOut:
    return SalesReturnOut(
        id=r.id, return_number=r.return_number, delivery_id=r.delivery_id,
        # Only when the caller loaded it (list, detail, create do).
        delivery_number=r.delivery.delivery_number if "delivery" in r.__dict__ and r.delivery else None,
        invoice_id=r.invoice_id,
        invoice_number=r.invoice.invoice_number if "invoice" in r.__dict__ and r.invoice else None,
        credit_note=_return_cn_out(r.credit_note) if "credit_note" in r.__dict__ and r.credit_note else None,
        customer_id=r.customer_id,
        customer_name=r.customer.legal_name if r.customer else None,
        return_date=r.return_date, reason=r.reason, status=r.status, notes=r.notes,
        items=[SalesReturnItemOut.model_validate(i) for i in r.items],
    )


def _invoice_out(inv: Invoice) -> InvoiceOut:
    return InvoiceOut(
        id=inv.id, invoice_number=inv.invoice_number, customer_id=inv.customer_id,
        customer_name=inv.customer.legal_name if inv.customer else None,
        sales_order_id=inv.sales_order_id, delivery_id=inv.delivery_id,
        buyer_snapshot=inv.buyer_snapshot,
        # Only when the caller loaded them (list, detail, create do).
        sales_order_number=inv.sales_order.order_number if "sales_order" in inv.__dict__ and inv.sales_order else None,
        delivery_number=inv.delivery.delivery_number if "delivery" in inv.__dict__ and inv.delivery else None,
        invoice_date=inv.invoice_date, due_date=inv.due_date, status=inv.status,
        subtotal=inv.subtotal, discount_amount=inv.discount_amount or Decimal("0"),
        taxable_amount=inv.taxable_amount,
        cgst_amount=inv.cgst_amount, sgst_amount=inv.sgst_amount, igst_amount=inv.igst_amount,
        round_off=inv.round_off or Decimal("0"), total_amount=inv.total_amount, paid_amount=inv.paid_amount,
        balance_amount=inv.balance_amount, notes=inv.notes,
        source=inv.source, ship_to_address_id=inv.ship_to_address_id, agent_id=inv.agent_id,
        transport_name=inv.transport_name, destination=inv.destination, intrastate=inv.intrastate,
        lr_number=inv.lr_number, lr_date=inv.lr_date, lr_amount=inv.lr_amount, vehicle_number=inv.vehicle_number,
        bundles=inv.bundles, total_weight_kg=inv.total_weight_kg, total_qty=inv.total_qty,
    )


async def _invoice_detail(db, svc: SalesService, inv: Invoice) -> InvoiceOut:
    """An invoice with its lines, other entries, the packing lists it bills
    and their buyer POs, the agent's name and the credit notes against it."""
    out = _invoice_out(inv)
    out.credited_amount = await FinanceService(db).credited_on(inv.id)
    if "items" in inv.__dict__:
        out.items = [InvoiceItemOut.model_validate(i) for i in inv.items]
        out.charges = [InvoiceChargeOut.model_validate(c) for c in inv.charges]
    pls = await svc.invoice_packing_lists(inv)
    numbers = {d.id: d.delivery_number for d in pls}
    for it in out.items:
        it.delivery_number = numbers.get(it.delivery_id)
    out.packing_lists = [InvoicePackingListOut(**{k: v for k, v in svc._pl_summary(d).items()
                                                  if k in InvoicePackingListOut.model_fields}) for d in pls]
    pos = [d.sales_order.customer_po_number for d in pls if d.sales_order and d.sales_order.customer_po_number]
    if not pos and inv.sales_order and inv.sales_order.customer_po_number:
        pos = [inv.sales_order.customer_po_number]
    out.buyer_pos = list(dict.fromkeys(pos))
    if inv.agent_id:
        agent = (await db.execute(select(User.full_name, User.email).where(User.id == inv.agent_id))).first()
        out.agent_name = (agent.full_name or agent.email) if agent else None
    live = await EwayBillService(db).active(inv.id)
    out.eway_bill = _ewb_out(live) if live else None
    return await _with_skus(db, out)


# ── Nature of Business ───────────────────────────────────────────────────────

@router.get("/nature-of-business")
async def list_nature_of_business(db: DBSession, user: AuthUser):
    user.require("sales.view")
    result = await db.execute(
        select(NatureOfBusiness)
        .where(NatureOfBusiness.is_active.is_(True))
        .order_by(NatureOfBusiness.sort_order)
    )
    items = result.scalars().all()
    return ApiResponse(success=True, data=[NatureOfBusinessOut.model_validate(i) for i in items])


# ── Customers ────────────────────────────────────────────────────────────────

@router.get("/customers")
async def list_customers(
    db: DBSession, user: AuthUser,
    active_only: bool = True, search: str | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=1000),
):
    user.require("sales.view")
    svc = SalesService(db)
    customers, total = await svc.list_customers(
        user.company_id, active_only=active_only, search=search, page=page, page_size=page_size,
    )
    return ApiResponse(
        success=True,
        data=[CustomerListOut.model_validate(c) for c in customers],
        meta=PaginatedMeta(page=page, page_size=page_size, total=total),
    )


@router.post("/customers", status_code=201)
async def create_customer(body: CustomerCreate, db: DBSession, user: AuthUser):
    user.require("sales.create")
    # One customer per code, ignoring case and spaces at the ends.
    existing = await db.execute(
        select(Customer.id).where(Customer.company_id == user.company_id,
                                  func.lower(func.trim(Customer.code)) == body.code.lower())
    )
    if existing.first():
        raise HTTPException(409, f"Customer code '{body.code}' already exists")
    svc = SalesService(db)
    c = await svc.create_customer(body, user.company_id, user.user_id)
    return ApiResponse(success=True, data=_customer_out(c))


@router.get("/customers/{customer_id}")
async def get_customer(customer_id: UUID, db: DBSession, user: AuthUser):
    user.require("sales.view")
    svc = SalesService(db)
    c = await svc.get_customer(customer_id, user.company_id)
    if not c:
        raise HTTPException(404, "Customer not found")
    return ApiResponse(success=True, data=_customer_out(c))


@router.patch("/customers/{customer_id}")
async def update_customer(customer_id: UUID, body: CustomerUpdate, db: DBSession, user: AuthUser):
    user.require("sales.edit")
    svc = SalesService(db)
    c = await svc.update_customer(customer_id, body, user.company_id)
    if not c:
        raise HTTPException(404, "Customer not found")
    return ApiResponse(success=True, data=_customer_out(c))


# ── Quotations ────────────────────────────────────────────────────────────────

async def _check_line_variants(db, items) -> None:
    """A line's variant must be one of its product's variants."""
    for n, it in enumerate(items, 1):
        if it.variant_id is None:
            continue
        owner = (await db.execute(select(ProductVariant.product_id).where(ProductVariant.id == it.variant_id))).scalar_one_or_none()
        if owner != it.product_id:
            raise HTTPException(422, f"Line {n}: that variant isn't one of the chosen product's variants")


async def _quotation_or_404(svc: SalesService, quotation_id: UUID, company_id: UUID) -> Quotation:
    q = await svc.get_quotation(quotation_id, company_id)
    if not q:
        raise HTTPException(404, "Quotation not found")
    return q


def _wrong_state(q: Quotation, action: str, allowed: str) -> HTTPException:
    return HTTPException(409, f"Quotation {q.quotation_number} is {q.status}, so it can't be {action}. Only a {allowed} quotation can be.")


@router.get("/quotations")
async def list_quotations(
    db: DBSession, user: AuthUser,
    status: str | None = None, customer_id: UUID | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("sales.view")
    svc = SalesService(db)
    quotations, total = await svc.list_quotations(
        user.company_id, status=status, customer_id=customer_id, page=page, page_size=page_size,
    )
    return ApiResponse(success=True, data=await _with_skus(db, [_quotation_out(q) for q in quotations]),
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.post("/quotations", status_code=201)
async def create_quotation(body: QuotationCreate, db: DBSession, user: AuthUser):
    user.require("sales.create")
    await _check_line_variants(db, body.items)
    svc = SalesService(db)
    q = await svc.create_quotation(body, user.company_id, user.user_id)
    return ApiResponse(success=True, data=await _with_skus(db, _quotation_out(q)))


@router.get("/quotations/{quotation_id}")
async def get_quotation(quotation_id: UUID, db: DBSession, user: AuthUser):
    user.require("sales.view")
    q = await _quotation_or_404(SalesService(db), quotation_id, user.company_id)
    return ApiResponse(success=True, data=await _with_skus(db, _quotation_out(q)))


@router.patch("/quotations/{quotation_id}")
async def update_quotation(quotation_id: UUID, body: QuotationUpdate, db: DBSession, user: AuthUser):
    user.require("sales.edit")
    svc = SalesService(db)
    current = await _quotation_or_404(svc, quotation_id, user.company_id)
    q = await svc.update_quotation(quotation_id, body, user.company_id)
    if not q:
        raise _wrong_state(current, "edited", "draft or sent")
    return ApiResponse(success=True, data=await _with_skus(db, _quotation_out(q)))


@router.post("/quotations/{quotation_id}/send")
async def send_quotation(quotation_id: UUID, db: DBSession, user: AuthUser):
    user.require("sales.edit")
    svc = SalesService(db)
    current = await _quotation_or_404(svc, quotation_id, user.company_id)
    q = await svc.send_quotation(quotation_id, user.company_id)
    if not q:
        raise _wrong_state(current, "marked as sent", "draft")
    return ApiResponse(success=True, data=await _with_skus(db, _quotation_out(q)))


@router.post("/quotations/{quotation_id}/approve")
async def approve_quotation(quotation_id: UUID, db: DBSession, user: AuthUser):
    user.require("sales.approve")
    svc = SalesService(db)
    current = await _quotation_or_404(svc, quotation_id, user.company_id)
    q = await svc.approve_quotation(quotation_id, user.company_id, user.user_id)
    if not q:
        raise _wrong_state(current, "approved", "draft or sent")
    return ApiResponse(success=True, data=await _with_skus(db, _quotation_out(q)))


@router.post("/quotations/{quotation_id}/reject")
async def reject_quotation(quotation_id: UUID, db: DBSession, user: AuthUser):
    """The buyer turned the quote down."""
    user.require("sales.approve")
    svc = SalesService(db)
    current = await _quotation_or_404(svc, quotation_id, user.company_id)
    q = await svc.reject_quotation(quotation_id, user.company_id)
    if not q:
        raise _wrong_state(current, "marked as rejected", "draft, sent or approved")
    return ApiResponse(success=True, data=await _with_skus(db, _quotation_out(q)))


@router.post("/quotations/{quotation_id}/convert")
async def convert_quotation(quotation_id: UUID, body: QuotationConvert, db: DBSession, user: AuthUser):
    user.require("sales.create")
    svc = SalesService(db)
    current = await _quotation_or_404(svc, quotation_id, user.company_id)
    so = await svc.convert_quotation_to_so(
        quotation_id, user.company_id, user.user_id,
        body.order_date, body.expected_delivery, body.intrastate, body.customer_po_number,
    )
    if not so:
        raise _wrong_state(current, "converted to an order", "draft, sent or approved")
    return ApiResponse(success=True, data=await _with_skus(db, _so_out(so)))


# ── Sales Orders ──────────────────────────────────────────────────────────────

async def _order_or_404(svc: SalesService, so_id: UUID, company_id: UUID) -> SalesOrder:
    so = await svc.get_sales_order(so_id, company_id)
    if not so:
        raise HTTPException(404, "Sales order not found")
    return so


@router.get("/orders")
async def list_sales_orders(
    db: DBSession, user: AuthUser,
    status: str | None = None, customer_id: UUID | None = None,
    search: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("sales.view")
    svc = SalesService(db)
    orders, total = await svc.list_sales_orders(
        user.company_id, status=status, customer_id=customer_id, page=page, page_size=page_size, search=search,
    )
    outs = await _with_invoiced(db, [_so_out(so) for so in orders])
    return ApiResponse(success=True, data=await _with_skus(db, outs),
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.get("/orders/open-for-packing")
async def orders_open_for_packing(customer_id: UUID, db: DBSession, user: AuthUser):
    """A customer's order forms with goods left to pack and not invoiced as a
    whole, oldest first. Registered before GET /orders/{so_id}."""
    user.require("sales.view")
    rows = await SalesService(db).open_for_packing(user.company_id, customer_id)
    return ApiResponse(success=True, data=[OpenOrderForPacking(**r) for r in rows])


@router.post("/orders/{so_id}/close")
async def close_order_rest(so_id: UUID, body: OrderCloseIn, db: DBSession, user: AuthUser):
    """Close what is left of a part-packed order form (marked completed)."""
    user.require("sales.edit")
    try:
        so = await SalesService(db).close_order_rest(so_id, body.reason, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=await _with_skus(db, _so_out(so)))



@router.get("/orders/{so_id}/work-copy")
async def order_work_copy(so_id: UUID, db: DBSession, user: AuthUser):
    """The order form for the team, without prices: product and colour with
    the sizes ordered, qty, boxes and what is still left to pack."""
    user.require("sales.view")
    from app.services.packing_slip import packing_groups, render_work_copy_pdf, work_copy_filename
    so = await _order_or_404(SalesService(db), so_id, user.company_id)
    company = (await db.execute(select(Company).where(Company.id == user.company_id))).scalar_one_or_none()
    rows = [{"product_id": i.product_id, "variant_id": i.variant_id, "unit_id": i.unit_id, "qty": i.quantity,
             "per_box": i.pieces_per_box, "is_free": i.is_free} for i in so.items]
    lines = await _print_lines(db, rows)
    groups = packing_groups(lines)
    closed = so.status == "cancelled" or so.closed_short_at is not None
    left_lines = [] if closed else [
        {**l, "qty": max(i.quantity - i.delivered_qty, Decimal("0")), "boxes": None}
        for l, i in zip(lines, so.items) if i.quantity - i.delivered_qty > 0]
    left = {(g["product"], g["colour"], g["free"], g["unit"]): g for g in packing_groups(left_lines)}
    for g in groups:
        lg = left.get((g["product"], g["colour"], g["free"], g["unit"]))
        g["ordered_text"] = g["sizes"] or g["qty"]
        g["left"] = (lg["sizes"] or lg["qty"]) if lg else None
    boxed = [l["boxes"] for l in lines if l["boxes"] is not None]
    left_qty = sum((l["qty"] for l in left_lines), Decimal("0"))
    totals = {"qty": f"{sum((l['qty'] for l in lines), Decimal('0')).normalize():f}",
              "boxes": f"{sum(boxed, Decimal('0')).normalize():f}" if boxed else None,
              "left": f"{left_qty.normalize():f}" if left_qty else "Nothing"}
    from app.models.sales import CustomerAddress
    addrs = (await db.execute(select(CustomerAddress).where(CustomerAddress.customer_id == so.customer_id)
                              .order_by(CustomerAddress.is_default.desc()))).scalars().all()
    a = next((x for x in addrs if x.id == so.ship_to_address_id), None) or (addrs[0] if addrs else None)
    city = ", ".join(x for x in (a.city, a.state) if x) or None if a else None
    pdf = render_work_copy_pdf(
        company={"name": company.name if company else None,
                 "address": ", ".join(x for x in (company.address, company.city, company.pincode) if x) if company else None},
        order={"po_number": so.customer_po_number, "order_number": so.order_number,
               "order_date": so.order_date.strftime("%d %b %Y"),
               "due_date": so.expected_delivery.strftime("%d %b %Y") if so.expected_delivery else None,
               "customer": so.customer.legal_name if so.customer else None, "city": city,
               "transport": so.transport_name, "destination": so.destination, "notes": so.notes,
               "closed": (so.closed_short_at.strftime("%d %b %Y") if so.closed_short_at else None),
               "close_reason": so.close_reason},
        groups=groups, totals=totals)
    return Response(content=pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{work_copy_filename(so.customer_po_number or so.order_number)}"'})


@router.get("/orders/{so_id}/costing")
async def order_costing(so_id: UUID, db: DBSession, user: AuthUser):
    """Cost per SKU and margin of a saved order form. Costs need inventory.value."""
    user.require("sales.view")
    user.require("inventory.value")
    from app.services.order_costing import margins, sku_costs
    so = await _order_or_404(SalesService(db), so_id, user.company_id)
    costs = await sku_costs(db, user.company_id, [(i.product_id, i.variant_id, i.quantity) for i in so.items])
    data = margins([{"quantity": i.quantity, "taxable_amount": i.taxable_amount, "is_free": i.is_free} for i in so.items], costs)
    for row, i in zip(data["lines"], so.items):
        row["so_item_id"] = i.id
    return ApiResponse(success=True, data=data)


@router.get("/orders/{so_id}/shortage")
async def order_shortage(so_id: UUID, db: DBSession, user: AuthUser):
    """What each line still needs against the stock free for it (stock less
    what the company's other open order forms hold), and the short pieces per
    product with its style, for planning a production lot."""
    user.require("sales.view")
    from app.services.order_costing import shortage
    so = await _order_or_404(SalesService(db), so_id, user.company_id)
    return ApiResponse(success=True, data=await shortage(db, user.company_id, so))

@router.get("/orders/import-template")
async def order_import_template(user: AuthUser):
    """A CSV showing the layout the buyer-order import reads."""
    user.require("sales.create")
    from app.services.order_import import TEMPLATE
    return Response(content=TEMPLATE, media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="buyer-order-template.csv"'})


@router.post("/orders/import-preview")
async def order_import_preview(
    db: DBSession, user: AuthUser,
    file: UploadFile = File(...),
    customer_id: UUID | None = Form(None),
    price_list_id: UUID | None = Form(None),
    order_date: date | None = Form(None),
):
    """Read a buyer's order (CSV or .xlsx) into order form lines: each row
    matched to an SKU, or listed with the reason it wasn't. Rates from the
    order's price list (else the customer's). Saves nothing. (Form fields
    aren't seen by the tenant guard, so the customer and list are checked
    here.)"""
    user.require("sales.create")
    from app.services import order_import
    if customer_id and not (await db.execute(select(Customer.id).where(
            Customer.id == customer_id, Customer.company_id == user.company_id))).first():
        raise HTTPException(404, "Customer not found")
    if price_list_id and not (await db.execute(select(PriceList.id).where(
            PriceList.id == price_list_id, PriceList.company_id == user.company_id))).first():
        raise HTTPException(404, "Price list not found")
    data = await file.read(order_import.MAX_BYTES + 1)
    result = await order_import.preview(
        db, user.company_id, data, file.filename or "", customer_id=customer_id, price_list_id=price_list_id,
        on_date=order_date or business_today())
    result["po_taken"] = bool(customer_id and result["po_number"] and await SalesService(db)._buyer_po_taken(
        user.company_id, customer_id, result["po_number"]))
    return ApiResponse(success=True, data=result)


@router.post("/orders/totals")
async def order_form_totals(body: OrderTotalsIn, db: DBSession, user: AuthUser):
    """The order form's totals as saving would work them out: other entries
    and coupons applied, free lines, tax and round-off. A refused entry or
    coupon comes back as {error: {code, message}}. Saves nothing."""
    user.require("sales.create")
    await _check_line_variants(db, body.items)
    data = await SalesService(db).order_totals(user.company_id, body)
    # Cost and margin only for users who may see stock value.
    if user.has_permission("inventory.value") and body.items:
        from app.services.order_costing import margins, sku_costs
        costs = await sku_costs(db, user.company_id, [(i.product_id, i.variant_id, i.quantity) for i in body.items])
        data["costs"] = margins([{"quantity": i.quantity, "taxable_amount": l["taxable_amount"], "is_free": i.is_free}
                                 for i, l in zip(body.items, data["lines"])], costs)
    return ApiResponse(success=True, data=OrderTotalsOut(**data))


@router.post("/orders", status_code=201)
async def create_sales_order(body: OrderFormCreate, db: DBSession, user: AuthUser):
    user.require("sales.create")
    await _check_line_variants(db, body.items)
    svc = SalesService(db)
    # A refused rule comes back as {error: {code, message}} (global handler).
    so = await svc.create_sales_order(body, user.company_id, user.user_id)
    return ApiResponse(success=True, data=await _with_skus(db, _so_out(so)))


@router.get("/orders/form-context")
async def order_form_context(customer_id: UUID, db: DBSession, user: AuthUser):
    """What a new order form fills in for the customer: price list, agent,
    addresses and ship-to, tax type, last transport and destination, and
    unpaid invoices. Registered before GET /orders/{so_id}."""
    user.require("sales.view")
    data = await SalesService(db).order_form_context(customer_id, user.company_id)
    return ApiResponse(success=True, data=OrderFormContextOut(**data))


@router.post("/sku-picker")
async def sku_picker(body: SkuPickerQuery, db: DBSession, user: AuthUser):
    """"Select products" on the order form: SKUs by product, brand,
    category, sub-category, colours and sizes, each with its rate from the
    order's price list, stock, what open orders hold and pieces per box."""
    user.require("sales.create")
    from app.services.sku_picker import PickerFilters, picker
    data = await picker(db, user.company_id, PickerFilters(**body.model_dump(exclude={"on_date"})),
                        on_date=body.on_date or business_today())
    return ApiResponse(success=True, data=SkuPickerOut(**data))


@router.post("/sku-picker/rates")
async def sku_picker_rates(body: SkuRatesQuery, db: DBSession, user: AuthUser):
    """The rate for each picked SKU at its quantity (price breaks apply), in
    the order given."""
    user.require("sales.create")
    results = await PricingService(db).get_prices(
        user.company_id, [(ln.product_id, ln.variant_id, ln.quantity) for ln in body.lines],
        customer_id=body.customer_id, on_date=body.on_date or business_today(), price_list_id=body.price_list_id,
    )
    return ApiResponse(success=True, data=[
        PriceResolveOut(unit_price=r.unit_price, discount_pct=r.discount_pct, discount_amount=r.discount_amount,
                        taxable_amount=r.taxable_amount, source=r.source)
        for r in results
    ])


@router.get("/orders/stock-check")
async def check_order_stock(
    db: DBSession, user: AuthUser,
    product_id: UUID, quantity: Decimal = Query(gt=0), variant_id: UUID | None = None,
):
    """Informational only (ERP Upgrade §2) - never blocks order creation.
    Lets the Sales Order form show Ordered/Available/Committed/Remaining
    before the user confirms, without forcing the order to fit. Must stay
    registered before GET /orders/{so_id} - otherwise FastAPI tries to
    parse "stock-check" as a so_id UUID and 422s before this ever matches."""
    user.require("sales.view")
    sales_svc = SalesService(db)
    inv_svc = InventoryService(db)
    available = await inv_svc.get_total_balance(user.company_id, product_id, variant_id)
    committed = await sales_svc.get_committed_quantity(user.company_id, product_id, variant_id)
    remaining = available - committed
    return ApiResponse(success=True, data=StockCheckOut(
        ordered_quantity=quantity,
        available_stock=available,
        committed_quantity=committed,
        remaining_quantity=remaining,
        can_fulfill=remaining >= quantity,
    ))


@router.get("/orders/{so_id}")
async def get_sales_order(so_id: UUID, db: DBSession, user: AuthUser):
    user.require("sales.view")
    so = await _order_or_404(SalesService(db), so_id, user.company_id)
    out = (await _with_invoiced(db, [_so_out(so)]))[0]
    return ApiResponse(success=True, data=await _with_skus(db, out))


@router.patch("/orders/{so_id}")
async def update_sales_order(so_id: UUID, body: SalesOrderUpdate, db: DBSession, user: AuthUser):
    user.require("sales.edit")
    svc = SalesService(db)
    current = await _order_or_404(svc, so_id, user.company_id)
    so = await svc.update_sales_order(so_id, body, user.company_id)
    if not so:
        raise HTTPException(409, f"Sales order {current.order_number} is {current.status}, so it can't be edited.")
    return ApiResponse(success=True, data=await _with_skus(db, _so_out(so)))


@router.post("/orders/{so_id}/cancel")
async def cancel_sales_order(so_id: UUID, db: DBSession, user: AuthUser):
    user.require("sales.edit")
    svc = SalesService(db)
    current = await _order_or_404(svc, so_id, user.company_id)
    so = await svc.cancel_sales_order(so_id, user.company_id)
    if not so:
        why = " Part of it has been delivered." if current.status == "partial" else ""
        raise HTTPException(409, f"Sales order {current.order_number} is {current.status}, so it can't be cancelled.{why} Only a confirmed order can be.")
    return ApiResponse(success=True, data=await _with_skus(db, _so_out(so)))


# ── Deliveries ────────────────────────────────────────────────────────────────

@router.get("/deliveries")
async def list_deliveries(
    db: DBSession, user: AuthUser,
    status: str | None = None, sales_order_id: UUID | None = None,
    billing: Literal["pending", "invoiced"] | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("sales.view")
    svc = SalesService(db)
    deliveries, total = await svc.list_deliveries(
        user.company_id, status=status, sales_order_id=sales_order_id, page=page, page_size=page_size,
        billing=billing,
    )
    outs = [_delivery_out(d) for d in deliveries]
    if outs:
        billed = set((await db.execute(
            select(Delivery.id).where(Delivery.id.in_([o.id for o in outs]), svc._pl_billed_clause(user.company_id))
        )).scalars().all())
        for o in outs:
            o.invoiced = o.id in billed
    return ApiResponse(success=True, data=await _with_skus(db, outs),
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.post("/deliveries", status_code=201)
async def create_delivery(body: DeliveryCreate, db: DBSession, user: AuthUser):
    user.require("sales.create")
    svc = SalesService(db)
    try:
        d = await svc.create_delivery(body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    # BusinessRulesError (insufficient stock) is left to the global handler
    # in main.py, which now reports available/shortage alongside the
    # message - never silently issuing less than requested (Phase 10).
    return ApiResponse(success=True, data=await _with_skus(db, _delivery_out(d)))


@router.get("/deliveries/{delivery_id}")
async def get_delivery(delivery_id: UUID, db: DBSession, user: AuthUser):
    user.require("sales.view")
    svc = SalesService(db)
    d = await svc.get_delivery(delivery_id, user.company_id)
    if not d:
        raise HTTPException(404, "Delivery not found")
    out = await _with_skus(db, await _enrich_delivery_out(db, d, _delivery_out(d)))
    return ApiResponse(success=True, data=out)


# ── Sales Returns ─────────────────────────────────────────────────────────────

@router.get("/returns")
async def list_sales_returns(
    db: DBSession, user: AuthUser,
    customer_id: UUID | None = None, invoice_id: UUID | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("sales.view")
    svc = SalesService(db)
    returns, total = await svc.list_sales_returns(
        user.company_id, customer_id=customer_id, page=page, page_size=page_size, invoice_id=invoice_id)
    return ApiResponse(success=True, data=await _with_skus(db, [_sales_return_out(r) for r in returns]),
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.post("/returns", status_code=201)
async def create_sales_return(body: SalesReturnCreate, db: DBSession, user: AuthUser):
    user.require("sales.create")
    # Lines not taken from a challan: the variant must be the product's.
    await _check_line_variants(db, [i for i in body.items if not i.delivery_item_id])
    svc = SalesService(db)
    try:
        r = await svc.create_sales_return(body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except QuantityValidationError as e:
        raise HTTPException(422, str(e))
    return ApiResponse(success=True, data=await _with_skus(db, _sales_return_out(r)))


@router.post("/returns/from-invoice", status_code=201)
async def create_return_from_invoice(body: InvoiceReturnCreate, db: DBSession, user: AuthUser):
    """Goods back against an invoice, with its credit note raised in the same step."""
    user.require("sales.create")
    try:
        r = await SalesService(db).create_return_from_invoice(body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except QuantityValidationError as e:
        raise HTTPException(422, str(e))
    return ApiResponse(success=True, data=await _with_skus(db, _sales_return_out(r)))


# ── Proforma invoices ─────────────────────────────────────────────────────────

async def _proforma_out(svc: SalesService, pf, advances: list[dict] | None = None) -> ProformaOut:
    out = ProformaOut.model_validate(pf)
    out.customer_name = pf.customer.legal_name if pf.customer else None
    if pf.sales_order:
        out.order_number, out.customer_po_number = pf.sales_order.order_number, pf.sales_order.customer_po_number
    if advances is None:
        advances = await svc.order_advances(pf.sales_order_id)
    out.advances = [ProformaAdvanceOut(**a) for a in advances]
    out.received_on_order = sum((a["amount"] for a in advances), Decimal("0"))
    out.received_here = sum((a["amount"] for a in advances if a["proforma_id"] == pf.id), Decimal("0"))
    return out


@router.get("/proformas")
async def list_proformas(
    db: DBSession, user: AuthUser,
    sales_order_id: UUID | None = None, customer_id: UUID | None = None,
    status: Literal["issued", "cancelled"] | None = None, search: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("sales.view")
    svc = SalesService(db)
    rows, total = await svc.list_proformas(user.company_id, sales_order_id=sales_order_id, customer_id=customer_id,
                                           status=status, search=search, page=page, page_size=page_size)
    by_order: dict = {}
    for pf in rows:
        if pf.sales_order_id not in by_order:
            by_order[pf.sales_order_id] = await svc.order_advances(pf.sales_order_id)
    return ApiResponse(success=True, data=[await _proforma_out(svc, pf, by_order[pf.sales_order_id]) for pf in rows],
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.post("/orders/{so_id}/proformas", status_code=201)
async def create_proforma(so_id: UUID, body: ProformaCreate, db: DBSession, user: AuthUser):
    """Issue a proforma for an order form, at the order form's totals."""
    user.require("sales.create")
    svc = SalesService(db)
    try:
        pf = await svc.create_proforma(so_id, body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=await _proforma_out(svc, pf))


@router.get("/proformas/{proforma_id}")
async def get_proforma(proforma_id: UUID, db: DBSession, user: AuthUser):
    user.require("sales.view")
    svc = SalesService(db)
    pf = await svc.get_proforma(proforma_id, user.company_id)
    if pf is None:
        raise HTTPException(404, "Proforma not found")
    return ApiResponse(success=True, data=await _proforma_out(svc, pf))


@router.post("/proformas/{proforma_id}/cancel")
async def cancel_proforma(proforma_id: UUID, body: ProformaCancelIn, db: DBSession, user: AuthUser):
    user.require("sales.edit")
    svc = SalesService(db)
    try:
        pf = await svc.cancel_proforma(proforma_id, body.reason, user.company_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=await _proforma_out(svc, pf))


@router.post("/proformas/{proforma_id}/advance", status_code=201)
async def record_proforma_advance(proforma_id: UUID, body: ProformaAdvanceIn, db: DBSession, user: AuthUser):
    """Money received against a proforma: a receipt on its order form."""
    user.require("finance.create")
    svc = SalesService(db)
    try:
        await svc.record_proforma_advance(proforma_id, body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    pf = await svc.get_proforma(proforma_id, user.company_id)
    return ApiResponse(success=True, data=await _proforma_out(svc, pf))


@router.get("/returns/{return_id}")
async def get_sales_return(return_id: UUID, db: DBSession, user: AuthUser):
    user.require("sales.view")
    svc = SalesService(db)
    r = await svc.get_sales_return(return_id, user.company_id)
    if not r:
        raise HTTPException(404, "Sales return not found")
    return ApiResponse(success=True, data=await _with_skus(db, _sales_return_out(r)))


async def _print_lines(db, rows: list[dict]) -> list[dict]:
    """Lines for a printed packing list or work copy: product, colour, size
    (with its order), SKU, qty, unit, boxes and free - for packing_groups."""
    from app.models.master import Colour, Size
    product_ids = {r["product_id"] for r in rows}
    variant_ids = {r["variant_id"] for r in rows if r["variant_id"]}
    products = {p.id: p for p in (await db.execute(select(Product).where(Product.id.in_(product_ids)))).scalars()} if product_ids else {}
    variants = {}
    if variant_ids:
        for v, colour, size, order in (await db.execute(
            select(ProductVariant, Colour.name, Size.name, Size.sort_order)
            .outerjoin(Colour, Colour.id == ProductVariant.colour_id)
            .outerjoin(Size, Size.id == ProductVariant.size_id)
            .where(ProductVariant.id.in_(variant_ids))
        )).all():
            variants[v.id] = (v, colour, size, order)
    unit_ids = {r["unit_id"] for r in rows if r["unit_id"]}
    units = {u.id: u for u in (await db.execute(select(Unit).where(Unit.id.in_(unit_ids)))).scalars()} if unit_ids else {}
    lines = []
    for r in rows:
        product = products.get(r["product_id"])
        v, colour, size, order = variants.get(r["variant_id"], (None, None, None, 0))
        per_box = r.get("per_box")
        lines.append({
            "product_name": product.name if product else None, "colour": colour, "size": size, "size_order": order,
            "sku": (v.sku if v else None) or (product.code if product else None),
            "qty": r["qty"], "unit": units[r["unit_id"]].abbreviation if r["unit_id"] in units else None,
            "boxes": (r["qty"] / per_box).quantize(Decimal("0.01")) if per_box else None,
            "is_free": bool(r.get("is_free")),
        })
    return lines


@router.get("/deliveries/{delivery_id}/packing-slip")
async def get_packing_slip(delivery_id: UUID, db: DBSession, user: AuthUser):
    """The printed Packing List of a challan: billed-to and shipped-to with
    state code and GSTIN, the buyer's order number, transport and
    destination, and what was packed grouped by product and colour with the
    sizes summed up ("S-9, M-10"), quantity, unit and boxes."""
    user.require("sales.view")
    from app.models.sales import CustomerAddress, SalesOrderItem
    from app.services.packing_slip import packing_groups
    svc = SalesService(db)
    d = await svc.get_delivery(delivery_id, user.company_id)
    if not d:
        raise HTTPException(404, "Delivery not found")
    company = (await db.execute(select(Company).where(Company.id == user.company_id))).scalar_one_or_none()
    so_lines = {l.id: l for l in (await db.execute(
        select(SalesOrderItem).where(SalesOrderItem.id.in_({i.so_item_id for i in d.items}))
    )).scalars()} if d.items else {}
    lines = await _print_lines(db, [
        {"product_id": i.product_id, "variant_id": i.variant_id, "unit_id": i.unit_id, "qty": i.quantity,
         "per_box": so_lines[i.so_item_id].pieces_per_box if i.so_item_id in so_lines else None,
         "is_free": bool(i.so_item_id in so_lines and so_lines[i.so_item_id].is_free)}
        for i in d.items])
    groups = packing_groups(lines)
    boxed = [l["boxes"] for l in lines if l["boxes"] is not None]
    totals = {"qty": f"{sum((l['qty'] for l in lines), Decimal('0')).normalize():f}",
              "boxes": f"{sum(boxed, Decimal('0')).normalize():f}" if boxed else None}

    def party(name, gstin, phone, a):
        return {"name": name, "gstin": gstin, "phone": phone,
                "address": address_text(a) if a else None,
                "state": a.state if a else None, "state_code": a.state_code if a else None}
    billed_to = shipped_to = None
    if d.customer:
        addrs = d.customer.addresses
        bill = (next((a for a in addrs if a.address_type == "billing" and a.is_default), None)
                or next((a for a in addrs if a.address_type == "billing"), None)
                or next((a for a in addrs if a.is_default), None) or (addrs[0] if addrs else None))
        billed_to = party(d.customer.legal_name, d.customer.gstin, d.customer.mobile, bill)
        ship = None
        if d.sales_order and d.sales_order.ship_to_address_id:
            ship = (await db.execute(select(CustomerAddress).where(
                CustomerAddress.id == d.sales_order.ship_to_address_id))).scalar_one_or_none()
        if ship is not None and (bill is None or ship.id != bill.id):
            shipped_to = party(d.customer.legal_name, d.customer.gstin, None, ship)

    so = d.sales_order
    pdf_bytes = render_packing_slip_pdf(
        company={"name": company.name if company else None, "gstin": company.gstin if company else None,
                 "address": ", ".join(x for x in (company.address, company.city, company.pincode) if x) if company else None,
                 "state": company.state if company else None, "state_code": company.state_code if company else None},
        delivery={
            "delivery_number": d.delivery_number, "delivery_date": d.delivery_date.strftime("%d %b %Y"),
            "carton_count": d.carton_count, "package_count": d.package_count, "packing_marks": d.packing_marks,
            "gross_weight": str(d.gross_weight) if d.gross_weight is not None else None,
            "net_weight": str(d.net_weight) if d.net_weight is not None else None,
            "transporter": d.transporter, "lr_number": d.lr_number, "vehicle_number": d.vehicle_number,
            "destination": d.destination, "notes": d.notes,
        },
        sales_order={"order_number": so.order_number, "po_number": so.customer_po_number,
                     "order_date": so.order_date.strftime("%d %b %Y")} if so else None,
        billed_to=billed_to, shipped_to=shipped_to, groups=groups, totals=totals,
    )
    filename = packing_slip_filename(d.delivery_number)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Invoices ──────────────────────────────────────────────────────────────────

INVOICE_STATUSES = ("unpaid", "partial", "paid", "cancelled")

@router.get("/invoices")
async def list_invoices(
    db: DBSession, user: AuthUser,
    status: str | None = None, customer_id: UUID | None = None,
    search: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("sales.view")
    if status and status not in INVOICE_STATUSES:
        raise HTTPException(422, f"Status must be one of: {', '.join(INVOICE_STATUSES)}")
    svc = SalesService(db)
    invoices, total = await svc.list_invoices(
        user.company_id, status=status, customer_id=customer_id, page=page, page_size=page_size,
        search=search,
    )
    outs = [_invoice_out(i) for i in invoices]
    pos = await _buyer_pos(db, invoices)
    for o in outs:
        o.buyer_pos = pos.get(o.id, [])
    return ApiResponse(success=True, data=outs,
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


async def _buyer_pos(db, invoices) -> dict:
    """Buyer PO nos. of each invoice: its packing lists' order forms, else its own order's."""
    found: dict = {}
    if invoices:
        rows = (await db.execute(
            select(Delivery.invoice_id, SalesOrder.customer_po_number)
            .join(SalesOrder, SalesOrder.id == Delivery.sales_order_id)
            .where(Delivery.invoice_id.in_([i.id for i in invoices]), SalesOrder.customer_po_number.is_not(None))
            .order_by(Delivery.delivery_date, Delivery.created_at)
        )).all()
        for inv_id, po in rows:
            found.setdefault(inv_id, [])
            if po not in found[inv_id]:
                found[inv_id].append(po)
    for i in invoices:
        if i.id not in found and "sales_order" in i.__dict__ and i.sales_order and i.sales_order.customer_po_number:
            found[i.id] = [i.sales_order.customer_po_number]
    return found


@router.get("/invoices/{invoice_id}/returnable")
async def invoice_returnable(invoice_id: UUID, db: DBSession, user: AuthUser):
    """An invoice's lines with how many of each can still come back."""
    user.require("sales.view")
    try:
        data = await SalesService(db).invoice_returnable(invoice_id, user.company_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=InvoiceReturnableOut(**data))


@router.get("/invoices/pending-packing-lists")
async def pending_packing_lists(customer_id: UUID, db: DBSession, user: AuthUser):
    """A customer's packing lists not yet invoiced, for the invoice's "Load"."""
    user.require("sales.view")
    rows = await SalesService(db).pending_packing_lists(user.company_id, customer_id)
    return ApiResponse(success=True, data=[PendingPackingListOut(**r) for r in rows])


def _preview_out(plan: dict) -> InvoicePreviewOut:
    return InvoicePreviewOut(
        items=[InvoiceItemOut(**i) for i in plan["items"]],
        charges=[InvoiceChargeOut(**c) for c in plan["charges"]],
        packing_lists=[InvoicePackingListOut(**{k: v for k, v in p.items() if k in InvoicePackingListOut.model_fields})
                       for p in plan["packing_lists"]],
        **{k: plan[k] for k in InvoicePreviewOut.model_fields if k not in ("items", "charges", "packing_lists")},
    )


@router.post("/invoices/from-packing-lists/preview")
async def preview_invoice_from_packing_lists(body: InvoiceFromPackingListsIn, db: DBSession, user: AuthUser):
    """What an invoice of these packing lists comes to (nothing is saved)."""
    user.require("sales.create")
    try:
        plan = await SalesService(db).plan_invoice_from_packing_lists(body, user.company_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=await _with_skus(db, _preview_out(plan)))


@router.post("/invoices/from-packing-lists", status_code=201)
async def create_invoice_from_packing_lists(body: InvoiceFromPackingListsIn, db: DBSession, user: AuthUser):
    """Bill one or more packing lists (bundles) of a customer on one invoice."""
    user.require("sales.create")
    svc = SalesService(db)
    try:
        inv = await svc.create_invoice_from_packing_lists(body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=await _invoice_detail(db, svc, inv))


@router.post("/invoices", status_code=201)
async def create_invoice(body: InvoiceCreate, db: DBSession, user: AuthUser):
    user.require("sales.create")
    svc = SalesService(db)
    try:
        inv = await svc.create_invoice_from_delivery(body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=_invoice_out(inv))


@router.get("/invoices/{invoice_id}")
async def get_invoice(invoice_id: UUID, db: DBSession, user: AuthUser):
    user.require("sales.view")
    svc = SalesService(db)
    inv = await svc.get_invoice_full(invoice_id, user.company_id)
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return ApiResponse(success=True, data=await _invoice_detail(db, svc, inv))


# ── E-way bills ──────────────────────────────────────────────────────────────

def _ewb_out(bill) -> EwayBillOut:
    out = EwayBillOut.model_validate(bill)
    out.can_cancel = EwayBillService.can_cancel(bill)
    return out


async def _ewb_invoice(db, invoice_id: UUID, company_id):
    inv = (await db.execute(select(Invoice.id).where(Invoice.id == invoice_id, Invoice.company_id == company_id))).scalar()
    if inv is None:
        raise HTTPException(404, "Invoice not found")


@router.get("/invoices/{invoice_id}/eway-bill")
async def get_eway_bill(invoice_id: UUID, db: DBSession, user: AuthUser):
    """The invoice's e-way bills (the live one first), Part B as the invoice
    has it, and what would stop one being made."""
    user.require("sales.view")
    await _ewb_invoice(db, invoice_id, user.company_id)
    svc = EwayBillService(db)
    inv = await svc.invoice(invoice_id, user.company_id)
    defaults = svc.defaults(inv)
    check = await svc.check(invoice_id, user.company_id, {**defaults, "distance_km": 1}, business_today())
    bills = await svc.bills(invoice_id)
    return ApiResponse(success=True, data={
        "active": _ewb_out(next(b for b in bills if b.status == "generated")) if any(b.status == "generated" for b in bills) else None,
        "bills": [_ewb_out(b) for b in bills], "defaults": defaults, "provider": check["provider"],
        "problems": [p for p in check["problems"] if not p.startswith("Enter the distance")],
        "notices": check["notices"],
    })


@router.post("/invoices/{invoice_id}/eway-bill/check")
async def check_eway_bill(invoice_id: UUID, body: EwayBillPartB, db: DBSession, user: AuthUser):
    """What the e-way bill would send with these transport details, and what
    stops it or is worth knowing. Saves nothing."""
    user.require("sales.view")
    await _ewb_invoice(db, invoice_id, user.company_id)
    out = await EwayBillService(db).check(invoice_id, user.company_id, body.model_dump(), business_today())
    return ApiResponse(success=True, data=out)


@router.post("/invoices/{invoice_id}/eway-bill", status_code=201)
async def generate_eway_bill(invoice_id: UUID, body: EwayBillGenerateIn, db: DBSession, user: AuthUser):
    user.require("sales.edit")
    await _ewb_invoice(db, invoice_id, user.company_id)
    bill = await EwayBillService(db).generate(invoice_id, user.company_id, body.model_dump(), user.user_id, business_today())
    await db.commit()
    return ApiResponse(success=True, data=_ewb_out(bill),
                       message=f"E-way bill {bill.ewb_no} made" + (" (sample)" if bill.provider == "sample" else ""))


@router.post("/invoices/{invoice_id}/eway-bill/cancel")
async def cancel_eway_bill(invoice_id: UUID, body: EwayBillCancelIn, db: DBSession, user: AuthUser):
    user.require("sales.edit")
    await _ewb_invoice(db, invoice_id, user.company_id)
    bill = await EwayBillService(db).cancel(invoice_id, user.company_id, body.reason, body.remark)
    await db.commit()
    return ApiResponse(success=True, data=_ewb_out(bill), message=f"E-way bill {bill.ewb_no} cancelled")


# ── Price Lists (Phase 7) ──────────────────────────────────────────────────────
# Catalogue/customer-specific pricing — items always reference the real ERP
# Product/ProductVariant master, never a separate CRM-only product table.

async def _price_list_name_free(db, company_id, name: str, exclude_id=None) -> None:
    q = select(PriceList.id).where(PriceList.company_id == company_id, func.lower(PriceList.name) == name.lower())
    if exclude_id:
        q = q.where(PriceList.id != exclude_id)
    if (await db.execute(q)).first():
        raise HTTPException(409, f"A price list named “{name}” already exists")


async def _make_only_default(db, company_id, keep_id) -> None:
    """Only one price list is the default: marking one clears the rest."""
    others = (await db.execute(select(PriceList).where(
        PriceList.company_id == company_id, PriceList.is_default.is_(True), PriceList.id != keep_id,
    ))).scalars().all()
    for other in others:
        other.is_default = False


async def _check_price_item(db, company_id, item) -> None:
    """The variant must be the product's, the customer this company's, and the ranges in order."""
    if item.variant_id is not None:
        owner = (await db.execute(select(ProductVariant.product_id).where(ProductVariant.id == item.variant_id))).scalar_one_or_none()
        if owner != item.product_id:
            raise HTTPException(422, "That variant isn't one of the chosen product's variants")
    if item.customer_id is not None:
        ok = (await db.execute(select(Customer.id).where(Customer.id == item.customer_id, Customer.company_id == company_id))).scalar_one_or_none()
        if ok is None:
            raise HTTPException(404, "Customer not found")
    if item.max_quantity is not None and item.max_quantity < (item.min_quantity or 0):
        raise HTTPException(422, "Max qty can't be less than min qty")
    if item.valid_from and item.valid_to and item.valid_to < item.valid_from:
        raise HTTPException(422, "Valid to can't be before valid from")


@router.get("/price-lists")
async def list_price_lists(db: DBSession, user: AuthUser):
    user.require("master_data.view")
    result = await db.execute(
        select(PriceList, func.count(PriceListItem.id))
        .outerjoin(PriceListItem, PriceListItem.price_list_id == PriceList.id)
        .where(PriceList.company_id == user.company_id)
        .group_by(PriceList.id)
        .order_by(PriceList.name)
    )
    return ApiResponse(success=True, data=[
        PriceListOut(id=pl.id, name=pl.name, kind=pl.kind, is_default=pl.is_default,
                      valid_from=pl.valid_from, valid_to=pl.valid_to, item_count=count)
        for pl, count in result.all()
    ])


@router.post("/price-lists", status_code=201)
async def create_price_list(body: PriceListCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Price list name is required")
    await _price_list_name_free(db, user.company_id, name)
    pl = PriceList(company_id=user.company_id, name=name, kind=body.kind, is_default=body.is_default,
                    valid_from=body.valid_from, valid_to=body.valid_to)
    db.add(pl)
    await db.flush()
    if pl.is_default:
        await _make_only_default(db, user.company_id, pl.id)
    await db.commit()
    await db.refresh(pl)
    return ApiResponse(success=True, data=PriceListOut(
        id=pl.id, name=pl.name, kind=pl.kind, is_default=pl.is_default, valid_from=pl.valid_from, valid_to=pl.valid_to,
    ), message="Price list created")


@router.patch("/price-lists/{price_list_id}")
async def update_price_list(price_list_id: UUID, body: PriceListUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    result = await db.execute(select(PriceList).where(PriceList.id == price_list_id, PriceList.company_id == user.company_id))
    pl = result.scalar_one_or_none()
    if not pl:
        raise HTTPException(404, "Price list not found")
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name") is None:
        changes.pop("name", None)   # the name can't be cleared
    if changes.get("kind") is None:
        changes.pop("kind", None)
    if "name" in changes:
        await _price_list_name_free(db, user.company_id, changes["name"], exclude_id=pl.id)
    valid_from = changes.get("valid_from", pl.valid_from)
    valid_to = changes.get("valid_to", pl.valid_to)
    if valid_from and valid_to and valid_to < valid_from:
        raise HTTPException(422, "Valid to can't be before valid from")
    for field, val in changes.items():
        setattr(pl, field, val)
    if pl.is_default:
        await _make_only_default(db, user.company_id, pl.id)
    await db.commit()
    await db.refresh(pl)
    return ApiResponse(success=True, data=PriceListOut(
        id=pl.id, name=pl.name, kind=pl.kind, is_default=pl.is_default, valid_from=pl.valid_from, valid_to=pl.valid_to,
    ), message="Price list updated")


@router.delete("/price-lists/{price_list_id}")
async def delete_price_list(price_list_id: UUID, db: DBSession, user: AuthUser):
    user.require("master_data.delete")
    result = await db.execute(select(PriceList).where(PriceList.id == price_list_id, PriceList.company_id == user.company_id))
    pl = result.scalar_one_or_none()
    if not pl:
        raise HTTPException(404, "Price list not found")
    in_use = await db.execute(select(func.count(Customer.id)).where(Customer.price_list_id == price_list_id))
    if (in_use.scalar() or 0) > 0:
        raise HTTPException(409, "Cannot delete — this price list is assigned to existing customers")
    # Order forms and quotations record which list priced them; deleting the
    # list would wipe that from their history.
    used_by = (await db.execute(select(
        select(func.count(SalesOrder.id)).where(SalesOrder.price_list_id == price_list_id).scalar_subquery(),
        select(func.count(Quotation.id)).where(Quotation.price_list_id == price_list_id).scalar_subquery(),
    ))).one()
    if used_by[0] or used_by[1]:
        raise HTTPException(409, f"Cannot delete — {used_by[0]} order form(s) and {used_by[1]} quotation(s) were priced from this list")
    await db.delete(pl)
    await db.commit()
    return ApiResponse(success=True, message="Price list deleted")


async def _price_list_item_out(db, item: PriceListItem) -> PriceListItemOut:
    product = (await db.execute(select(Product.name).where(Product.id == item.product_id))).scalar_one_or_none()
    variant_sku = None
    if item.variant_id:
        variant_sku = (await db.execute(select(ProductVariant.sku).where(ProductVariant.id == item.variant_id))).scalar_one_or_none()
    customer_name = None
    if item.customer_id:
        customer_name = (await db.execute(select(Customer.legal_name).where(Customer.id == item.customer_id))).scalar_one_or_none()
    return PriceListItemOut(
        id=item.id, price_list_id=item.price_list_id, product_id=item.product_id, product_name=product,
        variant_id=item.variant_id, variant_sku=variant_sku, customer_id=item.customer_id, customer_name=customer_name,
        min_quantity=item.min_quantity, max_quantity=item.max_quantity, unit_price=item.unit_price,
        discount_pct=item.discount_pct, valid_from=item.valid_from, valid_to=item.valid_to,
    )


@router.get("/price-lists/{price_list_id}/items")
async def list_price_list_items(price_list_id: UUID, db: DBSession, user: AuthUser):
    user.require("master_data.view")
    pl_check = await db.execute(select(PriceList.id).where(PriceList.id == price_list_id, PriceList.company_id == user.company_id))
    if not pl_check.scalar_one_or_none():
        raise HTTPException(404, "Price list not found")
    result = await db.execute(select(PriceListItem).where(PriceListItem.price_list_id == price_list_id))
    items = result.scalars().all()
    return ApiResponse(success=True, data=[await _price_list_item_out(db, i) for i in items])


@router.post("/price-lists/{price_list_id}/items", status_code=201)
async def create_price_list_item(price_list_id: UUID, body: PriceListItemCreate, db: DBSession, user: AuthUser):
    user.require("master_data.create")
    pl_check = await db.execute(select(PriceList.id).where(PriceList.id == price_list_id, PriceList.company_id == user.company_id))
    if not pl_check.scalar_one_or_none():
        raise HTTPException(404, "Price list not found")
    item = PriceListItem(
        price_list_id=price_list_id, product_id=body.product_id, variant_id=body.variant_id,
        customer_id=body.customer_id, min_quantity=body.min_quantity, max_quantity=body.max_quantity,
        unit_price=body.unit_price, discount_pct=body.discount_pct,
        valid_from=body.valid_from, valid_to=body.valid_to,
    )
    await _check_price_item(db, user.company_id, item)
    db.add(item)
    await db.flush()
    db.add(PriceHistory(
        company_id=user.company_id, product_id=item.product_id, variant_id=item.variant_id,
        price_list_item_id=item.id, old_price=None, new_price=item.unit_price,
        changed_by=user.user_id, changed_at=_now(),
    ))
    await db.commit()
    return ApiResponse(success=True, data=await _price_list_item_out(db, item), message="Price added")


@router.patch("/price-lists/items/{item_id}")
async def update_price_list_item(item_id: UUID, body: PriceListItemUpdate, db: DBSession, user: AuthUser):
    user.require("master_data.edit")
    result = await db.execute(
        select(PriceListItem).join(PriceList, PriceList.id == PriceListItem.price_list_id)
        .where(PriceListItem.id == item_id, PriceList.company_id == user.company_id)
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(404, "Price list item not found")
    old_price = item.unit_price
    changes = body.model_dump(exclude_unset=True)
    for required in ("product_id", "unit_price", "min_quantity", "discount_pct"):
        if required in changes and changes[required] is None:
            changes.pop(required)   # these can't be cleared, only changed
    for field, val in changes.items():
        setattr(item, field, val)
    await _check_price_item(db, user.company_id, item)
    if item.unit_price != old_price:
        db.add(PriceHistory(
            company_id=user.company_id, product_id=item.product_id, variant_id=item.variant_id,
            price_list_item_id=item.id, old_price=old_price, new_price=item.unit_price,
            changed_by=user.user_id, changed_at=_now(),
        ))
    await db.commit()
    return ApiResponse(success=True, data=await _price_list_item_out(db, item), message="Price updated")


@router.delete("/price-lists/items/{item_id}")
async def delete_price_list_item(item_id: UUID, db: DBSession, user: AuthUser):
    user.require("master_data.delete")
    result = await db.execute(
        select(PriceListItem).join(PriceList, PriceList.id == PriceListItem.price_list_id)
        .where(PriceListItem.id == item_id, PriceList.company_id == user.company_id)
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(404, "Price list item not found")
    await db.delete(item)
    await db.commit()
    return ApiResponse(success=True, message="Price removed")


@router.get("/price-lists/resolve")
async def resolve_price(
    db: DBSession, user: AuthUser,
    product_id: UUID, variant_id: UUID | None = None, customer_id: UUID | None = None,
    quantity: Decimal = Decimal("1"), on_date: date | None = None, price_list_id: UUID | None = None,
):
    user.require("master_data.view")
    result = await PricingService(db).get_price(
        company_id=user.company_id, product_id=product_id, variant_id=variant_id,
        customer_id=customer_id, quantity=quantity, on_date=on_date or business_today(),
        price_list_id=price_list_id,
    )
    return ApiResponse(success=True, data=PriceResolveOut(
        unit_price=result.unit_price, discount_pct=result.discount_pct,
        discount_amount=result.discount_amount, taxable_amount=result.taxable_amount, source=result.source,
    ))


@router.get("/price-history")
async def get_price_history(db: DBSession, user: AuthUser, product_id: UUID, variant_id: UUID | None = None):
    user.require("master_data.view")
    filters = [PriceHistory.company_id == user.company_id, PriceHistory.product_id == product_id]
    if variant_id:
        filters.append(PriceHistory.variant_id == variant_id)
    result = await db.execute(
        select(PriceHistory, User.full_name)
        .outerjoin(User, User.id == PriceHistory.changed_by)
        .where(*filters)
        .order_by(PriceHistory.changed_at.desc())
        .limit(100)
    )
    rows = [
        PriceHistoryOut(
            id=h.id, product_id=h.product_id, variant_id=h.variant_id,
            old_price=h.old_price, new_price=h.new_price, changed_by_name=name, changed_at=h.changed_at,
        )
        for h, name in result.all()
    ]
    await attach_skus(db, rows)
    return ApiResponse(success=True, data=rows)

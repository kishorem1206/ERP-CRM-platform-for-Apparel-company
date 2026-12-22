"""Retail order flow: orders (with advances), packing lists, and invoices
made from packing lists. See services/retail_orders.py for the rules."""
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.v1.deps import AuthUser, DBSession
from app.api.v1.endpoints.retail import _invoice_full
from app.models.retail import RetailInvoice, RetailOrder, RetailPackingList
from app.schemas.base import ApiResponse, PaginatedMeta
from app.schemas.retail import (
    RetailAdvanceRefund, RetailBillPreview, RetailInvoiceFromPacking, RetailOrderAdvanceIn, RetailOrderAdvanceOut,
    RetailOrderClose, RetailOrderCreate, RetailOrderLineOut, RetailOrderListOut, RetailOrderOut, RetailPackingCreate,
    RetailPackingItemOut, RetailPackingOut, RetailPaymentCancel,
)
from app.services.retail_orders import RetailOrderService, advance_available

router = APIRouter(prefix="/retail", tags=["retail"])
ZERO = Decimal("0")


def _advance_out(a) -> RetailOrderAdvanceOut:
    out = RetailOrderAdvanceOut.model_validate(a)
    out.available = advance_available(a)
    return out


async def _order_out(db, o: RetailOrder) -> RetailOrderOut:
    packs = (await db.execute(
        select(RetailPackingList.id, RetailPackingList.packing_number, RetailPackingList.packing_date,
               RetailPackingList.status, RetailPackingList.invoice_id, RetailInvoice.invoice_number)
        .outerjoin(RetailInvoice, RetailInvoice.id == RetailPackingList.invoice_id)
        .where(RetailPackingList.order_id == o.id).order_by(RetailPackingList.packing_date, RetailPackingList.packing_number)
    )).all()
    items = []
    for i in o.items:
        line = RetailOrderLineOut.model_validate(i)
        line.pending_qty = ZERO if o.status in ("cancelled", "completed") else max(i.quantity - i.packed_qty, ZERO)
        items.append(line)
    return RetailOrderOut(
        id=o.id, order_number=o.order_number, customer_id=o.customer_id,
        customer_name=o.customer.name if o.customer else None, customer_mobile=o.customer.mobile if o.customer else None,
        order_date=o.order_date, due_date=o.due_date, status=o.status, ship_to=o.ship_to,
        transport_name=o.transport_name, destination=o.destination, closed_short_at=o.closed_short_at,
        closed_short_reason=o.closed_short_reason, cancel_reason=o.cancel_reason,
        discount_approved=o.discount_approved_by is not None, created_at=o.created_at,
        bill_discount_pct=o.bill_discount_pct, gross_amount=o.gross_amount, discount_amount=o.discount_amount,
        taxable_amount=o.taxable_amount, cgst_amount=o.cgst_amount, sgst_amount=o.sgst_amount,
        round_off=o.round_off, total_amount=o.total_amount, notes=o.notes,
        total_qty=sum((i.quantity for i in o.items), ZERO), packed_qty=sum((i.packed_qty for i in o.items), ZERO),
        advance_total=sum((a.amount for a in o.advances if a.status == "active"), ZERO),
        advance_available=sum((advance_available(a) for a in o.advances), ZERO),
        items=items, advances=[_advance_out(a) for a in o.advances],
        packing_lists=[{"id": p.id, "packing_number": p.packing_number, "packing_date": p.packing_date,
                        "status": p.status, "invoice_id": p.invoice_id, "invoice_number": p.invoice_number} for p in packs],
    )


def _order_row(o: RetailOrder) -> RetailOrderListOut:
    return RetailOrderListOut(
        id=o.id, order_number=o.order_number, customer_name=o.customer.name if o.customer else None,
        customer_mobile=o.customer.mobile if o.customer else None, order_date=o.order_date, due_date=o.due_date,
        status=o.status, total_amount=o.total_amount, total_qty=sum((i.quantity for i in o.items), ZERO),
        packed_qty=sum((i.packed_qty for i in o.items), ZERO),
        advance_available=sum((advance_available(a) for a in o.advances), ZERO),
    )


async def _packing_out(db, p: RetailPackingList) -> RetailPackingOut:
    from app.models.retail import RetailOrderItem
    prices = {}
    if p.items:
        rows = (await db.execute(select(RetailOrderItem).where(
            RetailOrderItem.id.in_([i.order_item_id for i in p.items])))).scalars().all()
        prices = {r.id: r for r in rows}
    value = ZERO
    order = p.order
    for it in p.items:
        oi = prices.get(it.order_item_id)
        if oi and oi.quantity:
            value += oi.net_amount * it.quantity / oi.quantity
    invoice_number = None
    if p.invoice_id:
        invoice_number = (await db.execute(select(RetailInvoice.invoice_number).where(RetailInvoice.id == p.invoice_id))).scalar()
    return RetailPackingOut(
        id=p.id, packing_number=p.packing_number, order_id=p.order_id, order_number=order.order_number if order else None,
        customer_id=p.customer_id, customer_name=p.customer.name if p.customer else None,
        customer_mobile=p.customer.mobile if p.customer else None, packing_date=p.packing_date, status=p.status,
        box_count=p.box_count, transporter=p.transporter, lr_number=p.lr_number, vehicle_number=p.vehicle_number,
        destination=p.destination, notes=p.notes, invoice_id=p.invoice_id, invoice_number=invoice_number,
        cancel_reason=p.cancel_reason, created_at=p.created_at,
        total_qty=sum((i.quantity for i in p.items), ZERO), value=value.quantize(Decimal("0.01")),
        items=[RetailPackingItemOut.model_validate(i) for i in p.items],
    )


# ── Orders ────────────────────────────────────────────────────────────────────

@router.get("/orders")
async def list_orders(
    db: DBSession, user: AuthUser, search: str | None = Query(None, max_length=100), status: str | None = None,
    customer_id: UUID | None = None, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("retail.view")
    rows, total = await RetailOrderService(db).list_orders(
        user.company_id, search=search, status=status, customer_id=customer_id, page=page, page_size=page_size)
    return ApiResponse(success=True, data=[_order_row(o) for o in rows],
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.post("/orders", status_code=201)
async def create_order(body: RetailOrderCreate, db: DBSession, user: AuthUser):
    user.require("retail.create")
    o = await RetailOrderService(db).save_order(
        body, user.company_id, user.user_id, user.has_permission("retail.discount_approve"))
    return ApiResponse(success=True, data=await _order_out(db, o), message=f"Order {o.order_number} saved")


@router.get("/orders/{order_id}")
async def get_order(order_id: UUID, db: DBSession, user: AuthUser):
    user.require("retail.view")
    o = await RetailOrderService(db).get_order(order_id, user.company_id)
    if not o:
        raise HTTPException(404, "Order not found")
    return ApiResponse(success=True, data=await _order_out(db, o))


@router.put("/orders/{order_id}")
async def update_order(order_id: UUID, body: RetailOrderCreate, db: DBSession, user: AuthUser):
    user.require("retail.create")
    o = await RetailOrderService(db).save_order(
        body, user.company_id, user.user_id, user.has_permission("retail.discount_approve"), order_id=order_id)
    if not o:
        raise HTTPException(404, "Order not found")
    return ApiResponse(success=True, data=await _order_out(db, o), message="Order updated")


@router.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: UUID, body: RetailOrderClose, db: DBSession, user: AuthUser):
    user.require("retail.create")
    o = await RetailOrderService(db).cancel_order(order_id, body.reason, body.refund_mode, user.company_id, user.user_id)
    if not o:
        raise HTTPException(404, "Order not found")
    return ApiResponse(success=True, data=await _order_out(db, o), message=f"Order {o.order_number} cancelled")


@router.post("/orders/{order_id}/close-short")
async def close_order_short(order_id: UUID, body: RetailOrderClose, db: DBSession, user: AuthUser):
    user.require("retail.create")
    o = await RetailOrderService(db).close_short(order_id, body.reason, user.company_id)
    if not o:
        raise HTTPException(404, "Order not found")
    return ApiResponse(success=True, data=await _order_out(db, o), message=f"Order {o.order_number} closed")


@router.post("/orders/{order_id}/advances", status_code=201)
async def add_order_advance(order_id: UUID, body: RetailOrderAdvanceIn, db: DBSession, user: AuthUser):
    user.require("retail.collect")
    o = await RetailOrderService(db).add_advance(order_id, body, user.company_id, user.user_id)
    if not o:
        raise HTTPException(404, "Order not found")
    return ApiResponse(success=True, data=await _order_out(db, o), message="Advance recorded")


@router.post("/order-advances/{advance_id}/refund")
async def refund_order_advance(advance_id: UUID, body: RetailAdvanceRefund, db: DBSession, user: AuthUser):
    user.require("retail.collect")
    adv = await RetailOrderService(db).refund_advance(advance_id, body.amount, body.mode, user.company_id)
    return ApiResponse(success=True, data=_advance_out(adv), message="Advance refunded")


@router.post("/order-advances/{advance_id}/cancel")
async def cancel_order_advance(advance_id: UUID, body: RetailPaymentCancel, db: DBSession, user: AuthUser):
    user.require("retail.manage")
    adv = await RetailOrderService(db).cancel_advance(advance_id, body.reason, user.company_id)
    return ApiResponse(success=True, data=_advance_out(adv), message="Advance cancelled")


# ── Packing lists ─────────────────────────────────────────────────────────────

@router.get("/packing-lists")
async def list_packing_lists(
    db: DBSession, user: AuthUser, search: str | None = Query(None, max_length=100), status: str | None = None,
    customer_id: UUID | None = None, order_id: UUID | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("retail.view")
    rows, total = await RetailOrderService(db).list_packing_lists(
        user.company_id, search=search, status=status, customer_id=customer_id, order_id=order_id,
        page=page, page_size=page_size)
    return ApiResponse(success=True, data=[await _packing_out(db, p) for p in rows],
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.post("/packing-lists", status_code=201)
async def create_packing_list(body: RetailPackingCreate, db: DBSession, user: AuthUser):
    user.require("retail.create")
    p = await RetailOrderService(db).create_packing_list(body, user.company_id, user.user_id)
    return ApiResponse(success=True, data=await _packing_out(db, p), message=f"Packing list {p.packing_number} saved")


@router.get("/packing-lists/{packing_id}")
async def get_packing_list(packing_id: UUID, db: DBSession, user: AuthUser):
    user.require("retail.view")
    p = await RetailOrderService(db).get_packing_list(packing_id, user.company_id)
    if not p:
        raise HTTPException(404, "Packing list not found")
    return ApiResponse(success=True, data=await _packing_out(db, p))


@router.post("/packing-lists/{packing_id}/cancel")
async def cancel_packing_list(packing_id: UUID, body: RetailPaymentCancel, db: DBSession, user: AuthUser):
    user.require("retail.create")
    p = await RetailOrderService(db).cancel_packing_list(packing_id, body.reason, user.company_id, user.user_id)
    if not p:
        raise HTTPException(404, "Packing list not found")
    return ApiResponse(success=True, data=await _packing_out(db, p), message=f"{p.packing_number} cancelled — stock put back")


# ── Invoice from packing lists ────────────────────────────────────────────────

@router.post("/packing-lists/invoice/preview")
async def preview_invoice_from_packing(body: RetailInvoiceFromPacking, db: DBSession, user: AuthUser):
    """What the invoice comes to (order prices, then coupon, points, round off)
    and how much of the orders' advances it will use."""
    user.require("retail.create")
    svc = RetailOrderService(db)
    lines, totals, advance = await svc.invoice_from_packing_lists(body, user.company_id, user.user_id, preview=True)
    b = totals.pop("_benefits")
    total = totals["total_amount"]
    return ApiResponse(success=True, data={
        **RetailBillPreview(
            gross_amount=totals["gross_amount"], discount_amount=totals["discount_amount"],
            coupon_code=b["coupon"].code if b["coupon"] else None, coupon_discount=b["coupon_discount"],
            points_redeemed=b["points_redeemed"], points_discount=b["points_discount"],
            taxable_amount=totals["taxable_amount"], cgst_amount=totals["cgst_amount"], sgst_amount=totals["sgst_amount"],
            round_off=totals["round_off"], total_amount=total, points_earned=b["points_earned"],
            lines=[{"net_amount": l["net_amount"], "description": l["description"]} for l in lines],
        ).model_dump(),
        "advance_available": advance, "advance_used": min(advance, total), "balance_after_advance": max(total - advance, ZERO),
    })


@router.post("/packing-lists/invoice", status_code=201)
async def invoice_from_packing(body: RetailInvoiceFromPacking, db: DBSession, user: AuthUser):
    user.require("retail.create")
    inv = await RetailOrderService(db).invoice_from_packing_lists(body, user.company_id, user.user_id)
    return ApiResponse(success=True, data=await _invoice_full(db, inv), message=f"Invoiced as {inv.invoice_number}")

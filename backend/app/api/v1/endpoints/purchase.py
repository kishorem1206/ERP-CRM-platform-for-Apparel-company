"""Purchase module endpoints: vendors, purchase orders, GRNs."""
from uuid import UUID

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select

from app.api.v1.deps import AuthUser, DBSession
from app.models.purchase import PurchaseOrder, PurchaseEntry, Vendor
from app.models.master import Unit
from app.models.user import User
from app.schemas.base import ApiResponse, PaginatedMeta
from app.schemas.purchase import (
    PurchaseEntryUpdate,
    PurchaseEntryCreate, PurchaseEntryOut,
    POCloseRequest, PurchaseOrderCreate, PurchaseOrderEdit, PurchaseOrderOut, PurchaseOrderUpdate,
    VendorCreate, VendorOut, VendorTypeCreate, VendorUpdate,
    GRNItemOut, POItemOut,
)
from app.services.payables import debited_by_entry
from app.services.purchase import PurchaseService
from app.services.sku import attach_skus

router = APIRouter(prefix="/purchase", tags=["purchase"])


def _vendor_out(v: Vendor) -> VendorOut:
    return VendorOut.model_validate(v)


def _po_out(po: PurchaseOrder) -> PurchaseOrderOut:
    return PurchaseOrderOut(
        id=po.id,
        po_number=po.po_number,
        vendor_id=po.vendor_id,
        vendor_name=po.vendor.name if po.vendor else None,
        warehouse_id=po.warehouse_id,
        order_date=po.order_date,
        expected_date=po.expected_date,
        status=po.status,
        taxable_amount=po.taxable_amount,
        cgst_amount=po.cgst_amount,
        sgst_amount=po.sgst_amount,
        igst_amount=po.igst_amount,
        total_amount=po.total_amount,
        notes=po.notes,
        terms=po.terms,
        approved_by=po.approved_by,
        approved_at=po.approved_at,
        close_reason=po.close_reason,
        close_requested_at=po.close_requested_at,
        closed_at=po.closed_at,
        items=[POItemOut.model_validate(i) for i in po.items],
    )


async def _po_detail(db, po: PurchaseOrder) -> PurchaseOrderOut:
    """The PO with its lines' product and unit names, and who asked to close
    it and who closed it — so the PO page needs no other lists to read it."""
    out = _po_out(po)
    await attach_skus(db, out.items)
    units = dict((await db.execute(
        select(Unit.id, Unit.abbreviation).where(Unit.id.in_({i.unit_id for i in out.items}))
    )).all()) if out.items else {}
    for item in out.items:
        item.unit_name = units.get(item.unit_id)
    ids = {i for i in (po.close_requested_by, po.closed_by) if i}
    if ids:
        names = dict((await db.execute(
            select(User.id, func.coalesce(User.full_name, User.email)).where(User.id.in_(ids))
        )).all())
        out.close_requested_by_name = names.get(po.close_requested_by)
        out.closed_by_name = names.get(po.closed_by)
    return out


async def _po_list_out(db, orders) -> list[PurchaseOrderOut]:
    outs = [_po_out(po) for po in orders]
    await attach_skus(db, [i for o in outs for i in o.items])
    return outs


async def _entry_detail(db, e: PurchaseEntry) -> PurchaseEntryOut:
    return (await _entries_out(db, [e]))[0]


async def _entries_out(db, entries) -> list[PurchaseEntryOut]:
    """GRNs with each line's product name and SKU, so the GRN pages don't
    have to look products up in a partial list of their own."""
    outs = [_entry_out(e) for e in entries]
    debited = await debited_by_entry(db, [e.id for e in entries])
    for o in outs:   # what's owed also comes down by debit notes
        o.balance_amount -= debited.get(o.id, 0)
    await attach_skus(db, [i for o in outs for i in o.items])
    return outs


def _entry_out(e: PurchaseEntry) -> PurchaseEntryOut:
    return PurchaseEntryOut(
        id=e.id,
        entry_number=e.entry_number,
        purchase_order_id=e.purchase_order_id,
        vendor_id=e.vendor_id,
        vendor_name=e.vendor.name if e.vendor else None,
        warehouse_id=e.warehouse_id,
        entry_date=e.entry_date,
        invoice_number=e.invoice_number,
        invoice_date=e.invoice_date,
        status=e.status,
        taxable_amount=e.taxable_amount,
        cgst_amount=e.cgst_amount or 0,
        sgst_amount=e.sgst_amount or 0,
        igst_amount=e.igst_amount or 0,
        intrastate=e.intrastate,
        total_amount=e.total_amount,
        paid_amount=e.paid_amount or 0,
        # Worked out, not read: older GRNs never had their balance stored.
        balance_amount=(e.total_amount or 0) - (e.paid_amount or 0),
        payment_status=e.payment_status,
        notes=e.notes,
        items=[GRNItemOut.model_validate(i) for i in e.items],
    )


# ── Vendors ─────────────────────────────────────────────────────────────────

@router.get("/vendor-types")
async def list_vendor_types(db: DBSession, user: AuthUser):
    user.require("purchase.view")
    return ApiResponse(success=True, data=await PurchaseService(db).list_vendor_types(user.company_id))


@router.post("/vendor-types", status_code=201)
async def create_vendor_type(body: VendorTypeCreate, db: DBSession, user: AuthUser):
    user.require("purchase.create")
    created = await PurchaseService(db).create_vendor_type(body.name, user.company_id)
    return ApiResponse(success=True, data=created, message="Vendor type added")


@router.get("/vendors")
async def list_vendors(
    db: DBSession,
    user: AuthUser,
    active_only: bool = True,
    vendor_type: str | None = None,
    search: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=1000),
):
    user.require("purchase.view")
    svc = PurchaseService(db)
    vendors, total = await svc.list_vendors(
        user.company_id, active_only=active_only, vendor_type=vendor_type,
        search=search, page=page, page_size=page_size,
    )
    return ApiResponse(
        success=True,
        data=[_vendor_out(v) for v in vendors],
        meta=PaginatedMeta(page=page, page_size=page_size, total=total),
    )


@router.post("/vendors", status_code=201)
async def create_vendor(body: VendorCreate, db: DBSession, user: AuthUser):
    user.require("purchase.create")
    svc = PurchaseService(db)

    # One vendor per code, ignoring case and spaces at the ends.
    existing = await db.execute(
        select(Vendor.id).where(Vendor.company_id == user.company_id,
                                func.lower(func.trim(Vendor.code)) == body.code.lower())
    )
    if existing.first():
        raise HTTPException(409, f"Vendor code '{body.code}' already exists")

    vendor = await svc.create_vendor(body, user.company_id, user.user_id)
    return ApiResponse(success=True, data=_vendor_out(vendor))


@router.get("/vendors/{vendor_id}")
async def get_vendor(vendor_id: UUID, db: DBSession, user: AuthUser):
    user.require("purchase.view")
    svc = PurchaseService(db)
    vendor = await svc.get_vendor(vendor_id, user.company_id)
    if not vendor:
        raise HTTPException(404, "Vendor not found")
    return ApiResponse(success=True, data=_vendor_out(vendor))


@router.patch("/vendors/{vendor_id}")
async def update_vendor(vendor_id: UUID, body: VendorUpdate, db: DBSession, user: AuthUser):
    user.require("purchase.edit")
    svc = PurchaseService(db)
    vendor = await svc.update_vendor(vendor_id, body, user.company_id)
    if not vendor:
        raise HTTPException(404, "Vendor not found")
    return ApiResponse(success=True, data=_vendor_out(vendor))


# ── Purchase Orders ──────────────────────────────────────────────────────────

@router.get("/last-rate")
async def last_rate(product_id: UUID, db: DBSession, user: AuthUser, vendor_id: UUID | None = None):
    """Suggested rate for a product: latest from this vendor, any vendor, or its cost price."""
    user.require("purchase.view")
    return ApiResponse(success=True, data=await PurchaseService(db).last_rate(user.company_id, product_id, vendor_id))


PO_STATUSES = Literal["draft", "approved", "partial", "received", "close_requested", "closed", "cancelled"]
GRN_STATUSES = Literal["draft", "confirmed", "posted", "cancelled"]


@router.get("/orders")
async def list_purchase_orders(
    db: DBSession,
    user: AuthUser,
    status: PO_STATUSES | None = None,
    vendor_id: UUID | None = None,
    search: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    """POs, newest first; `search` matches the PO number or the vendor's name."""
    user.require("purchase.view")
    svc = PurchaseService(db)
    orders, total = await svc.list_purchase_orders(
        user.company_id, status=status, vendor_id=vendor_id, page=page, page_size=page_size, search=search,
    )
    return ApiResponse(
        success=True,
        data=await _po_list_out(db, orders),
        meta=PaginatedMeta(page=page, page_size=page_size, total=total),
    )


@router.post("/orders", status_code=201)
async def create_purchase_order(body: PurchaseOrderCreate, db: DBSession, user: AuthUser):
    user.require("purchase.create")
    if not body.items:
        raise HTTPException(400, "Purchase order must have at least one item")
    svc = PurchaseService(db)
    po = await svc.create_purchase_order(body, user.company_id, user.user_id)
    return ApiResponse(success=True, data=await _po_detail(db, po))


@router.get("/orders/{po_id}")
async def get_purchase_order(po_id: UUID, db: DBSession, user: AuthUser):
    user.require("purchase.view")
    svc = PurchaseService(db)
    po = await svc.get_purchase_order(po_id, user.company_id)
    if not po:
        raise HTTPException(404, "Purchase order not found")
    return ApiResponse(success=True, data=await _po_detail(db, po))


@router.patch("/orders/{po_id}")
async def update_purchase_order(po_id: UUID, body: PurchaseOrderUpdate, db: DBSession, user: AuthUser):
    user.require("purchase.edit")
    svc = PurchaseService(db)
    po = await svc.update_purchase_order(po_id, body, user.company_id)
    if not po:
        raise HTTPException(400, "Purchase order not found or not in draft status")
    return ApiResponse(success=True, data=await _po_detail(db, po))


@router.put("/orders/{po_id}")
async def edit_purchase_order(po_id: UUID, body: PurchaseOrderEdit, db: DBSession, user: AuthUser):
    """Edit a whole PO (vendor, dates, lines) while nothing is received against it."""
    user.require("purchase.edit")
    po = await PurchaseService(db).edit_purchase_order(
        po_id, body, user.company_id, user.user_id, user.has_permission("purchase.approve"))
    if not po:
        raise HTTPException(404, "Purchase order not found")
    message = "PO updated" if po.status != "draft" else "PO updated — it needs approval again"
    return ApiResponse(success=True, data=await _po_detail(db, po), message=message)


@router.delete("/orders/{po_id}")
async def delete_purchase_order(po_id: UUID, db: DBSession, user: AuthUser):
    user.require("purchase.delete")
    if not await PurchaseService(db).delete_purchase_order(po_id, user.company_id, user.user_id):
        raise HTTPException(404, "Purchase order not found")
    return ApiResponse(success=True, data=None, message="PO deleted")


@router.post("/orders/{po_id}/approve")
async def approve_purchase_order(po_id: UUID, db: DBSession, user: AuthUser):
    user.require("purchase.approve")
    svc = PurchaseService(db)
    po = await svc.approve_purchase_order(po_id, user.company_id, user.user_id)
    if not po:
        raise HTTPException(400, "Purchase order not found or not in draft status")
    return ApiResponse(success=True, data=await _po_detail(db, po))


@router.post("/orders/{po_id}/cancel")
async def cancel_purchase_order(po_id: UUID, db: DBSession, user: AuthUser):
    user.require("purchase.edit")
    svc = PurchaseService(db)
    po = await svc.cancel_purchase_order(po_id, user.company_id)
    if not po:
        raise HTTPException(400, "Purchase order cannot be cancelled in its current status")
    return ApiResponse(success=True, data=await _po_detail(db, po))


@router.post("/orders/{po_id}/close")
async def close_purchase_order(po_id: UUID, body: POCloseRequest, db: DBSession, user: AuthUser):
    """Close a PO. Within every line's tolerance it closes; otherwise it goes
    to an admin for approval (an admin's own close goes straight through)."""
    user.require("purchase.edit")
    svc = PurchaseService(db)
    po = await svc.close_purchase_order(
        po_id, user.company_id, user.user_id, body.reason, user.has_permission("purchase.po_close_approve"),
    )
    if not po:
        raise HTTPException(404, "Purchase order not found")
    message = "PO closed" if po.status == "closed" else "Sent to an admin to approve closing"
    return ApiResponse(success=True, data=await _po_detail(db, po), message=message)


@router.post("/orders/{po_id}/close/approve")
async def approve_po_close(po_id: UUID, db: DBSession, user: AuthUser):
    user.require("purchase.po_close_approve")
    svc = PurchaseService(db)
    po = await svc.decide_po_close(po_id, user.company_id, user.user_id, approve=True)
    if not po:
        raise HTTPException(404, "Purchase order not found")
    return ApiResponse(success=True, data=await _po_detail(db, po), message="PO closed")


@router.post("/orders/{po_id}/close/reject")
async def reject_po_close(po_id: UUID, body: POCloseRequest, db: DBSession, user: AuthUser):
    user.require("purchase.po_close_approve")
    svc = PurchaseService(db)
    po = await svc.decide_po_close(po_id, user.company_id, user.user_id, approve=False, reason=body.reason)
    if not po:
        raise HTTPException(404, "Purchase order not found")
    return ApiResponse(success=True, data=await _po_detail(db, po), message="Close request rejected — PO reopened")


# ── Purchase Entries (GRN) ───────────────────────────────────────────────────

@router.get("/entries")
async def list_purchase_entries(
    db: DBSession,
    user: AuthUser,
    status: GRN_STATUSES | None = None,
    vendor_id: UUID | None = None,
    search: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    """GRNs, newest first; `search` matches the GRN number, the vendor's invoice number or the vendor's name."""
    user.require("purchase.view")
    svc = PurchaseService(db)
    entries, total = await svc.list_purchase_entries(
        user.company_id, status=status, vendor_id=vendor_id, page=page, page_size=page_size, search=search,
    )
    return ApiResponse(
        success=True,
        data=await _entries_out(db, entries),
        meta=PaginatedMeta(page=page, page_size=page_size, total=total),
    )


@router.post("/entries", status_code=201)
async def create_purchase_entry(body: PurchaseEntryCreate, db: DBSession, user: AuthUser):
    user.require("purchase.create")
    if not body.items:
        raise HTTPException(400, "Purchase entry must have at least one item")
    svc = PurchaseService(db)
    entry = await svc.create_purchase_entry(body, user.company_id, user.user_id)
    return ApiResponse(success=True, data=await _entry_detail(db, entry))


@router.put("/entries/{entry_id}")
async def update_purchase_entry(entry_id: UUID, body: PurchaseEntryUpdate, db: DBSession, user: AuthUser):
    """Correct a saved GRN (admin only by default)."""
    user.require("purchase.grn_edit")
    entry = await PurchaseService(db).update_purchase_entry(entry_id, body, user.company_id, user.user_id)
    if not entry:
        raise HTTPException(404, "Purchase entry not found")
    return ApiResponse(success=True, data=await _entry_detail(db, entry), message="GRN updated")


@router.delete("/entries/{entry_id}")
async def delete_purchase_entry(entry_id: UUID, db: DBSession, user: AuthUser):
    """Delete a GRN whose stock hasn't been used, paid for or reserved yet."""
    user.require("purchase.delete")
    if not await PurchaseService(db).delete_purchase_entry(entry_id, user.company_id, user.user_id):
        raise HTTPException(404, "Purchase entry not found")
    return ApiResponse(success=True, data=None, message="GRN deleted")


@router.get("/entries/{entry_id}")
async def get_purchase_entry(entry_id: UUID, db: DBSession, user: AuthUser):
    user.require("purchase.view")
    svc = PurchaseService(db)
    entry = await svc.get_purchase_entry(entry_id, user.company_id)
    if not entry:
        raise HTTPException(404, "Purchase entry not found")
    return ApiResponse(success=True, data=await _entry_detail(db, entry))

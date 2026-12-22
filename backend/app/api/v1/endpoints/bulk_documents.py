"""Bulk PDF download: many bills, invoices, packing lists, challans or order
forms at once, picked with filters (customer, agent, dates, amount, status).

Each document is printed exactly as its own PDF button prints it, then the
lot is merged into one PDF (to print) or packed into a ZIP (one file each).
"""
import io
import re
import zipfile
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pypdf import PdfWriter
from sqlalchemy import func, or_, select

from app.api.v1.deps import AuthUser, DBSession
from app.api.v1.endpoints import documents as docs
from app.api.v1.endpoints.sales import get_packing_slip
from app.models.retail import (
    RetailCustomer, RetailEstimate, RetailInvoice, RetailOrder, RetailPackingItem, RetailPackingList, RetailPayment,
    RetailReturn,
)
from app.models.sales import Customer, Delivery, DeliveryItem, Invoice, SalesOrder
from app.models.user import User

router = APIRouter(prefix="/documents/bulk", tags=["documents"])

Kind = Literal["invoices", "packing-lists", "delivery-challans", "order-forms",
               "retail-bills", "retail-estimates", "retail-returns", "retail-receipts",
               "retail-orders", "retail-packing-lists"]
MAX_DOCUMENTS = 100

# kind -> (label, permission)
KINDS: dict[str, tuple[str, str]] = {
    "invoices": ("Invoices", "sales.view"),
    "packing-lists": ("PackingLists", "sales.view"),
    "delivery-challans": ("DeliveryChallans", "sales.view"),
    "order-forms": ("OrderForms", "sales.view"),
    "retail-bills": ("RetailBills", "retail.view"),
    "retail-estimates": ("RetailEstimates", "retail.view"),
    "retail-returns": ("RetailReturns", "retail.view"),
    "retail-receipts": ("RetailReceipts", "retail.view"),
    "retail-orders": ("RetailOrders", "retail.view"),
    "retail-packing-lists": ("RetailPackingLists", "retail.view"),
}
RETAIL = {"retail-bills", "retail-estimates", "retail-returns", "retail-receipts", "retail-orders", "retail-packing-lists"}


def _query(kind: str, company_id: UUID, *, customer_id, agent_id, from_date, to_date,
           min_amount, max_amount, status, search):
    """(id, number) of the matching documents, oldest first."""
    if kind == "invoices":
        m, number, day, amount = Invoice, Invoice.invoice_number, Invoice.invoice_date, Invoice.total_amount
        q = select(m.id, number).where(m.company_id == company_id)
        if agent_id:
            q = q.where(m.agent_id == agent_id)
    elif kind == "order-forms":
        m, number, day, amount = SalesOrder, SalesOrder.order_number, SalesOrder.order_date, SalesOrder.total_amount
        q = select(m.id, number).where(m.company_id == company_id)
        if agent_id:
            q = q.where(m.agent_id == agent_id)
        if search:
            q = q.where(or_(number.ilike(f"%{search}%"), m.customer_po_number.ilike(f"%{search}%")))
            search = None
    elif kind in ("packing-lists", "delivery-challans"):
        m, number, day = Delivery, Delivery.delivery_number, Delivery.delivery_date
        amount = (select(func.coalesce(func.sum(DeliveryItem.total_amount), 0))
                  .where(DeliveryItem.delivery_id == Delivery.id).scalar_subquery())
        q = select(m.id, number).where(m.company_id == company_id)
        if agent_id:
            q = q.join(SalesOrder, SalesOrder.id == Delivery.sales_order_id).where(SalesOrder.agent_id == agent_id)
    elif kind == "retail-estimates":
        m, number, day, amount = RetailEstimate, RetailEstimate.estimate_number, RetailEstimate.estimate_date, RetailEstimate.total_amount
        q = select(m.id, number).where(m.company_id == company_id)
    elif kind == "retail-returns":
        m, number, day, amount = RetailReturn, RetailReturn.return_number, RetailReturn.return_date, RetailReturn.return_amount
        q = select(m.id, number).where(m.company_id == company_id)
        if status:   # returns have no status of their own
            status = None
    elif kind == "retail-orders":
        m, number, day, amount = RetailOrder, RetailOrder.order_number, RetailOrder.order_date, RetailOrder.total_amount
        q = select(m.id, number).where(m.company_id == company_id)
    elif kind == "retail-packing-lists":
        m, number, day = RetailPackingList, RetailPackingList.packing_number, RetailPackingList.packing_date
        amount = (select(func.coalesce(func.sum(RetailPackingItem.quantity), 0))   # pieces packed
                  .where(RetailPackingItem.packing_list_id == RetailPackingList.id).scalar_subquery())
        q = select(m.id, number).where(m.company_id == company_id)
    elif kind == "retail-receipts":
        return _receipts_query(company_id, customer_id=customer_id, from_date=from_date, to_date=to_date,
                               min_amount=min_amount, max_amount=max_amount, status=status, search=search)
    else:  # retail-bills
        m, number, day, amount = RetailInvoice, RetailInvoice.invoice_number, RetailInvoice.invoice_date, RetailInvoice.total_amount
        q = select(m.id, number).where(m.company_id == company_id)
    if customer_id:
        q = q.where(m.customer_id == customer_id)
    if from_date:
        q = q.where(day >= from_date)
    if to_date:
        q = q.where(day <= to_date)
    if min_amount is not None:
        q = q.where(amount >= min_amount)
    if max_amount is not None:
        q = q.where(amount <= max_amount)
    if status:
        if kind == "retail-bills" and status in ("paid", "partially_paid", "unpaid"):
            q = q.where(RetailInvoice.payment_status == status, RetailInvoice.status == "active")
        else:
            q = q.where(m.status == status)
    if search:
        q = q.where(number.ilike(f"%{search}%"))
    return q.order_by(day, number)


def _receipts_query(company_id, *, customer_id, from_date, to_date, min_amount, max_amount, status, search):
    """One row per receipt (a collection can pay several bills under one
    receipt): its batch, first receipt number, date and total."""
    batch = RetailPayment.batch_ref   # the receipt PDF is printed by batch
    number = func.min(RetailPayment.receipt_number)
    day = func.min(RetailPayment.payment_date)
    q = (select(batch.label("id"), number.label("number"))
         .join(RetailInvoice, RetailInvoice.id == RetailPayment.invoice_id)
         .where(RetailPayment.company_id == company_id, batch.isnot(None))
         .group_by(batch))
    if customer_id:
        q = q.where(RetailInvoice.customer_id == customer_id)
    if status:
        q = q.where(RetailPayment.status == status)
    if search:
        q = q.where(RetailPayment.receipt_number.ilike(f"%{search}%"))
    if from_date:
        q = q.having(day >= from_date)
    if to_date:
        q = q.having(day <= to_date)
    if min_amount is not None:
        q = q.having(func.sum(RetailPayment.amount) >= min_amount)
    if max_amount is not None:
        q = q.having(func.sum(RetailPayment.amount) <= max_amount)
    return q.order_by(day, number)


async def _rows(kind: str, db, user, **filters) -> list:
    user.require(KINDS[kind][1])
    if filters.get("search"):
        filters["search"] = filters["search"].strip()
    return (await db.execute(_query(kind, user.company_id, **filters))).all()


async def _render(kind: str, doc_id: UUID, db, user) -> Response:
    if kind == "invoices":
        return await docs.invoice_pdf(doc_id, db, user, hide=None, format="tax")
    if kind == "packing-lists":
        return await get_packing_slip(doc_id, db, user)
    if kind == "delivery-challans":
        return await docs.delivery_challan_pdf(doc_id, db, user, hide=None)
    if kind == "order-forms":
        return await docs.sales_order_pdf(doc_id, db, user, hide=None)
    if kind == "retail-estimates":
        return await docs.retail_estimate_pdf(doc_id, db, user, hide=None)
    if kind == "retail-returns":
        return await docs.retail_return_pdf(doc_id, db, user, hide=None)
    if kind == "retail-receipts":
        return await docs.retail_receipt_pdf(doc_id, db, user, hide=None)
    if kind == "retail-orders":
        return await docs.retail_order_pdf(doc_id, db, user, hide=None)
    if kind == "retail-packing-lists":
        return await docs.retail_packing_list_pdf(doc_id, db, user)
    return await docs.retail_invoice_pdf(doc_id, db, user, hide=None)


def _filename(resp: Response, fallback: str) -> str:
    m = re.search(r'filename="([^"]+)"', resp.headers.get("content-disposition", ""))
    return m.group(1) if m else f"{fallback}.pdf"


def _filters(customer_id, agent_id, from_date, to_date, min_amount, max_amount, status, search) -> dict:
    return dict(customer_id=customer_id, agent_id=agent_id, from_date=from_date, to_date=to_date,
                min_amount=min_amount, max_amount=max_amount, status=status, search=search)


@router.get("/options")
async def bulk_options(db: DBSession, user: AuthUser, kind: Kind = "invoices"):
    """Pick lists for the filters: customers (retail customers for retail
    bills) and the sales agents on the company's orders, invoices and customers."""
    user.require(KINDS[kind][1])
    if kind in RETAIL:
        customers = (await db.execute(
            select(RetailCustomer.id, RetailCustomer.name, RetailCustomer.mobile)
            .where(RetailCustomer.company_id == user.company_id).order_by(RetailCustomer.name)
        )).all()
        return {"success": True, "data": {
            "customers": [{"id": c.id, "name": f"{c.name} · {c.mobile}" if c.mobile else c.name} for c in customers],
            "agents": [],
        }}
    customers = (await db.execute(
        select(Customer.id, Customer.legal_name, Customer.code)
        .where(Customer.company_id == user.company_id, Customer.deleted_at.is_(None))
        .order_by(Customer.legal_name)
    )).all()
    agent_ids = select(Invoice.agent_id).where(Invoice.company_id == user.company_id).union(
        select(SalesOrder.agent_id).where(SalesOrder.company_id == user.company_id),
        select(Customer.agent_id).where(Customer.company_id == user.company_id),
    )
    agents = (await db.execute(
        select(User.id, User.full_name, User.email).where(User.id.in_(agent_ids)).order_by(User.full_name)
    )).all()
    return {"success": True, "data": {
        "customers": [{"id": c.id, "name": f"{c.legal_name} ({c.code})"} for c in customers],
        "agents": [{"id": a.id, "name": a.full_name or a.email} for a in agents],
    }}


@router.get("/{kind}/count")
async def bulk_count(
    kind: Kind, db: DBSession, user: AuthUser,
    customer_id: UUID | None = None, agent_id: UUID | None = None,
    from_date: date | None = None, to_date: date | None = None,
    min_amount: Decimal | None = None, max_amount: Decimal | None = None,
    status: str | None = None, search: str | None = Query(None, max_length=100),
):
    """How many documents the filters pick, and the first few numbers."""
    rows = await _rows(kind, db, user, **_filters(customer_id, agent_id, from_date, to_date, min_amount, max_amount, status, search))
    return {"success": True, "data": {"count": len(rows), "limit": MAX_DOCUMENTS, "numbers": [r[1] for r in rows[:10]]}}


@router.get("/{kind}")
async def bulk_download(
    kind: Kind, db: DBSession, user: AuthUser,
    customer_id: UUID | None = None, agent_id: UUID | None = None,
    from_date: date | None = None, to_date: date | None = None,
    min_amount: Decimal | None = None, max_amount: Decimal | None = None,
    status: str | None = None, search: str | None = Query(None, max_length=100),
    format: Literal["pdf", "zip"] = "pdf",
):
    """The matching documents as one PDF (format=pdf, to print) or a ZIP of
    separate PDFs (format=zip). At most 100 at a time."""
    rows = await _rows(kind, db, user, **_filters(customer_id, agent_id, from_date, to_date, min_amount, max_amount, status, search))
    if not rows:
        raise HTTPException(404, "No documents match these filters.")
    if len(rows) > MAX_DOCUMENTS:
        raise HTTPException(422, f"{len(rows)} documents match — narrow the filters to {MAX_DOCUMENTS} or fewer.")
    label = KINDS[kind][0]
    stamp = date.today().strftime("%Y%m%d")
    if format == "zip":
        buf = io.BytesIO()
        seen: set[str] = set()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for doc_id, number in rows:
                resp = await _render(kind, doc_id, db, user)
                name = _filename(resp, number)
                while name in seen:   # two documents with the same file name
                    name = name.replace(".pdf", "_1.pdf")
                seen.add(name)
                zf.writestr(name, resp.body)
        return Response(content=buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{label}_{stamp}.zip"'})
    writer = PdfWriter()
    for doc_id, _ in rows:
        resp = await _render(kind, doc_id, db, user)
        writer.append(io.BytesIO(resp.body))
    out = io.BytesIO()
    writer.write(out)
    return Response(content=out.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{label}_{stamp}.pdf"'})

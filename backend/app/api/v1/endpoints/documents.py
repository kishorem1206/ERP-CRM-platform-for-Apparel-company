"""Printable PDFs for the sales and purchase documents shown in the sidebar.

Each route reuses the same GET handler the detail page uses, so the PDF can't
drift from what the screen shows.
"""
import re
from decimal import Decimal
from types import SimpleNamespace
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.services.sku import line_sku
from app.api.v1.deps import AuthUser, DBSession
from app.api.v1.endpoints.purchase import get_purchase_entry, get_purchase_order
from app.api.v1.endpoints.finance import get_credit_note, get_debit_note, get_payment, get_vendor_payment
from app.api.v1.endpoints.sales import (
    _print_lines, get_delivery, get_invoice, get_proforma, get_quotation, get_sales_order, get_sales_return,
)
from app.models.company import Company, CompanyBankAccount
from app.models.master import Product, ProductVariant, Unit
from app.models.purchase import PurchaseEntry, PurchaseOrder
from app.models.sales import Customer, CustomerAddress, Invoice, SalesOrder, SalesOrderItem
from app.models.user import User
from app.services.business_document import date_text, document_filename, inr, qty, render_business_document_pdf
from app.services.sales import SalesService, address_text, billed_shipped, party_block
from app.services.eway_bill import EwayBillService, print_data as ewb_print_data
from app.services.tax_invoice import (
    amount_in_words, gst_summary, invoice_groups, render_eway_bill_pdf, render_tax_invoice_pdf,
)

router = APIRouter(prefix="/documents", tags=["documents"])


async def _company(db, company_id) -> dict:
    c = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
    if c is None:
        return {"name": "Company"}
    return {
        "name": c.name, "address": c.address, "gstin": c.gstin, "pan": c.pan,
        "phone": c.phone, "email": c.email,
    }


async def _product_names(db, product_ids, variant_ids, unit_ids):
    products = {}
    if product_ids:
        rows = await db.execute(select(Product.id, Product.name, Product.code).where(Product.id.in_(product_ids)))
        products = {r.id: r for r in rows}
    variants = {}
    if variant_ids:
        rows = await db.execute(select(ProductVariant.id, ProductVariant.sku).where(ProductVariant.id.in_(variant_ids)))
        variants = {r.id: r.sku for r in rows}
    units = {}
    if unit_ids:
        rows = await db.execute(select(Unit.id, Unit.name).where(Unit.id.in_(unit_ids)))
        units = {r.id: r.name for r in rows}
    return products, variants, units


def _item_name(item, products, variants) -> tuple[str, str | None]:
    """The line's name, and "SKU …" below it: the variant's SKU, or for a
    product with no variants (most raw materials) its code. A line with its
    own description keeps the description as its name but still shows the SKU."""
    product = products.get(item.product_id)
    sku = line_sku(variants.get(item.variant_id) if getattr(item, "variant_id", None) else None,
                   product.code if product else None)
    name = getattr(item, "description", None) or (product.name if product else "Item")
    return name, (f"SKU {sku}" if sku else None)


def _tax_totals(taxable, cgst, sgst, igst, total) -> list[tuple[str, str]]:
    rows = [("Taxable value", inr(taxable))]
    if cgst:
        rows.append(("CGST", inr(cgst)))
    if sgst:
        rows.append(("SGST", inr(sgst)))
    if igst:
        rows.append(("IGST", inr(igst)))
    return rows


async def _customer_lines(db, customer_id) -> list[str]:
    row = (await db.execute(
        select(CustomerAddress).where(CustomerAddress.customer_id == customer_id, CustomerAddress.is_default.is_(True))
    )).scalar_one_or_none()
    if row is None:
        return []
    parts = [row.line1, row.line2, row.city, row.state, row.pincode]
    return [", ".join(p for p in parts if p)] if any(parts) else []


def _field_key(label: str) -> str:
    """"Expected delivery" -> "expected_delivery": how a PDF's optional rows are named."""
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def _pdf(company: dict, doc: dict, title: str, number: str, hide: str | None = None) -> Response:
    """Render the PDF. `hide` lists rows to leave off (comma-separated keys
    of the detail rows, e.g. "expected_delivery", or "date" for the header
    date) — chosen with the tickboxes next to the PDF."""
    hidden = {h.strip() for h in (hide or "").split(",") if h.strip()}
    if hidden:
        doc = {**doc, "meta": [m for m in (doc.get("meta") or []) if _field_key(m[0]) not in hidden]}
        if "date" in hidden:
            doc["date"] = None
    pdf = render_business_document_pdf(company, doc)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{document_filename(title, number)}"'},
    )


@router.get("/quotations/{quotation_id}/pdf")
async def quotation_pdf(quotation_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("sales.view")
    q = (await get_quotation(quotation_id, db, user)).data
    products, variants, units = await _product_names(
        db, {i.product_id for i in q.items}, {i.variant_id for i in q.items if i.variant_id},
        {i.unit_id for i in q.items},
    )
    items = [
        {
            "description": _item_name(i, products, variants)[0], "sub": _item_name(i, products, variants)[1],
            "hsn": i.hsn_code, "qty": qty(i.quantity), "unit": units.get(i.unit_id),
            "rate": inr(i.unit_price), "discount": qty(i.discount_pct) if i.discount_pct else None,
            "amount": inr(i.taxable_amount),
        }
        for i in q.items
    ]
    doc = {
        "title": "Quotation", "number": q.quotation_number, "date": date_text(q.quotation_date), "status": q.status,
        "meta": [("Valid until", date_text(q.valid_until))],
        "parties": [{"label": "Quotation to", "name": q.customer_name,
                     "lines": await _customer_lines(db, q.customer_id)}],
        "lines": items,
        "totals": _tax_totals(q.taxable_amount, q.cgst_amount, q.sgst_amount, q.igst_amount, q.total_amount)
        + ([("Discount", inr(q.discount_amount))] if q.discount_amount else []),
        "grand_total": inr(q.total_amount), "notes": q.notes, "terms": q.terms,
    }
    return _pdf(await _company(db, user.company_id), doc, "Quotation", q.quotation_number, hide=hide)


@router.get("/sales-orders/{so_id}/pdf")
async def sales_order_pdf(so_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("sales.view")
    so = (await get_sales_order(so_id, db, user)).data
    products, variants, units = await _product_names(
        db, {i.product_id for i in so.items}, {i.variant_id for i in so.items if i.variant_id},
        {i.unit_id for i in so.items},
    )
    items = [
        {
            "description": _item_name(i, products, variants)[0], "sub": _item_name(i, products, variants)[1],
            "hsn": i.hsn_code, "qty": qty(i.quantity), "unit": units.get(i.unit_id),
            "rate": "Free" if i.is_free else inr(i.unit_price),
            "discount": qty(i.discount_pct) if i.discount_pct else None,
            # Before the order's other entries, which are listed in the totals.
            "amount": "Free" if i.is_free else inr(i.taxable_amount + (i.order_discount_amount or 0)),
        }
        for i in so.items
    ]
    entries = [("Items", inr(sum((i.taxable_amount + (i.order_discount_amount or 0) for i in so.items), Decimal("0"))))]
    for ch in so.charges:
        label = f"{ch.name} ({qty(ch.pct)}%)" if ch.pct is not None else ch.name
        entries.append((label, ("− " if ch.kind == "discount" else "+ ") + inr(ch.applied_amount)))
    meta = [("Order date", date_text(so.order_date)), ("Due date", date_text(so.expected_delivery))]
    if so.customer_po_number:
        meta.append(("Order ref", so.order_number))
    for label, value in (("Agent", so.agent_name), ("Transport", so.transport_name), ("Destination", so.destination),
                         ("Price list", so.price_list_name)):
        if value:
            meta.append((label, value))
    parties = [{"label": "Customer", "name": so.customer_name, "lines": await _customer_lines(db, so.customer_id)}]
    if so.ship_to:
        parties.append({"label": "Ship to", "name": so.customer_name, "lines": [so.ship_to]})
    doc = {
        # The buyer's PO number is the order form's number.
        "title": "Order form", "number": so.customer_po_number or so.order_number,
        "date": date_text(so.order_date), "status": so.status,
        "meta": meta,
        "parties": parties,
        "lines": items,
        "totals": (entries if so.charges else [])
        + _tax_totals(so.taxable_amount, so.cgst_amount, so.sgst_amount, so.igst_amount, so.total_amount)
        + ([("Round off", inr(so.round_off))] if so.round_off else [])
        + ([("Received", inr(so.received_amount))] if so.received_amount else []),
        "grand_total": inr(so.total_amount), "notes": so.notes,
    }
    return _pdf(await _company(db, user.company_id), doc, "OrderForm", so.customer_po_number or so.order_number, hide=hide)


@router.get("/deliveries/{delivery_id}/pdf")
async def delivery_challan_pdf(delivery_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("sales.view")
    d = (await get_delivery(delivery_id, db, user)).data
    products, variants, units = await _product_names(
        db, {i.product_id for i in d.items}, {i.variant_id for i in d.items if i.variant_id},
        {i.unit_id for i in d.items},
    )
    so_number = None
    if d.sales_order_id:
        so_number = (await db.execute(select(SalesOrder.order_number).where(SalesOrder.id == d.sales_order_id))).scalar()
    items = [
        {
            "description": _item_name(i, products, variants)[0], "sub": _item_name(i, products, variants)[1],
            "hsn": None, "qty": qty(i.quantity), "unit": units.get(i.unit_id),
            "rate": None, "discount": None, "amount": None,
        }
        for i in d.items
    ]
    meta = [("Sales order", so_number or "—"), ("Dispatch date", date_text(d.delivery_date))]
    for label, value in [("Transporter", d.transporter), ("LR number", d.lr_number), ("Vehicle", d.vehicle_number),
                         ("Cartons", d.carton_count), ("Packages", d.package_count),
                         ("Gross weight", qty(d.gross_weight) + " kg" if d.gross_weight else None),
                         ("Net weight", qty(d.net_weight) + " kg" if d.net_weight else None)]:
        if value not in (None, ""):
            meta.append((label, str(value)))
    doc = {
        "title": "Delivery challan", "number": d.delivery_number, "date": date_text(d.delivery_date),
        "status": d.status, "meta": meta,
        "parties": [{"label": "Deliver to", "name": d.customer_name, "lines": await _customer_lines(db, d.customer_id)}],
        "lines": items, "totals": [], "grand_total": None, "notes": d.notes,
    }
    return _pdf(await _company(db, user.company_id), doc, "DeliveryChallan", d.delivery_number, hide=hide)


@router.get("/returns/{return_id}/pdf")
async def sales_return_pdf(return_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("sales.view")
    r = (await get_sales_return(return_id, db, user)).data
    products, variants, units = await _product_names(
        db, {i.product_id for i in r.items}, {i.variant_id for i in r.items if i.variant_id},
        {i.unit_id for i in r.items},
    )
    def line(i):
        name, sub = _item_name(i, products, variants)
        if i.taxable_amount is not None:
            # Against an invoice: the value credited for it, as invoiced.
            rate = (i.taxable_amount / i.quantity).quantize(Decimal("0.01")) if i.quantity else None
            return {"description": name, "sub": sub, "hsn": None, "qty": qty(i.quantity), "unit": units.get(i.unit_id),
                    "rate": inr(rate) if rate is not None else None, "discount": None, "amount": inr(i.taxable_amount)}
        return {"description": name, "sub": sub, "hsn": None, "qty": qty(i.quantity), "unit": units.get(i.unit_id),
                "rate": inr(i.unit_cost) if i.unit_cost else None, "discount": None,
                "amount": inr(i.total_cost) if i.total_cost else None}
    items = [line(i) for i in r.items]
    meta = [("Disposition", ", ".join(sorted({i.disposition.replace("_", " ") for i in r.items})))]
    if r.delivery_number:
        meta.insert(0, ("Against challan", r.delivery_number))
    if r.invoice_number:
        meta.insert(0, ("Against invoice", r.invoice_number))
    totals, grand = [], None
    cn = r.credit_note
    if cn is not None:
        meta.append(("Credit note", cn.credit_note_number))
        totals = _tax_totals(cn.taxable_amount, cn.cgst_amount, cn.sgst_amount, cn.igst_amount, cn.total_amount)
        if cn.round_off:
            totals.append(("Round off", inr(cn.round_off)))
        grand = inr(cn.total_amount)
    doc = {
        "title": "Sales return", "number": r.return_number, "date": date_text(r.return_date),
        "status": r.status, "meta": meta,
        "parties": [{"label": "Customer", "name": r.customer_name, "lines": await _customer_lines(db, r.customer_id)}],
        "lines": items, "totals": totals, "grand_total": grand, "notes": r.reason,
    }
    return _pdf(await _company(db, user.company_id), doc, "SalesReturn", r.return_number, hide=hide)


@router.get("/invoices/{invoice_id}/pdf")
async def invoice_pdf(invoice_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None,
                      format: Literal["tax", "transport"] = "tax"):
    """The printed invoice. `tax` is the copy that goes in the package, with
    the bank details for payment; `transport` is the transporter's copy,
    without them."""
    user.require("sales.view")
    args = await tax_invoice_args(db, user, invoice_id, format, hide)
    title = "Invoice" if format == "tax" else "Invoice_Transport"
    return Response(
        content=render_tax_invoice_pdf(**args), media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{document_filename(title, args["invoice"]["invoice_number"])}"'},
    )


@router.get("/proformas/{proforma_id}/pdf")
async def proforma_pdf(proforma_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    """The printed proforma: the order form's goods and totals, the bank
    details for the advance, marked "not a tax invoice"."""
    user.require("sales.view")
    args = await proforma_args(db, user, proforma_id, hide)
    return Response(
        content=render_tax_invoice_pdf(**args), media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{document_filename("Proforma", args["invoice"]["invoice_number"])}"'},
    )


@router.get("/invoices/{invoice_id}/eway-bill/pdf")
async def eway_bill_pdf(invoice_id: UUID, db: DBSession, user: AuthUser):
    """The printed e-way bill of the invoice: its live one, else its latest."""
    user.require("sales.view")
    inv = (await get_invoice(invoice_id, db, user)).data
    bills = await EwayBillService(db).bills(inv.id)
    bill = next((b for b in bills if b.status == "generated"), bills[0] if bills else None)
    if bill is None:
        raise HTTPException(404, "This invoice has no e-way bill")
    pdf = render_eway_bill_pdf(ewb_print_data(bill, bill.request_json))
    return Response(content=pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{document_filename("EwayBill", bill.ewb_no)}"'})


_party = party_block


async def _invoice_bank(db, company_id) -> dict | None:
    """The bank account printed on invoices: the default one shown on invoices first."""
    acct = (await db.execute(select(CompanyBankAccount).where(
        CompanyBankAccount.company_id == company_id, CompanyBankAccount.kind == "bank",
        CompanyBankAccount.is_active.is_(True), CompanyBankAccount.show_on_invoice.is_(True))
        .order_by(CompanyBankAccount.is_default.desc(), CompanyBankAccount.name).limit(1))).scalar_one_or_none()
    if acct is None:
        return None
    return {"bank_name": acct.bank_name, "branch": acct.branch, "account_number": acct.account_number,
            "ifsc": acct.ifsc, "account_holder": acct.account_holder}


def _company_block(company) -> dict:
    return {
        "name": company.name, "gstin": company.gstin, "pan": company.pan, "phone": company.phone,
        "email": company.email, "state": company.state, "state_code": company.state_code,
        "address": ", ".join(x for x in (company.address, company.city, company.pincode) if x) or None,
    }


_billed_shipped = billed_shipped


async def proforma_args(db, user, proforma_id: UUID, hide: str | None = None) -> dict:
    """Everything the printed proforma shows: the order form's lines and the
    proforma's totals, with the bank details to pay the advance into."""
    pf = (await get_proforma(proforma_id, db, user)).data
    hidden = {h.strip() for h in (hide or "").split(",") if h.strip()}
    company = (await db.execute(select(Company).where(Company.id == user.company_id))).scalar_one()
    customer = (await db.execute(select(Customer).options(selectinload(Customer.addresses))
                                 .where(Customer.id == pf.customer_id))).scalar_one()
    so = (await db.execute(select(SalesOrder).options(selectinload(SalesOrder.items), selectinload(SalesOrder.charges))
                           .where(SalesOrder.id == pf.sales_order_id))).scalar_one()
    rows = [{"product_id": i.product_id, "variant_id": i.variant_id, "unit_id": i.unit_id, "qty": i.quantity,
             "is_free": bool(i.is_free), "rate": i.unit_price, "discount_pct": i.discount_pct or 0, "hsn": i.hsn_code,
             "gst_rate": i.gst_rate, "taxable": i.taxable_amount, "cgst": i.cgst_amount, "sgst": i.sgst_amount,
             "igst": i.igst_amount,
             "gross": Decimal("0") if i.is_free else (i.quantity * i.unit_price).quantize(Decimal("0.01"))}
            for i in sorted(so.items, key=lambda x: (x.line_no or 0))]
    named = await _print_lines(db, rows)
    lines = [{**r, **n} for r, n in zip(rows, named)]
    groups = invoice_groups(lines)
    gross_total = sum((g["gross"] for g in groups), Decimal("0"))

    charges = sorted(so.charges, key=lambda c: c.seq)
    own_disc = sum((c.applied_amount for c in charges if c.kind == "discount"), Decimal("0"))
    own_chg = sum((c.applied_amount for c in charges if c.kind != "discount"), Decimal("0"))
    value = pf.subtotal or gross_total
    totals = [("Total value", inr(value))]
    rest = value - own_disc + own_chg - pf.taxable_amount
    if rest > 0:
        totals.append(("Less: Discount", inr(-rest)))
    elif rest < 0:
        totals.append(("Add: Order charges", inr(-rest)))
    for c in charges:
        label = f"{c.name}{f' ({qty(c.pct)}%)' if c.pct is not None else ''}"
        totals.append((f"Less: {label}" if c.kind == "discount" else f"Add: {label}",
                       inr(-c.applied_amount if c.kind == "discount" else c.applied_amount)))
    totals.append(("Taxable value", inr(pf.taxable_amount)))
    for label, amount in (("CGST", pf.cgst_amount), ("SGST", pf.sgst_amount), ("IGST", pf.igst_amount)):
        if amount:
            totals.append((label, inr(amount)))
    if pf.round_off:
        totals.append(("Round off", inr(pf.round_off)))

    billed_to, shipped_to, place = _billed_shipped(customer, so.ship_to_address_id)
    agent = None
    if so.agent_id:
        a = (await db.execute(select(User.full_name, User.email).where(User.id == so.agent_id))).first()
        agent = (a.full_name or a.email) if a else None
    return {
        "company": _company_block(company),
        "invoice": {
            "invoice_number": pf.proforma_number, "invoice_date": date_text(pf.proforma_date),
            "due_date": None if "valid_until" in hidden or not pf.valid_until else date_text(pf.valid_until),
            "place_of_supply": place,
            "order_numbers": so.order_number, "order_dates": date_text(so.order_date),
            "buyer_pos": so.customer_po_number, "agent": agent,
            "transport_name": so.transport_name, "destination": so.destination,
            "total_qty": qty(sum((Decimal(l["qty"]) for l in lines), Decimal("0"))),
            "gross_total": inr(gross_total),
            "net": inr(pf.total_amount), "amount_words": amount_in_words(pf.total_amount),
            "advance_requested": inr(pf.advance_requested) if pf.advance_requested else None,
            "received": inr(pf.received_on_order) if pf.received_on_order else None,
            "cancelled": pf.status == "cancelled",
            "terms": company.invoice_terms, "notes": pf.notes,
        },
        "billed_to": billed_to, "shipped_to": shipped_to,
        "groups": groups, "totals": totals, "gst": gst_summary(lines),
        "bank": await _invoice_bank(db, user.company_id), "copy": "proforma",
    }


async def tax_invoice_args(db, user, invoice_id: UUID, copy: str = "tax", hide: str | None = None) -> dict:
    """Everything the printed invoice shows, ready for the template."""
    inv = (await get_invoice(invoice_id, db, user)).data
    hidden = {h.strip() for h in (hide or "").split(",") if h.strip()}
    company = (await db.execute(select(Company).where(Company.id == user.company_id))).scalar_one()
    customer = (await db.execute(select(Customer).options(selectinload(Customer.addresses))
                                 .where(Customer.id == inv.customer_id))).scalar_one()

    # The goods: the invoice's own lines, or for an older invoice its
    # challan's or order form's lines at the order's rates.
    rows: list[dict] = []
    own_lines = bool(inv.items)
    if own_lines:
        rows = [{"product_id": i.product_id, "variant_id": i.variant_id, "unit_id": i.unit_id, "qty": i.quantity,
                 "is_free": i.is_free, "rate": i.unit_price, "discount_pct": i.discount_pct, "hsn": i.hsn_code,
                 "gst_rate": i.gst_rate, "gross": i.gross_amount, "taxable": i.taxable_amount,
                 "cgst": i.cgst_amount, "sgst": i.sgst_amount, "igst": i.igst_amount} for i in inv.items]
    elif inv.delivery_id:
        d = (await get_delivery(inv.delivery_id, db, user)).data
        so_lines = {si.id: si for si in (await db.execute(
            select(SalesOrderItem).where(SalesOrderItem.id.in_({i.so_item_id for i in d.items})))).scalars()}
        for i in d.items:
            si = so_lines.get(i.so_item_id)
            rate = si.unit_price if si else i.unit_price
            free = bool(si and si.is_free)
            rows.append({"product_id": i.product_id, "variant_id": i.variant_id, "unit_id": i.unit_id,
                         "qty": i.quantity, "is_free": free, "rate": rate,
                         "discount_pct": (si.discount_pct or 0) if si else 0, "hsn": si.hsn_code if si else None,
                         "gst_rate": si.gst_rate if si else 0,
                         "gross": Decimal("0") if free else (i.quantity * rate).quantize(Decimal("0.01"))})
    elif inv.sales_order_id:
        so = (await get_sales_order(inv.sales_order_id, db, user)).data
        rows = [{"product_id": i.product_id, "variant_id": i.variant_id, "unit_id": i.unit_id, "qty": i.quantity,
                 "is_free": bool(getattr(i, "is_free", False)), "rate": i.unit_price,
                 "discount_pct": i.discount_pct or 0, "hsn": i.hsn_code, "gst_rate": i.gst_rate,
                 "gross": Decimal("0") if getattr(i, "is_free", False) else (i.quantity * i.unit_price).quantize(Decimal("0.01"))}
                for i in so.items]
    named = await _print_lines(db, rows)
    lines = [{**r, **n} for r, n in zip(rows, named)]
    groups = invoice_groups(lines)
    gross_total = sum((g["gross"] for g in groups), Decimal("0"))

    # Totals: the goods' value, the discounts, each other entry, taxable, tax,
    # round off. The invoice's own discount entries print by name.
    # The discounts row is what lies between the goods' value and the
    # taxable value once this invoice's own entries are taken out, so the
    # rows always add up - also for older invoices, whose stored discount
    # can leave out the order line's discounts.
    own_disc = sum((c.applied_amount for c in inv.charges if c.kind == "discount"), Decimal("0"))
    own_chg = sum((c.applied_amount for c in inv.charges if c.kind != "discount"), Decimal("0"))
    value = inv.subtotal or gross_total
    totals = [("Total value", inr(value))]
    rest = value - own_disc + own_chg - inv.taxable_amount
    if rest > 0:
        totals.append(("Less: Discount", inr(-rest)))
    elif rest < 0:
        totals.append(("Add: Order charges", inr(-rest)))
    for c in inv.charges:
        label = f"{c.name}{f' ({qty(c.pct)}%)' if c.pct is not None else ''}"
        totals.append((f"Less: {label}" if c.kind == "discount" else f"Add: {label}",
                       inr(-c.applied_amount if c.kind == "discount" else c.applied_amount)))
    totals.append(("Taxable value", inr(inv.taxable_amount)))
    for label, amount in (("CGST", inv.cgst_amount), ("SGST", inv.sgst_amount), ("IGST", inv.igst_amount)):
        if amount:
            totals.append((label, inr(amount)))
    if inv.round_off:
        totals.append(("Round off", inr(inv.round_off)))

    # Who it is billed and shipped to.
    ship_id = inv.ship_to_address_id
    order_ids = list(dict.fromkeys([p.sales_order_id for p in inv.packing_lists]
                                   + ([inv.sales_order_id] if inv.sales_order_id else [])))
    orders = (await db.execute(select(SalesOrder).where(SalesOrder.id.in_(order_ids))
                               .order_by(SalesOrder.order_date, SalesOrder.order_number))).scalars().all() if order_ids else []
    if ship_id is None and orders:
        ship_id = orders[0].ship_to_address_id
    if inv.buyer_snapshot:  # as issued
        snap = inv.buyer_snapshot
        billed_to, shipped_to, place = snap.get("billed_to"), snap.get("shipped_to"), snap.get("place_of_supply")
    else:  # invoices from before 2026-12-22 keep printing the current details
        billed_to, shipped_to, place = _billed_shipped(customer, ship_id)

    # Packing lists, their weights and the order forms behind them.
    pls = list(inv.packing_lists)
    if not pls and inv.delivery_id:
        pls = [SimpleNamespace(delivery_number=inv.delivery_number, bundle_weight_kg=None)]
    weights = [p.bundle_weight_kg for p in pls if p.bundle_weight_kg is not None]
    if len(weights) > 1:
        weight_text = f"{' + '.join(qty(w) for w in weights)} = {qty(sum(weights))} kg"
    elif inv.total_weight_kg is not None or weights:
        weight_text = f"{qty(inv.total_weight_kg if inv.total_weight_kg is not None else weights[0])} kg"
    else:
        weight_text = None

    bank = await _invoice_bank(db, user.company_id) if copy == "tax" else None

    return {
        "company": _company_block(company),
        "invoice": {
            "invoice_number": inv.invoice_number, "invoice_date": date_text(inv.invoice_date),
            "due_date": None if "due_date" in hidden or not inv.due_date else date_text(inv.due_date),
            "place_of_supply": place,
            "order_numbers": ", ".join(o.order_number for o in orders) or inv.sales_order_number,
            "order_dates": ", ".join(dict.fromkeys(date_text(o.order_date) for o in orders)) or None,
            "buyer_pos": ", ".join(inv.buyer_pos) or None,
            "packing_lists": ", ".join(p.delivery_number for p in pls if p.delivery_number) or None,
            "agent": inv.agent_name,
            "transport_name": inv.transport_name, "destination": inv.destination,
            "lr_number": inv.lr_number, "lr_date": date_text(inv.lr_date) if inv.lr_date else None,
            "vehicle_number": inv.vehicle_number,
            "bundles": inv.bundles if inv.bundles is not None else (len(pls) or None),
            "weights": weight_text,
            "eway_bill": inv.eway_bill.ewb_no if inv.eway_bill else None,
            "eway_bill_sample": bool(inv.eway_bill and inv.eway_bill.provider == "sample"),
            "total_qty": qty(sum((Decimal(l["qty"]) for l in lines), Decimal("0"))),
            "gross_total": inr(gross_total),
            "net": inr(inv.total_amount), "amount_words": amount_in_words(inv.total_amount),
            "terms": company.invoice_terms, "notes": inv.notes,
        },
        "billed_to": billed_to, "shipped_to": shipped_to,
        "groups": groups, "totals": totals,
        "gst": gst_summary(lines) if own_lines else [],
        "bank": bank, "copy": copy,
    }


@router.get("/purchase-orders/{po_id}/pdf")
async def purchase_order_pdf(po_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("purchase.view")
    po = (await get_purchase_order(po_id, db, user)).data
    products, variants, units = await _product_names(
        db, {i.product_id for i in po.items}, {i.variant_id for i in po.items if i.variant_id},
        {i.unit_id for i in po.items},
    )
    items = [
        {
            "description": _item_name(i, products, variants)[0], "sub": _item_name(i, products, variants)[1],
            "hsn": None, "qty": qty(i.ordered_qty), "unit": units.get(i.unit_id),
            "rate": inr(i.unit_price), "discount": qty(i.discount_pct) if i.discount_pct else None,
            "amount": inr(i.taxable_amount),
        }
        for i in po.items
    ]
    doc = {
        # "Awaiting close approval" is internal — the vendor sees it as received.
        "title": "Purchase order", "number": po.po_number, "date": date_text(po.order_date),
        "status": po.status if po.status != "close_requested"
        else "received" if all(i.received_qty >= i.ordered_qty for i in po.items) else "partial",
        "meta": [("Expected date", date_text(po.expected_date))],
        "parties": [{"label": "Vendor", "name": po.vendor_name, "lines": []}],
        "lines": items,
        "totals": _tax_totals(po.taxable_amount, po.cgst_amount, po.sgst_amount, po.igst_amount, po.total_amount),
        "grand_total": inr(po.total_amount), "notes": po.notes, "terms": po.terms,
    }
    return _pdf(await _company(db, user.company_id), doc, "PurchaseOrder", po.po_number, hide=hide)


@router.get("/goods-receipts/{entry_id}/pdf")
async def goods_receipt_pdf(entry_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("purchase.view")
    e = (await get_purchase_entry(entry_id, db, user)).data
    products, variants, units = await _product_names(
        db, {i.product_id for i in e.items}, {i.variant_id for i in e.items if i.variant_id},
        {i.unit_id for i in e.items},
    )
    po_number = None
    if e.purchase_order_id:
        po_number = (await db.execute(select(PurchaseOrder.po_number).where(PurchaseOrder.id == e.purchase_order_id))).scalar()
    items = [
        {
            "description": _item_name(i, products, variants)[0], "sub": _item_name(i, products, variants)[1],
            "hsn": None,
            "qty": f"{qty(i.accepted_qty)} / {qty(i.received_qty)}",
            "unit": units.get(i.unit_id),
            "rate": inr(i.unit_price), "discount": None, "amount": inr(i.total_amount),
        }
        for i in e.items
    ]
    meta = [("Purchase order", po_number or "—")]
    if e.invoice_number:
        meta.append(("Vendor invoice", e.invoice_number))
    if e.invoice_date:
        meta.append(("Invoice date", date_text(e.invoice_date)))
    doc = {
        "title": "Goods receipt", "number": e.entry_number, "date": date_text(e.entry_date), "status": e.status,
        "meta": meta,
        "parties": [{"label": "Received from", "name": e.vendor_name, "lines": []}],
        "lines": items,
        "totals": _tax_totals(e.taxable_amount, e.cgst_amount, e.sgst_amount, e.igst_amount, e.total_amount),
        "grand_total": inr(e.total_amount), "notes": e.notes,
    }
    return _pdf(await _company(db, user.company_id), doc, "GoodsReceipt", e.entry_number, hide=hide)


def _allocation_lines(allocations, prefix: str) -> list[dict]:
    """A receipt's or voucher's lines: each bill it paid (with any settlement
    discount), and the opening balance."""
    out = []
    for a in allocations:
        number = getattr(a, "invoice_number", None) or getattr(a, "entry_number", None)
        disc = a.discount_amount or 0
        out.append({
            "description": "Against opening balance" if a.kind == "opening" else f"{prefix} {number or '—'}",
            "sub": f"Settlement discount {inr(disc)} (credit note)" if disc and prefix == "Against invoice"
                   else f"Settlement discount {inr(disc)} (debit note)" if disc else None,
            "hsn": None, "qty": "", "unit": None, "rate": "", "discount": None,
            "amount": inr(a.allocated_amount),
        })
    return out


def _money_totals(p, received: str, applied_to: str) -> list:
    totals = [(received, inr(p.amount))]
    if p.advance_amount > 0:
        totals += [(applied_to, inr(p.applied_amount)), ("Advance (not applied)", inr(p.advance_amount))]
    if p.discount_amount > 0:
        totals.append(("Settlement discount", inr(p.discount_amount)))
    return totals


@router.get("/payments/{payment_id}/pdf")
async def payment_receipt_pdf(payment_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("finance.view")
    p = (await get_payment(payment_id, db, user)).data
    meta = [("Payment mode", str(p.payment_mode).upper())]
    if p.reference:
        meta.append(("Reference", p.reference))
    if p.bank_account:
        meta.append(("Received into", p.bank_account))
    doc = {
        "title": "Payment receipt", "number": p.payment_number, "date": date_text(p.payment_date), "status": p.status,
        "meta": meta,
        "parties": [{"label": "Received from", "name": p.customer_name, "lines": await _customer_lines(db, p.customer_id)}],
        "lines": _allocation_lines(p.allocations, "Against invoice"),
        "totals": _money_totals(p, "Amount received", "Applied"),
        "grand_total": inr(p.amount), "notes": p.notes,
    }
    return _pdf(await _company(db, user.company_id), doc, "PaymentReceipt", p.payment_number, hide=hide)


@router.get("/vendor-payments/{payment_id}/pdf")
async def vendor_payment_voucher_pdf(payment_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("finance.view")
    p = (await get_vendor_payment(payment_id, db, user)).data
    meta = [("Payment mode", str(p.payment_mode).upper())]
    if p.reference:
        meta.append(("Reference", p.reference))
    if p.bank_account:
        meta.append(("Paid from", p.bank_account))
    doc = {
        "title": "Payment voucher", "number": p.payment_number, "date": date_text(p.payment_date), "status": p.status,
        "meta": meta,
        "parties": [{"label": "Paid to", "name": p.vendor_name, "lines": []}],
        "lines": _allocation_lines(p.allocations, "Against goods receipt"),
        "totals": _money_totals(p, "Amount paid", "Applied"),
        "grand_total": inr(p.amount), "notes": p.notes,
    }
    return _pdf(await _company(db, user.company_id), doc, "PaymentVoucher", p.payment_number, hide=hide)


@router.get("/credit-notes/{cn_id}/pdf")
async def credit_note_pdf(cn_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("finance.view")
    cn = (await get_credit_note(cn_id, db, user)).data
    invoice_number = cn.invoice_number
    meta = [("Against invoice", invoice_number or "None — credit on account")]
    lines = [{"description": cn.reason or "Sales return / adjustment", "sub": None, "hsn": None, "qty": "",
              "unit": None, "rate": "", "discount": None, "amount": inr(cn.taxable_amount)}]
    if cn.sales_return_id:
        # Raised with a return: the goods that came back, at their credited value.
        meta.append(("Sales return", cn.sales_return_number))
        # Read directly: a finance user may print the note without sales access.
        r = await SalesService(db).get_sales_return(cn.sales_return_id, user.company_id)
        r_items = r.items if r else []
        products, variants, units = await _product_names(
            db, {i.product_id for i in r_items}, {i.variant_id for i in r_items if i.variant_id},
            {i.unit_id for i in r_items})
        lines = []
        for i in r_items:
            if not i.taxable_amount:
                continue
            name, sub = _item_name(i, products, variants)
            rate = (i.taxable_amount / i.quantity).quantize(Decimal("0.01")) if i.quantity else None
            lines.append({"description": name, "sub": sub, "hsn": None, "qty": qty(i.quantity),
                          "unit": units.get(i.unit_id), "rate": inr(rate) if rate is not None else "",
                          "discount": None, "amount": inr(i.taxable_amount)})
    totals = _tax_totals(cn.taxable_amount, cn.cgst_amount, cn.sgst_amount, cn.igst_amount, cn.total_amount)
    if cn.round_off:
        totals.append(("Round off", inr(cn.round_off)))
    if cn.invoice_id and cn.applied_amount is not None and cn.applied_amount < cn.total_amount:
        meta.append(("Settles on the invoice", inr(cn.applied_amount)))
        meta.append(("Credit on account", inr(cn.total_amount - cn.applied_amount)))
    doc = {
        "title": "Credit note", "number": cn.credit_note_number, "date": date_text(cn.credit_note_date),
        "status": cn.status, "meta": meta,
        "parties": [{"label": "Customer", "name": cn.customer_name, "lines": await _customer_lines(db, cn.customer_id)}],
        "lines": lines,
        "totals": totals,
        "grand_total": inr(cn.total_amount), "notes": cn.notes,
    }
    return _pdf(await _company(db, user.company_id), doc, "CreditNote", cn.credit_note_number, hide=hide)


@router.get("/debit-notes/{dn_id}/pdf")
async def debit_note_pdf(dn_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("finance.view")
    dn = (await get_debit_note(dn_id, db, user)).data
    entry_number = None
    if dn.purchase_entry_id:
        entry_number = (await db.execute(select(PurchaseEntry.entry_number).where(PurchaseEntry.id == dn.purchase_entry_id))).scalar()
    doc = {
        "title": "Debit note", "number": dn.debit_note_number, "date": date_text(dn.debit_note_date),
        "status": dn.status,
        "meta": [("Against goods receipt", entry_number or "—")],
        "parties": [{"label": "Vendor", "name": dn.vendor_name, "lines": []}],
        "lines": [{"description": dn.reason or "Purchase return / adjustment", "sub": None, "hsn": None, "qty": "",
                   "unit": None, "rate": "", "discount": None, "amount": inr(dn.total_amount)}],
        "totals": [],
        "grand_total": inr(dn.total_amount), "notes": dn.notes,
    }
    return _pdf(await _company(db, user.company_id), doc, "DebitNote", dn.debit_note_number, hide=hide)


# ── Retail ────────────────────────────────────────────────────────────────────

def _retail_lines(items) -> list[dict]:
    return [
        {
            "description": i.description, "sub": None, "hsn": i.hsn_code, "qty": qty(i.quantity), "unit": "Pcs",
            "rate": inr(i.unit_price),
            # The line's whole discount (staff, coupon, points) as a percent, to 2 places.
            "discount": qty((Decimal(100) - (i.net_amount / i.gross_amount * 100)).quantize(Decimal("0.01")))
            if i.gross_amount and i.discount_amount else None,
            "amount": inr(i.net_amount),
        }
        for i in items
    ]


def _retail_totals(doc, coupon_code: str | None = None) -> list[tuple[str, str]]:
    rows = [("Sub total", inr(doc.gross_amount))]
    if doc.discount_amount:
        rows.append(("Discount", f"- {inr(doc.discount_amount)}"))
    if getattr(doc, "coupon_discount", 0):
        rows.append((f"Coupon {coupon_code or ''}".strip(), f"- {inr(doc.coupon_discount)}"))
    if getattr(doc, "points_discount", 0):
        rows.append((f"Loyalty points ({doc.points_redeemed})", f"- {inr(doc.points_discount)}"))
    # MRP already includes GST: the tax rows show what's inside the price.
    rows += [("Taxable value", inr(doc.taxable_amount)), ("CGST (incl.)", inr(doc.cgst_amount)),
             ("SGST (incl.)", inr(doc.sgst_amount))]
    if doc.round_off:
        rows.append(("Round off", inr(doc.round_off)))
    return rows


def _retail_party(customer) -> list[dict]:
    if not customer:
        return [{"label": "Customer", "name": "Walk-in customer", "lines": []}]
    lines = [f"Mobile {customer.mobile}"]
    address = ", ".join(p for p in (customer.billing_address, customer.city, customer.state, customer.pincode) if p)
    if address:
        lines.append(address)
    return [{"label": "Customer", "name": customer.name, "lines": lines}]


@router.get("/retail-invoices/{invoice_id}/pdf")
async def retail_invoice_pdf(invoice_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("retail.view")
    from app.services.retail import RetailService
    inv = await RetailService(db).get_invoice(invoice_id, user.company_id)
    if not inv:
        raise HTTPException(404, "Bill not found")
    meta = [("Payment", "Cash" if inv.payment_mode == "cash" else "Credit"),
            ("Status", inv.payment_status.replace("_", " ").title())]
    if inv.payment_mode == "credit":
        from app.services.retail import outstanding_of
        meta += [("Paid", inr(inv.amount_paid - inv.refunded_amount)), ("Balance due", inr(outstanding_of(inv)))]
    if inv.returned_amount:
        meta.append(("Returned", inr(inv.returned_amount)))
        if inv.due_date:
            meta.append(("Due date", date_text(inv.due_date)))
    coupon_code = None
    if inv.coupon_id:
        from app.models.retail import RetailCoupon
        coupon_code = (await db.execute(select(RetailCoupon.code).where(RetailCoupon.id == inv.coupon_id))).scalar_one_or_none()
    if inv.points_earned and inv.status == "active":
        meta.append(("Points earned", f"{inv.points_earned}" + ("" if inv.points_awarded else " (on full payment)")))
    doc = {
        "title": "Tax invoice", "number": inv.invoice_number, "date": date_text(inv.invoice_date),
        "status": "cancelled" if inv.status == "cancelled" else None, "meta": meta,
        "parties": _retail_party(inv.customer), "lines": _retail_lines(inv.items),
        "totals": _retail_totals(inv, coupon_code), "grand_total": inr(inv.total_amount),
        "notes": "Prices are inclusive of GST." + (f" {inv.notes}" if inv.notes else ""),
    }
    return _pdf(await _company(db, user.company_id), doc, "RetailInvoice", inv.invoice_number, hide=hide)


@router.get("/retail-estimates/{estimate_id}/pdf")
async def retail_estimate_pdf(estimate_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("retail.view")
    from app.services.retail import RetailService
    est = await RetailService(db).get_estimate(estimate_id, user.company_id)
    if not est:
        raise HTTPException(404, "Estimate not found")
    doc = {
        "title": "Estimate", "number": est.estimate_number, "date": date_text(est.estimate_date),
        "status": RetailService.estimate_status(est), "meta": [("Valid until", date_text(est.valid_until))],
        "parties": _retail_party(est.customer), "lines": _retail_lines(est.items),
        "totals": _retail_totals(est), "grand_total": inr(est.total_amount),
        "notes": "Prices are inclusive of GST. This is an estimate, not a bill." + (f" {est.notes}" if est.notes else ""),
    }
    return _pdf(await _company(db, user.company_id), doc, "RetailEstimate", est.estimate_number, hide=hide)


@router.get("/retail-receipts/{batch_ref}/pdf")
async def retail_receipt_pdf(batch_ref: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    """Payment receipt: one collection, possibly spread over several bills."""
    user.require("retail.view")
    from app.models.retail import RetailCustomer
    from app.services.retail import RetailService, outstanding_of
    rows = await RetailService(db).receipt(batch_ref, user.company_id)
    if not rows:
        raise HTTPException(404, "Receipt not found")
    first, first_inv = rows[0]
    customer = (await db.execute(select(RetailCustomer).where(RetailCustomer.id == first_inv.customer_id))).scalar_one_or_none() if first_inv.customer_id else None
    cancelled = all(p.status != "active" for p, _ in rows)
    lines = [{
        "description": f"Against bill {inv.invoice_number} ({date_text(inv.invoice_date)})",
        "sub": "Cancelled" if p.status != "active" else f"Balance now: {inr(outstanding_of(inv))}",
        "hsn": None, "qty": None, "unit": None, "rate": None, "discount": None, "amount": inr(p.amount),
    } for p, inv in rows]
    received = sum((p.amount for p, _ in rows if p.status == "active"), Decimal("0"))
    meta = [("Received by", first.mode.upper() if first.mode in ("upi",) else first.mode.title())]
    if first.reference:
        meta.append(("Reference", first.reference))
    doc = {
        "title": "Payment receipt", "number": first.receipt_number, "date": date_text(first.payment_date),
        "status": "cancelled" if cancelled else None, "meta": meta,
        "parties": [{"label": "Received from", "name": customer.name if customer else "Walk-in customer",
                     "lines": [f"Mobile {customer.mobile}"] if customer else []}],
        "lines": lines, "totals": [], "grand_total": inr(received), "grand_total_label": "Amount received",
        "notes": "Thank you for your payment.",
    }
    return _pdf(await _company(db, user.company_id), doc, "Receipt", first.receipt_number, hide=hide)


@router.get("/retail-returns/{return_id}/pdf")
async def retail_return_pdf(return_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    user.require("retail.view")
    from app.services.retail import RetailService
    r = await RetailService(db).get_return(return_id, user.company_id)
    if not r:
        raise HTTPException(404, "Return not found")
    meta = [("Against bill", r.invoice.invoice_number if r.invoice else "—")]
    if r.applied_to_balance:
        meta.append(("Off balance due", inr(r.applied_to_balance)))
    if r.refund_amount:
        meta.append(("Refunded", f"{inr(r.refund_amount)} ({(r.refund_mode or 'cash').title()})"))
    if r.points_reversed:
        meta.append(("Points taken back", str(r.points_reversed)))
    doc = {
        "title": "Credit note — Sales return", "number": r.return_number, "date": date_text(r.return_date), "status": None,
        "meta": meta, "parties": _retail_party(r.customer),
        "lines": [{"description": i.description, "sub": None, "hsn": None, "qty": qty(i.quantity), "unit": "Pcs",
                   "rate": None, "discount": None, "amount": inr(i.amount)} for i in r.items],
        "totals": [("Taxable value", inr(r.taxable_amount)), ("CGST (incl.)", inr(r.cgst_amount)),
                   ("SGST (incl.)", inr(r.sgst_amount))],
        "grand_total": inr(r.return_amount), "notes": f"Reason: {r.reason}",
    }
    return _pdf(await _company(db, user.company_id), doc, "RetailReturn", r.return_number, hide=hide)


# ── Retail order flow ─────────────────────────────────────────────────────────

@router.get("/retail-orders/{order_id}/pdf")
async def retail_order_pdf(order_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    """The retail order form: lines at MRP incl. GST with discounts, the
    estimated total, due date, delivery details and advance received."""
    user.require("retail.view")
    from app.services.retail_orders import RetailOrderService, advance_available
    o = await RetailOrderService(db).get_order(order_id, user.company_id)
    if not o:
        raise HTTPException(404, "Order not found")
    meta = [("Due date", date_text(o.due_date) if o.due_date else "—")]
    for label, value in (("Ship to", o.ship_to), ("Transport", o.transport_name), ("Destination", o.destination)):
        if value:
            meta.append((label, value))
    advance = sum((a.amount for a in o.advances if a.status == "active"), Decimal("0"))
    if advance:
        meta.append(("Advance received", inr(advance)))
        held = sum((advance_available(a) for a in o.advances), Decimal("0"))
        meta.append(("Balance after advance", inr(max(o.total_amount - held, Decimal("0")))))
    doc = {
        "title": "Order form", "number": o.order_number, "date": date_text(o.order_date),
        "status": o.status if o.status in ("cancelled", "completed") else None, "meta": meta,
        "parties": _retail_party(o.customer), "lines": _retail_lines(o.items),
        "totals": _retail_totals(o), "grand_total": inr(o.total_amount),
        "notes": "Prices are inclusive of GST. This is an order, not a bill — the invoice follows the packed goods."
                 + (f" {o.notes}" if o.notes else ""),
    }
    return _pdf(await _company(db, user.company_id), doc, "RetailOrder", o.order_number, hide=hide)


@router.get("/retail-packing-lists/{packing_id}/pdf")
async def retail_packing_list_pdf(packing_id: UUID, db: DBSession, user: AuthUser):
    """The printed packing list: what was packed grouped by product and
    colour with the sizes summed up, boxes and transport."""
    user.require("retail.view")
    from app.api.v1.endpoints.sales import _print_lines
    from app.services.packing_slip import packing_groups, packing_slip_filename, render_packing_slip_pdf
    from app.services.retail_orders import RetailOrderService
    pl = await RetailOrderService(db).get_packing_list(packing_id, user.company_id)
    if not pl:
        raise HTTPException(404, "Packing list not found")
    lines = await _print_lines(db, [
        {"product_id": i.product_id, "variant_id": i.variant_id, "unit_id": i.unit_id, "qty": i.quantity}
        for i in pl.items])
    for line, item in zip(lines, pl.items):
        line["boxes"] = item.boxes
    boxed = [l["boxes"] for l in lines if l["boxes"] is not None]
    totals = {"qty": f"{sum((l['qty'] for l in lines), Decimal('0')).normalize():f}",
              "boxes": f"{sum(boxed, Decimal('0')).normalize():f}" if boxed else None}
    company = (await db.execute(select(Company).where(Company.id == user.company_id))).scalar_one_or_none()
    c = pl.customer
    billed_to = {"name": c.name, "gstin": None, "phone": c.mobile,
                 "address": ", ".join(x for x in (c.billing_address, c.city, c.pincode) if x) or None,
                 "state": c.state, "state_code": None} if c else None
    ship = pl.order.ship_to if pl.order else None
    shipped_to = {"name": c.name if c else None, "gstin": None, "phone": None, "address": ship,
                  "state": None, "state_code": None} if ship else None
    pdf = render_packing_slip_pdf(
        company={"name": company.name if company else None, "gstin": company.gstin if company else None,
                 "address": ", ".join(x for x in (company.address, company.city, company.pincode) if x) if company else None,
                 "state": company.state if company else None, "state_code": company.state_code if company else None},
        delivery={"delivery_number": pl.packing_number, "delivery_date": pl.packing_date.strftime("%d %b %Y"),
                  "carton_count": pl.box_count, "package_count": None, "packing_marks": None,
                  "gross_weight": None, "net_weight": None, "transporter": pl.transporter, "lr_number": pl.lr_number,
                  "vehicle_number": pl.vehicle_number, "destination": pl.destination, "notes": pl.notes},
        sales_order={"order_number": pl.order.order_number, "po_number": None,
                     "order_date": pl.order.order_date.strftime("%d %b %Y")} if pl.order else None,
        billed_to=billed_to, shipped_to=shipped_to, groups=packing_groups(lines), totals=totals,
    )
    return Response(content=pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{packing_slip_filename(pl.packing_number)}"'})


@router.get("/retail-order-advances/{advance_id}/pdf")
async def retail_order_advance_pdf(advance_id: UUID, db: DBSession, user: AuthUser, hide: str | None = None):
    """Receipt for an advance taken on a retail order."""
    user.require("retail.view")
    from app.models.retail import RetailOrderAdvance
    from app.services.retail_orders import RetailOrderService
    adv = (await db.execute(select(RetailOrderAdvance).where(
        RetailOrderAdvance.id == advance_id, RetailOrderAdvance.company_id == user.company_id))).scalar_one_or_none()
    if not adv:
        raise HTTPException(404, "Advance not found")
    o = await RetailOrderService(db).get_order(adv.order_id, user.company_id)
    meta = [("Against order", o.order_number), ("Received by", adv.mode.upper() if adv.mode == "upi" else adv.mode.title())]
    if adv.reference:
        meta.append(("Reference", adv.reference))
    if adv.applied_amount:
        meta.append(("Used on bills", inr(adv.applied_amount)))
    if adv.refunded_amount:
        meta.append(("Refunded", f"{inr(adv.refunded_amount)} ({(adv.refund_mode or 'cash').title()})"))
    doc = {
        "title": "Advance receipt", "number": adv.receipt_number, "date": date_text(adv.advance_date),
        "status": "cancelled" if adv.status == "cancelled" else None, "meta": meta,
        "parties": _retail_party(o.customer),
        "lines": [{"description": f"Advance against order {o.order_number}", "sub": None, "hsn": None, "qty": None,
                   "unit": None, "rate": None, "discount": None, "amount": inr(adv.amount)}],
        "totals": [], "grand_total": inr(adv.amount),
        "notes": "An advance is not a sale: it is set off against the bill when the order is invoiced.",
    }
    return _pdf(await _company(db, user.company_id), doc, "AdvanceReceipt", adv.receipt_number, hide=hide)

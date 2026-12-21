"""Finance module endpoints: payments, credit/debit notes, ledger, GST register."""
from datetime import date
from uuid import UUID

from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query

from app.api.v1.deps import AuthUser, DBSession
from app.models.finance import CreditNote, DebitNote, Payment, VendorPayment
from app.schemas.base import ApiResponse, PaginatedMeta
from app.schemas.finance import (
    ApplyAdvanceIn, FifoPreviewIn,
    CreditNoteCreate, CreditNoteOut,
    DebitNoteCreate, DebitNoteOut,
    OpenBillOut, OpenInvoiceOut, PaymentCreate, PaymentOut, PaymentAllocationOut,
    VendorPaymentCreate, VendorPaymentOut, VendorPaymentAllocationOut,
)
from app.services.finance import FinanceService
from app.services.money import MoneyService
from app.services.payables import debited_by_entry, owed

router = APIRouter(prefix="/finance", tags=["finance"])


def _pay_out(pay: Payment, numbers: dict | None = None) -> PaymentOut:
    applied = sum((a.allocated_amount for a in pay.allocations), Decimal("0"))
    allocations = []
    for a in pay.allocations:
        out = PaymentAllocationOut.model_validate(a)
        out.invoice_number = (numbers or {}).get(a.invoice_id)
        allocations.append(out)
    return PaymentOut(
        id=pay.id, payment_number=pay.payment_number,
        customer_id=pay.customer_id,
        customer_name=pay.customer.legal_name if pay.customer else None,
        payment_date=pay.payment_date, amount=pay.amount,
        payment_mode=pay.payment_mode, reference=pay.reference,
        bank_account=pay.bank_account, notes=pay.notes, status=pay.status,
        allocations=allocations, applied_amount=applied, advance_amount=pay.amount - applied,
        discount_amount=sum((a.discount_amount or 0 for a in pay.allocations), Decimal("0")),
        bank_account_id=pay.bank_account_id, sales_order_id=pay.sales_order_id, proforma_id=pay.proforma_id,
    )


async def _pays_out(svc: FinanceService, pays) -> list[PaymentOut]:
    numbers = await svc.invoice_numbers(a.invoice_id for p in pays for a in p.allocations)
    return [_pay_out(p, numbers) for p in pays]


def _vpay_out(vp: VendorPayment, numbers: dict | None = None) -> VendorPaymentOut:
    applied = sum((a.allocated_amount for a in vp.allocations), Decimal("0"))
    allocations = []
    for a in vp.allocations:
        out = VendorPaymentAllocationOut.model_validate(a)
        out.entry_number = (numbers or {}).get(a.purchase_entry_id)
        allocations.append(out)
    return VendorPaymentOut(
        id=vp.id, payment_number=vp.payment_number,
        vendor_id=vp.vendor_id,
        vendor_name=vp.vendor.name if vp.vendor else None,
        payment_date=vp.payment_date, amount=vp.amount,
        payment_mode=vp.payment_mode, reference=vp.reference,
        bank_account=vp.bank_account, notes=vp.notes, status=vp.status,
        allocations=allocations, applied_amount=applied, advance_amount=vp.amount - applied,
        discount_amount=sum((a.discount_amount or 0 for a in vp.allocations), Decimal("0")),
        bank_account_id=vp.bank_account_id,
    )


async def _vpays_out(svc: FinanceService, pays) -> list[VendorPaymentOut]:
    numbers = await svc.entry_numbers(a.purchase_entry_id for p in pays for a in p.allocations)
    return [_vpay_out(p, numbers) for p in pays]


def _cn_out(cn: CreditNote, numbers: dict | None = None, returns: dict | None = None) -> CreditNoteOut:
    return CreditNoteOut(
        id=cn.id, credit_note_number=cn.credit_note_number,
        customer_id=cn.customer_id,
        customer_name=cn.customer.legal_name if cn.customer else None,
        invoice_id=cn.invoice_id, invoice_number=(numbers or {}).get(cn.invoice_id),
        credit_note_date=cn.credit_note_date,
        reason=cn.reason, taxable_amount=cn.taxable_amount,
        cgst_amount=cn.cgst_amount, sgst_amount=cn.sgst_amount,
        igst_amount=cn.igst_amount, total_amount=cn.total_amount,
        status=cn.status, notes=cn.notes,
        sales_return_id=cn.sales_return_id, sales_return_number=(returns or {}).get(cn.sales_return_id),
        round_off=cn.round_off or 0, applied_amount=cn.applied_amount,
    )


def _dn_out(dn: DebitNote, numbers: dict | None = None) -> DebitNoteOut:
    return DebitNoteOut(
        id=dn.id, debit_note_number=dn.debit_note_number,
        vendor_id=dn.vendor_id,
        vendor_name=dn.vendor.name if dn.vendor else None,
        purchase_entry_id=dn.purchase_entry_id, entry_number=(numbers or {}).get(dn.purchase_entry_id),
        debit_note_date=dn.debit_note_date,
        reason=dn.reason, total_amount=dn.total_amount,
        status=dn.status, notes=dn.notes,
    )


# ── Customer Payments ──────────────────────────────────────────────────────────

@router.get("/payments")
async def list_payments(
    db: DBSession, user: AuthUser,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("finance.view")
    svc = FinanceService(db)
    pays, total = await svc.list_payments(user.company_id, page=page, page_size=page_size)
    return ApiResponse(success=True, data=await _pays_out(svc, pays),
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.get("/open-invoices")
async def list_open_invoices(db: DBSession, user: AuthUser, customer_id: UUID | None = None):
    """Invoices a receipt can settle, oldest first — for finance users, who may
    have no access to the Sales pages."""
    user.require("finance.view")
    invs = await FinanceService(db).open_invoices(user.company_id, customer_id)
    return ApiResponse(success=True, data=[OpenInvoiceOut(
        id=i.id, invoice_number=i.invoice_number, customer_id=i.customer_id,
        customer_name=i.customer.legal_name if i.customer else None,
        invoice_date=i.invoice_date, due_date=i.due_date, taxable_amount=i.taxable_amount,
        cgst_amount=i.cgst_amount, sgst_amount=i.sgst_amount, igst_amount=i.igst_amount,
        total_amount=i.total_amount, paid_amount=i.paid_amount, balance_amount=i.balance_amount,
    ) for i in invs])


@router.post("/payments", status_code=201)
async def create_payment(body: PaymentCreate, db: DBSession, user: AuthUser):
    user.require("finance.create")
    svc = FinanceService(db)
    try:
        pay = await svc.create_payment(body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=(await _pays_out(svc, [pay]))[0])


@router.get("/payments/{payment_id}")
async def get_payment(payment_id: UUID, db: DBSession, user: AuthUser):
    user.require("finance.view")
    svc = FinanceService(db)
    pay = await svc.get_payment(payment_id, user.company_id)
    if not pay:
        raise HTTPException(404, "Payment not found")
    return ApiResponse(success=True, data=(await _pays_out(svc, [pay]))[0])


# ── Vendor Payments ────────────────────────────────────────────────────────────

@router.get("/vendor-payments")
async def list_vendor_payments(
    db: DBSession, user: AuthUser,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("finance.view")
    svc = FinanceService(db)
    pays, total = await svc.list_vendor_payments(user.company_id, page=page, page_size=page_size)
    return ApiResponse(success=True, data=await _vpays_out(svc, pays),
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.get("/open-bills")
async def list_open_bills(db: DBSession, user: AuthUser, vendor_id: UUID | None = None):
    """GRNs a vendor payment can settle, oldest first."""
    user.require("finance.view")
    svc = FinanceService(db)
    bills = await svc.open_bills(user.company_id, vendor_id)
    debited = await debited_by_entry(db, [e.id for e in bills])
    return ApiResponse(success=True, data=[OpenBillOut(
        id=e.id, entry_number=e.entry_number, vendor_id=e.vendor_id,
        vendor_name=e.vendor.name if e.vendor else None, entry_date=e.entry_date,
        invoice_number=e.invoice_number, invoice_date=e.invoice_date, total_amount=e.total_amount,
        paid_amount=e.paid_amount or 0, balance_amount=owed(e, debited.get(e.id, Decimal("0"))),
    ) for e in bills])


@router.post("/vendor-payments", status_code=201)
async def create_vendor_payment(body: VendorPaymentCreate, db: DBSession, user: AuthUser):
    user.require("finance.create")
    svc = FinanceService(db)
    try:
        vp = await svc.create_vendor_payment(body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=(await _vpays_out(svc, [vp]))[0])


@router.get("/vendor-payments/{payment_id}")
async def get_vendor_payment(payment_id: UUID, db: DBSession, user: AuthUser):
    user.require("finance.view")
    svc = FinanceService(db)
    vp = await svc.get_vendor_payment(payment_id, user.company_id)
    if not vp:
        raise HTTPException(404, "Vendor payment not found")
    return ApiResponse(success=True, data=(await _vpays_out(svc, [vp]))[0])


# ── Money: Bill to Bill, Voucher, ageing, advances, cash & bank (102) ──────────

@router.get("/bill-to-bill/{customer_id}")
async def bill_to_bill(customer_id: UUID, db: DBSession, user: AuthUser):
    """The customer's open lines for a receipt: opening balance left, then
    open invoices oldest first."""
    user.require("finance.view")
    try:
        return ApiResponse(success=True, data=await MoneyService(db).bill_to_bill(user.company_id, customer_id))
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.post("/payments/fifo-preview")
async def receipt_fifo_preview(body: FifoPreviewIn, db: DBSession, user: AuthUser):
    """How a receipt settles the customer's lines oldest first (opening balance first)."""
    user.require("finance.view")
    try:
        return ApiResponse(success=True, data=await MoneyService(db).receipt_fifo(
            user.company_id, body.party_id, body.amount, body.payment_date))
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.get("/voucher/{vendor_id}")
async def voucher(vendor_id: UUID, db: DBSession, user: AuthUser):
    """The vendor's open lines for a payment: opening balance left, then GRNs
    still owed, oldest first."""
    user.require("finance.view")
    try:
        return ApiResponse(success=True, data=await MoneyService(db).voucher(user.company_id, vendor_id))
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.post("/vendor-payments/fifo-preview")
async def voucher_fifo_preview(body: FifoPreviewIn, db: DBSession, user: AuthUser):
    user.require("finance.view")
    try:
        return ApiResponse(success=True, data=await MoneyService(db).voucher_fifo(
            user.company_id, body.party_id, body.amount, body.payment_date))
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.get("/receivables")
async def receivables(db: DBSession, user: AuthUser):
    """What each customer owes, by age."""
    user.require("finance.view")
    return ApiResponse(success=True, data=await MoneyService(db).receivables(user.company_id))


@router.get("/payables")
async def payables(db: DBSession, user: AuthUser):
    """What is owed to each vendor, by age."""
    user.require("finance.view")
    return ApiResponse(success=True, data=await MoneyService(db).payables(user.company_id))


@router.get("/advances")
async def advances(
    db: DBSession, user: AuthUser,
    side: str = Query("customer", pattern="^(customer|vendor)$"), party_id: UUID | None = None,
):
    """Receipts (or vendor payments) with money not yet applied to a bill."""
    user.require("finance.view")
    svc = MoneyService(db)
    data = (await svc.receipt_advances(user.company_id, party_id) if side == "customer"
            else await svc.vendor_advances(user.company_id, party_id))
    return ApiResponse(success=True, data=data)


@router.post("/payments/{payment_id}/apply")
async def apply_receipt(payment_id: UUID, body: ApplyAdvanceIn, db: DBSession, user: AuthUser):
    """Apply what's left of a receipt to the customer's invoices."""
    user.require("finance.create")
    try:
        await MoneyService(db).apply_receipt(user.company_id, payment_id, body)
    except LookupError as e:
        raise HTTPException(404, str(e))
    svc = FinanceService(db)
    pay = await svc.get_payment(payment_id, user.company_id)
    await db.refresh(pay, ["allocations"])
    return ApiResponse(success=True, data=(await _pays_out(svc, [pay]))[0], message="Applied")


@router.post("/vendor-payments/{payment_id}/apply")
async def apply_vendor_payment(payment_id: UUID, body: ApplyAdvanceIn, db: DBSession, user: AuthUser):
    """Apply what's left of a vendor payment to the vendor's GRNs."""
    user.require("finance.create")
    try:
        await MoneyService(db).apply_vendor_payment(user.company_id, payment_id, body)
    except LookupError as e:
        raise HTTPException(404, str(e))
    svc = FinanceService(db)
    vp = await svc.get_vendor_payment(payment_id, user.company_id)
    await db.refresh(vp, ["allocations"])
    return ApiResponse(success=True, data=(await _vpays_out(svc, [vp]))[0], message="Applied")


@router.get("/cash-bank")
async def cash_bank(db: DBSession, user: AuthUser):
    """Money in and out of each cash and bank account."""
    user.require("finance.view")
    return ApiResponse(success=True, data=await MoneyService(db).cash_bank(user.company_id))


@router.get("/cash-bank/transactions")
async def cash_bank_transactions(
    db: DBSession, user: AuthUser, account_id: UUID | None = None,
    from_date: date | None = None, to_date: date | None = None,
):
    """Receipts and payments through one account (none: those with no account), newest first."""
    user.require("finance.view")
    _gst_period(from_date, to_date)
    try:
        return ApiResponse(success=True, data=await MoneyService(db).cash_bank_txns(
            user.company_id, account_id, from_date, to_date))
    except LookupError as e:
        raise HTTPException(404, str(e))


# ── Credit Notes ───────────────────────────────────────────────────────────────

@router.get("/credit-notes")
async def list_credit_notes(
    db: DBSession, user: AuthUser,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("finance.view")
    svc = FinanceService(db)
    cns, total = await svc.list_credit_notes(user.company_id, page=page, page_size=page_size)
    numbers = await svc.invoice_numbers(c.invoice_id for c in cns)
    returns = await svc.return_numbers(c.sales_return_id for c in cns)
    return ApiResponse(success=True, data=[_cn_out(c, numbers, returns) for c in cns],
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.post("/credit-notes", status_code=201)
async def create_credit_note(body: CreditNoteCreate, db: DBSession, user: AuthUser):
    user.require("finance.create")
    svc = FinanceService(db)
    try:
        cn = await svc.create_credit_note(body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=_cn_out(cn, await svc.invoice_numbers([cn.invoice_id]), await svc.return_numbers([cn.sales_return_id])),
                       message=f"Credit note {cn.credit_note_number} issued")


@router.get("/credit-notes/{cn_id}")
async def get_credit_note(cn_id: UUID, db: DBSession, user: AuthUser):
    user.require("finance.view")
    svc = FinanceService(db)
    cn = await svc.get_credit_note(cn_id, user.company_id)
    if not cn:
        raise HTTPException(404, "Credit note not found")
    return ApiResponse(success=True, data=_cn_out(cn, await svc.invoice_numbers([cn.invoice_id]), await svc.return_numbers([cn.sales_return_id])))


# ── Debit Notes ────────────────────────────────────────────────────────────────

@router.get("/debit-notes")
async def list_debit_notes(
    db: DBSession, user: AuthUser,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
):
    user.require("finance.view")
    svc = FinanceService(db)
    dns, total = await svc.list_debit_notes(user.company_id, page=page, page_size=page_size)
    numbers = await svc.entry_numbers(d.purchase_entry_id for d in dns)
    return ApiResponse(success=True, data=[_dn_out(d, numbers) for d in dns],
                       meta=PaginatedMeta(page=page, page_size=page_size, total=total))


@router.post("/debit-notes", status_code=201)
async def create_debit_note(body: DebitNoteCreate, db: DBSession, user: AuthUser):
    user.require("finance.create")
    svc = FinanceService(db)
    try:
        dn = await svc.create_debit_note(body, user.company_id, user.user_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return ApiResponse(success=True, data=_dn_out(dn, await svc.entry_numbers([dn.purchase_entry_id])),
                       message=f"Debit note {dn.debit_note_number} raised")


@router.get("/debit-notes/{dn_id}")
async def get_debit_note(dn_id: UUID, db: DBSession, user: AuthUser):
    user.require("finance.view")
    svc = FinanceService(db)
    dn = await svc.get_debit_note(dn_id, user.company_id)
    if not dn:
        raise HTTPException(404, "Debit note not found")
    return ApiResponse(success=True, data=_dn_out(dn, await svc.entry_numbers([dn.purchase_entry_id])))


# ── Ledger ─────────────────────────────────────────────────────────────────────

@router.get("/ledger/customer/{customer_id}")
async def get_customer_ledger(
    customer_id: UUID, db: DBSession, user: AuthUser,
    from_date: date | None = None, to_date: date | None = None,
):
    user.require("finance.view")
    svc = FinanceService(db)
    entries = await svc.get_customer_ledger(customer_id, user.company_id, from_date, to_date)
    return ApiResponse(success=True, data=entries)


@router.get("/ledger/vendor/{vendor_id}")
async def get_vendor_ledger(
    vendor_id: UUID, db: DBSession, user: AuthUser,
    from_date: date | None = None, to_date: date | None = None,
):
    user.require("finance.view")
    svc = FinanceService(db)
    entries = await svc.get_vendor_ledger(vendor_id, user.company_id, from_date, to_date)
    return ApiResponse(success=True, data=entries)


# ── GST Register ───────────────────────────────────────────────────────────────

def _gst_period(from_date: date | None, to_date: date | None) -> None:
    if from_date and to_date and from_date > to_date:
        raise HTTPException(422, "The From date is after the To date.")


@router.get("/gst/output")
async def gst_output(
    db: DBSession, user: AuthUser,
    from_date: date | None = None, to_date: date | None = None,
):
    """Sales register: invoices (not cancelled) with their GST, in date order."""
    user.require("finance.view")
    _gst_period(from_date, to_date)
    svc = FinanceService(db)
    entries = await svc.get_gst_output(user.company_id, from_date, to_date)
    return ApiResponse(success=True, data=entries)


@router.get("/gst/credit-notes")
async def gst_credit_notes(
    db: DBSession, user: AuthUser,
    from_date: date | None = None, to_date: date | None = None,
):
    """Credit notes with their GST, which reduces output tax for the period."""
    user.require("finance.view")
    _gst_period(from_date, to_date)
    return ApiResponse(success=True, data=await FinanceService(db).get_gst_credit_notes(user.company_id, from_date, to_date))


@router.get("/gst/input")
async def gst_input(
    db: DBSession, user: AuthUser,
    from_date: date | None = None, to_date: date | None = None,
):
    """Purchase register: GRNs (not draft or cancelled) with their GST, in date order."""
    user.require("finance.view")
    _gst_period(from_date, to_date)
    svc = FinanceService(db)
    entries = await svc.get_gst_input(user.company_id, from_date, to_date)
    return ApiResponse(success=True, data=entries)

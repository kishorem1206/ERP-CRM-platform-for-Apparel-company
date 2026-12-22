"""FinanceService: payments, credit/debit notes, ledger, GST register."""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import cast, func, Numeric, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.business_rules import BusinessRulesError
from app.utils.dates import business_today
from app.services.payables import debited_by_entry, owed, owed_expr, settle
from app.models.finance import (
    CreditNote, DebitNote,
    Payment, PaymentAllocation,
    VendorPayment, VendorPaymentAllocation,
)
from app.models.purchase import PurchaseEntry, Vendor
from app.models.sales import Customer, Invoice
from app.schemas.finance import (
    CreditNoteCreate, DebitNoteCreate,
    GSTCreditNoteEntry, GSTInputEntry, GSTOutputEntry,
    LedgerEntry,
    PaymentCreate, VendorPaymentCreate,
)
from app.services.numbering import hold_numbering

ZERO = Decimal("0")


_NUMBER_COLUMNS = {
    "quotation_number", "order_number", "delivery_number", "return_number", "invoice_number",
    "payment_number", "credit_note_number", "debit_note_number",
}


async def _next_seq(db: AsyncSession, prefix: str, company_id: UUID, model_cls) -> str:
    """Next number after the highest one used (or the count, if higher), so a
    deleted record never makes a number come round again and hit the unique
    index."""
    await hold_numbering(db, company_id, model_cls.__tablename__)
    number_field = next(c for c in model_cls.__table__.columns if c.name in _NUMBER_COLUMNS)
    count = (await db.execute(select(func.count()).where(model_cls.company_id == company_id))).scalar() or 0
    highest = (await db.execute(
        select(func.max(cast(func.substring(number_field, f"^{prefix}([0-9]+)$"), Numeric)))
        .where(model_cls.company_id == company_id)
    )).scalar() or 0
    return f"{prefix}{max(count, int(highest)) + 1:05d}"


def _ledger(entries: list[tuple], opening: Decimal, from_date, owed_to_us: bool) -> list[LedgerEntry]:
    """Running balance starting from the party's opening balance. With a From
    date, everything before it is brought forward as one line."""
    entries.sort(key=lambda x: x[0])
    sign = 1 if owed_to_us else -1
    earlier = [e for e in entries if from_date and e[0] < from_date]
    later = [e for e in entries if not (from_date and e[0] < from_date)]
    balance = opening + sum((sign * (e[4] - e[5]) for e in earlier), ZERO)
    ledger: list[LedgerEntry] = []
    if balance:
        # Owed to us shows as a debit on a customer; owed by us as a credit on a vendor.
        amount = abs(balance)
        on_debit = (balance > 0) == owed_to_us
        ledger.append(LedgerEntry(
            entry_date=from_date or (later[0][0] if later else business_today()), doc_type="Opening",
            doc_number="", description="Brought forward" if earlier else "Opening balance",
            debit=amount if on_debit else ZERO, credit=ZERO if on_debit else amount, balance=balance))
    for entry_date, doc_type, doc_number, description, debit, credit in later:
        balance += sign * (debit - credit)
        ledger.append(LedgerEntry(
            entry_date=entry_date, doc_type=doc_type, doc_number=doc_number,
            description=description, debit=debit, credit=credit, balance=balance,
        ))
    return ledger

class FinanceService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ── Payments ───────────────────────────────────────────────────────────────

    async def list_payments(
        self, company_id: UUID, page: int = 1, page_size: int = 50,
    ) -> tuple[list[Payment], int]:
        q = (
            select(Payment)
            .where(Payment.company_id == company_id)
            .options(selectinload(Payment.customer), selectinload(Payment.allocations))
        )
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(Payment.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_payment(self, payment_id: UUID, company_id: UUID) -> Payment | None:
        result = await self.db.execute(
            select(Payment)
            .where(Payment.id == payment_id, Payment.company_id == company_id)
            .options(selectinload(Payment.customer), selectinload(Payment.allocations))
        )
        return result.scalar_one_or_none()

    async def create_payment(self, body: PaymentCreate, company_id: UUID, user_id: UUID) -> Payment:
        """Record a receipt (Bill to Bill) and apply it to the customer's
        opening balance and invoices. Each invoice must be this customer's,
        open, dated on or before the receipt, and take no more than its
        balance — with any settlement discount, which is raised as a credit
        note without GST. The opening balance line takes no more than what's
        left of it. What isn't applied stays on the receipt as an advance.
        Checked before anything is saved."""
        from app.services.money import check_account, customer_opening_used
        now = datetime.now(timezone.utc)
        opening_line = next((a for a in body.allocations if a.kind == "opening"), None)
        bill_lines = [a for a in body.allocations if a.kind == "bill"]
        q = select(Customer).where(Customer.id == body.customer_id, Customer.company_id == company_id)
        if opening_line is not None:
            q = q.with_for_update()  # two receipts can't both take the same opening balance
        customer = (await self.db.execute(q)).scalar_one_or_none()
        if customer is None:
            raise LookupError("Customer not found")
        account = await check_account(self.db, company_id, body.bank_account_id, body.payment_mode)

        invoices: dict[UUID, Invoice] = {}
        if bill_lines:
            # Locked so two receipts at once can't both take the same balance.
            rows = (await self.db.execute(
                select(Invoice).where(Invoice.id.in_([a.invoice_id for a in bill_lines]),
                                      Invoice.company_id == company_id)
                .order_by(Invoice.id).with_for_update()
            )).scalars().all()
            invoices = {i.id: i for i in rows}
        for a in bill_lines:
            inv = invoices.get(a.invoice_id)
            if inv is None:
                raise LookupError("Invoice not found")
            if inv.customer_id != body.customer_id:
                raise BusinessRulesError(
                    "WRONG_CUSTOMER", f"Invoice {inv.invoice_number} isn't {customer.legal_name}'s.")
            if inv.status == "cancelled":
                raise BusinessRulesError("INVOICE_CANCELLED", f"Invoice {inv.invoice_number} is cancelled.")
            if inv.invoice_date > body.payment_date:
                raise BusinessRulesError(
                    "BAD_DATE", f"Invoice {inv.invoice_number} is dated after this receipt, so it can't settle it.")
            # The stored balance also takes off credit notes against the invoice.
            balance = inv.balance_amount.quantize(Decimal("0.01"))
            taken = a.allocated_amount + a.discount_amount
            if taken > balance:
                raise BusinessRulesError(
                    "OVER_ALLOCATED",
                    f"Invoice {inv.invoice_number} has only ₹{max(balance, ZERO):,.2f} left to pay, "
                    f"but ₹{taken:,.2f} was applied"
                    + (f" (₹{a.allocated_amount:,.2f} paid + ₹{a.discount_amount:,.2f} discount)." if a.discount_amount else "."))
        if opening_line is not None:
            used = (await customer_opening_used(self.db, [customer.id])).get(customer.id, ZERO)
            left = ((customer.receivable_opening_balance or ZERO) - used).quantize(Decimal("0.01"))
            if opening_line.allocated_amount > left:
                raise BusinessRulesError(
                    "OVER_OPENING",
                    f"{customer.legal_name}'s opening balance has only ₹{max(left, ZERO):,.2f} left to pay, "
                    f"but ₹{opening_line.allocated_amount:,.2f} was applied to it.")

        payment_number = await _next_seq(self.db, "REC", company_id, Payment)
        payment = Payment(
            company_id=company_id, payment_number=payment_number,
            customer_id=body.customer_id, payment_date=body.payment_date,
            amount=body.amount, payment_mode=body.payment_mode,
            reference=body.reference, bank_account=account.name if account else body.bank_account,
            bank_account_id=account.id if account else None,
            notes=body.notes, created_by=user_id, created_at=now,
        )
        self.db.add(payment)
        await self.db.flush()

        for alloc in body.allocations:
            self.db.add(PaymentAllocation(
                payment_id=payment.id, kind=alloc.kind,
                invoice_id=alloc.invoice_id if alloc.kind == "bill" else None,
                allocated_amount=alloc.allocated_amount, discount_amount=alloc.discount_amount,
            ))
            if alloc.kind != "bill":
                continue
            inv = invoices[alloc.invoice_id]
            inv.paid_amount = (inv.paid_amount + alloc.allocated_amount).quantize(Decimal("0.01"))
            inv.balance_amount = (inv.balance_amount - alloc.allocated_amount - alloc.discount_amount).quantize(Decimal("0.01"))
            inv.status = "paid" if inv.balance_amount <= ZERO else "partial"
            inv.updated_at = now
            if alloc.discount_amount > 0:
                # A settlement discount: a credit note with no GST, all of it on this invoice.
                self.db.add(CreditNote(
                    company_id=company_id, credit_note_number=await _next_seq(self.db, "CN", company_id, CreditNote),
                    customer_id=customer.id, invoice_id=inv.id, credit_note_date=body.payment_date,
                    reason=f"Settlement discount with receipt {payment_number} on invoice {inv.invoice_number}",
                    taxable_amount=ZERO, cgst_amount=ZERO, sgst_amount=ZERO, igst_amount=ZERO,
                    total_amount=alloc.discount_amount, applied_amount=alloc.discount_amount,
                    payment_id=payment.id, created_by=user_id, created_at=now,
                ))
                await self.db.flush()

        await self.db.flush()
        return await self.get_payment(payment.id, company_id)

    async def open_invoices(self, company_id: UUID, customer_id: UUID | None = None) -> list[Invoice]:
        """Invoices with money still to come, oldest first."""
        q = (
            select(Invoice).where(Invoice.company_id == company_id, Invoice.status != "cancelled",
                                  Invoice.balance_amount > 0)
            .options(selectinload(Invoice.customer))
            .order_by(Invoice.invoice_date, Invoice.invoice_number)
        )
        if customer_id:
            q = q.where(Invoice.customer_id == customer_id)
        return (await self.db.execute(q)).scalars().all()

    async def invoice_numbers(self, ids) -> dict[UUID, str]:
        ids = list({i for i in ids if i})
        if not ids:
            return {}
        return dict((await self.db.execute(select(Invoice.id, Invoice.invoice_number).where(Invoice.id.in_(ids)))).all())

    async def return_numbers(self, ids) -> dict[UUID, str]:
        from app.models.sales import SalesReturn
        ids = list({i for i in ids if i})
        if not ids:
            return {}
        return dict((await self.db.execute(
            select(SalesReturn.id, SalesReturn.return_number).where(SalesReturn.id.in_(ids)))).all())

    # ── Vendor Payments ────────────────────────────────────────────────────────

    async def list_vendor_payments(
        self, company_id: UUID, page: int = 1, page_size: int = 50,
    ) -> tuple[list[VendorPayment], int]:
        q = (
            select(VendorPayment)
            .where(VendorPayment.company_id == company_id)
            .options(selectinload(VendorPayment.vendor), selectinload(VendorPayment.allocations))
        )
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(VendorPayment.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_vendor_payment(self, payment_id: UUID, company_id: UUID) -> VendorPayment | None:
        result = await self.db.execute(
            select(VendorPayment)
            .where(VendorPayment.id == payment_id, VendorPayment.company_id == company_id)
            .options(selectinload(VendorPayment.vendor), selectinload(VendorPayment.allocations))
        )
        return result.scalar_one_or_none()

    async def create_vendor_payment(
        self, body: VendorPaymentCreate, company_id: UUID, user_id: UUID,
    ) -> VendorPayment:
        """Record a payment to a vendor (Voucher) and apply it to their
        opening balance and GRNs. Each GRN must be this vendor's, not
        cancelled, received on or before the payment, and take no more than
        it still owes — with any settlement discount taken, which is raised as
        a debit note. The opening balance line takes no more than what's left
        of it. The rest stays as an advance. Checked before anything is saved."""
        from app.services.money import check_account, vendor_opening_used
        now = datetime.now(timezone.utc)
        opening_line = next((a for a in body.allocations if a.kind == "opening"), None)
        bill_lines = [a for a in body.allocations if a.kind == "bill"]
        q = select(Vendor).where(Vendor.id == body.vendor_id, Vendor.company_id == company_id)
        if opening_line is not None:
            q = q.with_for_update()
        vendor = (await self.db.execute(q)).scalar_one_or_none()
        if vendor is None:
            raise LookupError("Vendor not found")
        account = await check_account(self.db, company_id, body.bank_account_id, body.payment_mode, "payment")

        entries: dict[UUID, PurchaseEntry] = {}
        if bill_lines:
            rows = (await self.db.execute(
                select(PurchaseEntry).where(PurchaseEntry.id.in_([a.purchase_entry_id for a in bill_lines]),
                                            PurchaseEntry.company_id == company_id)
                .order_by(PurchaseEntry.id).with_for_update()
            )).scalars().all()
            entries = {e.id: e for e in rows}
        debited = await debited_by_entry(self.db, entries)
        for a in bill_lines:
            pe = entries.get(a.purchase_entry_id)
            if pe is None:
                raise LookupError("GRN not found")
            if pe.vendor_id != body.vendor_id:
                raise BusinessRulesError("WRONG_VENDOR", f"GRN {pe.entry_number} isn't from {vendor.name}.")
            if pe.status in ("cancelled", "draft"):
                raise BusinessRulesError("GRN_NOT_PAYABLE", f"GRN {pe.entry_number} is {pe.status}, so it can't be paid.")
            if pe.entry_date > body.payment_date:
                raise BusinessRulesError(
                    "BAD_DATE", f"GRN {pe.entry_number} is dated after this payment, so it can't settle it.")
            balance = owed(pe, debited.get(pe.id, ZERO))  # less any debit notes
            taken = a.allocated_amount + a.discount_amount
            if taken > balance:
                raise BusinessRulesError(
                    "OVER_ALLOCATED",
                    f"GRN {pe.entry_number} has only ₹{max(balance, ZERO):,.2f} left to pay, "
                    f"but ₹{taken:,.2f} was applied"
                    + (f" (₹{a.allocated_amount:,.2f} paid + ₹{a.discount_amount:,.2f} discount)." if a.discount_amount else "."))
        if opening_line is not None:
            used = (await vendor_opening_used(self.db, [vendor.id])).get(vendor.id, ZERO)
            left = ((vendor.payable_opening_balance or ZERO) - used).quantize(Decimal("0.01"))
            if opening_line.allocated_amount > left:
                raise BusinessRulesError(
                    "OVER_OPENING",
                    f"{vendor.name}'s opening balance has only ₹{max(left, ZERO):,.2f} left to pay, "
                    f"but ₹{opening_line.allocated_amount:,.2f} was applied to it.")

        payment_number = await _next_seq(self.db, "VPY", company_id, VendorPayment)
        vp = VendorPayment(
            company_id=company_id, payment_number=payment_number,
            vendor_id=body.vendor_id, payment_date=body.payment_date,
            amount=body.amount, payment_mode=body.payment_mode,
            reference=body.reference, bank_account=account.name if account else body.bank_account,
            bank_account_id=account.id if account else None,
            notes=body.notes, created_by=user_id, created_at=now,
        )
        self.db.add(vp)
        await self.db.flush()

        for alloc in body.allocations:
            self.db.add(VendorPaymentAllocation(
                vendor_payment_id=vp.id, kind=alloc.kind,
                purchase_entry_id=alloc.purchase_entry_id if alloc.kind == "bill" else None,
                allocated_amount=alloc.allocated_amount, discount_amount=alloc.discount_amount,
            ))
            if alloc.kind != "bill":
                continue
            pe = entries[alloc.purchase_entry_id]
            pe.paid_amount = ((pe.paid_amount or ZERO) + alloc.allocated_amount).quantize(Decimal("0.01"))
            if alloc.discount_amount > 0:
                # A settlement discount taken: a debit note on this GRN.
                self.db.add(DebitNote(
                    company_id=company_id, debit_note_number=await _next_seq(self.db, "DN", company_id, DebitNote),
                    vendor_id=vendor.id, purchase_entry_id=pe.id, debit_note_date=body.payment_date,
                    reason=f"Settlement discount with payment {payment_number} on GRN {pe.entry_number}",
                    total_amount=alloc.discount_amount, vendor_payment_id=vp.id,
                    created_by=user_id, created_at=now,
                ))
                await self.db.flush()
            settle(pe, debited.get(pe.id, ZERO) + alloc.discount_amount)
            pe.updated_at = now

        await self.db.flush()
        return await self.get_vendor_payment(vp.id, company_id)

    async def open_bills(self, company_id: UUID, vendor_id: UUID | None = None) -> list[PurchaseEntry]:
        """GRNs with money still owed, oldest first."""
        q = (
            select(PurchaseEntry).where(
                PurchaseEntry.company_id == company_id, PurchaseEntry.status.notin_(("cancelled", "draft")),
                owed_expr() > 0)
            .options(selectinload(PurchaseEntry.vendor))
            .order_by(PurchaseEntry.entry_date, PurchaseEntry.entry_number)
        )
        if vendor_id:
            q = q.where(PurchaseEntry.vendor_id == vendor_id)
        return (await self.db.execute(q)).scalars().all()

    async def entry_numbers(self, ids) -> dict[UUID, str]:
        ids = list({i for i in ids if i})
        if not ids:
            return {}
        return dict((await self.db.execute(
            select(PurchaseEntry.id, PurchaseEntry.entry_number).where(PurchaseEntry.id.in_(ids)))).all())

    # ── Credit Notes ───────────────────────────────────────────────────────────

    async def list_credit_notes(
        self, company_id: UUID, page: int = 1, page_size: int = 50,
    ) -> tuple[list[CreditNote], int]:
        q = (
            select(CreditNote)
            .where(CreditNote.company_id == company_id)
            .options(selectinload(CreditNote.customer))
        )
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(CreditNote.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_credit_note(self, cn_id: UUID, company_id: UUID) -> CreditNote | None:
        result = await self.db.execute(
            select(CreditNote)
            .where(CreditNote.id == cn_id, CreditNote.company_id == company_id)
            .options(selectinload(CreditNote.customer))
        )
        return result.scalar_one_or_none()

    async def credited_on(self, invoice_id: UUID) -> Decimal:
        """Total of the credit notes issued against an invoice."""
        return (await self.db.execute(
            select(func.coalesce(func.sum(CreditNote.total_amount), 0))
            .where(CreditNote.invoice_id == invoice_id, CreditNote.status != "cancelled")
        )).scalar() or ZERO

    async def create_credit_note(
        self, body: CreditNoteCreate, company_id: UUID, user_id: UUID,
    ) -> CreditNote:
        """Issue a credit note. Against an invoice it must be this customer's,
        open, dated on or before the note, charged the same kind of GST, and
        it takes no more than what's still owed — which it then reduces. With
        no invoice it stays as credit on the customer's account."""
        now = datetime.now(timezone.utc)
        customer = (await self.db.execute(
            select(Customer).where(Customer.id == body.customer_id, Customer.company_id == company_id)
        )).scalar_one_or_none()
        if customer is None:
            raise LookupError("Customer not found")

        inv = None
        if body.invoice_id:
            # Locked so a receipt and a credit note can't both take the same balance.
            inv = (await self.db.execute(
                select(Invoice).where(Invoice.id == body.invoice_id, Invoice.company_id == company_id)
                .with_for_update()
            )).scalar_one_or_none()
            if inv is None:
                raise LookupError("Invoice not found")
            if inv.customer_id != body.customer_id:
                raise BusinessRulesError(
                    "WRONG_CUSTOMER", f"Invoice {inv.invoice_number} isn't {customer.legal_name}'s.")
            if inv.status == "cancelled":
                raise BusinessRulesError("INVOICE_CANCELLED", f"Invoice {inv.invoice_number} is cancelled.")
            if inv.invoice_date > body.credit_note_date:
                raise BusinessRulesError(
                    "BAD_DATE", f"Invoice {inv.invoice_number} is dated after this credit note.")
            if inv.igst_amount > 0 and (body.cgst_amount > 0 or body.sgst_amount > 0):
                raise BusinessRulesError(
                    "TAX_TYPE", f"Invoice {inv.invoice_number} is charged IGST, so its credit note must be too.")
            if (inv.cgst_amount > 0 or inv.sgst_amount > 0) and body.igst_amount > 0:
                raise BusinessRulesError(
                    "TAX_TYPE", f"Invoice {inv.invoice_number} is charged CGST + SGST, so its credit note must be too.")
            balance = inv.balance_amount.quantize(Decimal("0.01"))
            if body.total_amount > balance:
                raise BusinessRulesError(
                    "OVER_CREDITED",
                    f"Invoice {inv.invoice_number} has only ₹{max(balance, ZERO):,.2f} left to pay, so a credit "
                    f"note against it can't be ₹{body.total_amount:,.2f}. Leave the invoice out to keep it as "
                    f"credit on the customer's account.")

        cn_number = await _next_seq(self.db, "CN", company_id, CreditNote)
        cn = CreditNote(
            company_id=company_id, credit_note_number=cn_number,
            customer_id=body.customer_id, invoice_id=body.invoice_id,
            credit_note_date=body.credit_note_date, reason=body.reason,
            taxable_amount=body.taxable_amount, cgst_amount=body.cgst_amount,
            sgst_amount=body.sgst_amount, igst_amount=body.igst_amount,
            total_amount=body.total_amount, notes=body.notes,
            created_by=user_id, created_at=now,
        )
        self.db.add(cn)
        if inv is not None:
            inv.balance_amount = (inv.balance_amount - body.total_amount).quantize(Decimal("0.01"))
            inv.status = "paid" if inv.balance_amount <= ZERO else "partial"
            inv.updated_at = now
        await self.db.flush()
        result = await self.db.execute(
            select(CreditNote).where(CreditNote.id == cn.id)
            .options(selectinload(CreditNote.customer))
        )
        return result.scalar_one()

    # ── Debit Notes ────────────────────────────────────────────────────────────

    async def list_debit_notes(
        self, company_id: UUID, page: int = 1, page_size: int = 50,
    ) -> tuple[list[DebitNote], int]:
        q = (
            select(DebitNote)
            .where(DebitNote.company_id == company_id)
            .options(selectinload(DebitNote.vendor))
        )
        total = (await self.db.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
        q = q.order_by(DebitNote.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        return (await self.db.execute(q)).scalars().all(), total

    async def get_debit_note(self, dn_id: UUID, company_id: UUID) -> DebitNote | None:
        result = await self.db.execute(
            select(DebitNote)
            .where(DebitNote.id == dn_id, DebitNote.company_id == company_id)
            .options(selectinload(DebitNote.vendor))
        )
        return result.scalar_one_or_none()

    async def create_debit_note(
        self, body: DebitNoteCreate, company_id: UUID, user_id: UUID,
    ) -> DebitNote:
        """Raise a debit note on a vendor. Against a GRN it must be from this
        vendor, received, dated on or before the note, and it takes no more
        than is still owed on the GRN — which it then reduces. With no GRN it
        stays on the vendor's account."""
        now = datetime.now(timezone.utc)
        vendor = (await self.db.execute(
            select(Vendor).where(Vendor.id == body.vendor_id, Vendor.company_id == company_id)
        )).scalar_one_or_none()
        if vendor is None:
            raise LookupError("Vendor not found")

        pe = None
        if body.purchase_entry_id:
            # Locked so a payment and a debit note can't both take the same balance.
            pe = (await self.db.execute(
                select(PurchaseEntry).where(PurchaseEntry.id == body.purchase_entry_id,
                                            PurchaseEntry.company_id == company_id)
                .with_for_update()
            )).scalar_one_or_none()
            if pe is None:
                raise LookupError("GRN not found")
            if pe.vendor_id != body.vendor_id:
                raise BusinessRulesError("WRONG_VENDOR", f"GRN {pe.entry_number} isn't from {vendor.name}.")
            if pe.status in ("cancelled", "draft"):
                raise BusinessRulesError("GRN_NOT_PAYABLE", f"GRN {pe.entry_number} is {pe.status}.")
            if pe.entry_date > body.debit_note_date:
                raise BusinessRulesError("BAD_DATE", f"GRN {pe.entry_number} is dated after this debit note.")
            debited = (await debited_by_entry(self.db, [pe.id])).get(pe.id, ZERO)
            balance = owed(pe, debited)
            if body.total_amount > balance:
                raise BusinessRulesError(
                    "OVER_DEBITED",
                    f"GRN {pe.entry_number} has only ₹{max(balance, ZERO):,.2f} left to pay, so a debit note "
                    f"against it can't be ₹{body.total_amount:,.2f}. Leave the GRN out to keep it on the "
                    f"vendor's account.")

        dn_number = await _next_seq(self.db, "DN", company_id, DebitNote)
        dn = DebitNote(
            company_id=company_id, debit_note_number=dn_number,
            vendor_id=body.vendor_id, purchase_entry_id=body.purchase_entry_id,
            debit_note_date=body.debit_note_date, reason=body.reason,
            total_amount=body.total_amount, notes=body.notes,
            created_by=user_id, created_at=now,
        )
        self.db.add(dn)
        if pe is not None:
            settle(pe, debited + body.total_amount)
            pe.updated_at = now
        await self.db.flush()
        result = await self.db.execute(
            select(DebitNote).where(DebitNote.id == dn.id)
            .options(selectinload(DebitNote.vendor))
        )
        return result.scalar_one()

    # ── Customer Ledger ────────────────────────────────────────────────────────

    async def get_customer_ledger(
        self, customer_id: UUID, company_id: UUID,
        from_date=None, to_date=None,
    ) -> list[LedgerEntry]:
        entries: list[tuple] = []

        # Invoices (debit — money owed to us)
        inv_q = select(Invoice).where(
            Invoice.customer_id == customer_id,
            Invoice.company_id == company_id,
            Invoice.status != "cancelled",
        )
        if to_date:
            inv_q = inv_q.where(Invoice.invoice_date <= to_date)
        for inv in (await self.db.execute(inv_q)).scalars().all():
            entries.append((inv.invoice_date, "Invoice", inv.invoice_number,
                            "Sales Invoice", inv.total_amount, ZERO))

        # Payments (credit — money received)
        pay_q = select(Payment).where(
            Payment.customer_id == customer_id,
            Payment.company_id == company_id,
            Payment.status != "cancelled",
        )
        if to_date:
            pay_q = pay_q.where(Payment.payment_date <= to_date)
        for pay in (await self.db.execute(pay_q)).scalars().all():
            entries.append((pay.payment_date, "Payment", pay.payment_number,
                            f"Receipt ({pay.payment_mode})", ZERO, pay.amount))

        # Credit Notes (credit)
        cn_q = select(CreditNote).where(
            CreditNote.customer_id == customer_id,
            CreditNote.company_id == company_id,
            CreditNote.status != "cancelled",
        )
        if to_date:
            cn_q = cn_q.where(CreditNote.credit_note_date <= to_date)
        for cn in (await self.db.execute(cn_q)).scalars().all():
            entries.append((cn.credit_note_date, "CreditNote", cn.credit_note_number,
                            "Credit Note", ZERO, cn.total_amount))

        customer = (await self.db.execute(
            select(Customer).where(Customer.id == customer_id, Customer.company_id == company_id))).scalar_one_or_none()
        opening = (customer.receivable_opening_balance or ZERO) if customer else ZERO
        return _ledger(entries, opening, from_date, owed_to_us=True)

    # ── Vendor Ledger ──────────────────────────────────────────────────────────

    async def get_vendor_ledger(
        self, vendor_id: UUID, company_id: UUID,
        from_date=None, to_date=None,
    ) -> list[LedgerEntry]:
        entries: list[tuple] = []

        # Purchase entries (credit — money we owe vendor)
        pe_q = select(PurchaseEntry).where(
            PurchaseEntry.vendor_id == vendor_id,
            PurchaseEntry.company_id == company_id,
            PurchaseEntry.status.notin_(("cancelled", "draft")),
        )
        if to_date:
            pe_q = pe_q.where(PurchaseEntry.entry_date <= to_date)
        for pe in (await self.db.execute(pe_q)).scalars().all():
            entries.append((pe.entry_date, "Purchase", pe.entry_number,
                            "Purchase Entry", ZERO, pe.total_amount))

        # Vendor Payments (debit — money we paid)
        vp_q = select(VendorPayment).where(
            VendorPayment.vendor_id == vendor_id,
            VendorPayment.company_id == company_id,
            VendorPayment.status != "cancelled",
        )
        if to_date:
            vp_q = vp_q.where(VendorPayment.payment_date <= to_date)
        for vp in (await self.db.execute(vp_q)).scalars().all():
            entries.append((vp.payment_date, "VendorPayment", vp.payment_number,
                            f"Payment ({vp.payment_mode})", vp.amount, ZERO))

        # Debit Notes (debit — reduces what we owe)
        dn_q = select(DebitNote).where(
            DebitNote.vendor_id == vendor_id,
            DebitNote.company_id == company_id,
            DebitNote.status != "cancelled",
        )
        if to_date:
            dn_q = dn_q.where(DebitNote.debit_note_date <= to_date)
        for dn in (await self.db.execute(dn_q)).scalars().all():
            entries.append((dn.debit_note_date, "DebitNote", dn.debit_note_number,
                            "Debit Note", dn.total_amount, ZERO))

        vendor = (await self.db.execute(
            select(Vendor).where(Vendor.id == vendor_id, Vendor.company_id == company_id))).scalar_one_or_none()
        opening = (vendor.payable_opening_balance or ZERO) if vendor else ZERO
        return _ledger(entries, opening, from_date, owed_to_us=False)

    # ── GST Output Register (GSTR-1) ───────────────────────────────────────────

    async def get_gst_output(
        self, company_id: UUID, from_date=None, to_date=None,
    ) -> list[GSTOutputEntry]:
        q = (
            select(Invoice)
            .where(Invoice.company_id == company_id, Invoice.status != "cancelled")
            .options(selectinload(Invoice.customer))
            .order_by(Invoice.invoice_date, Invoice.invoice_number)
        )
        if from_date:
            q = q.where(Invoice.invoice_date >= from_date)
        if to_date:
            q = q.where(Invoice.invoice_date <= to_date)
        invoices = (await self.db.execute(q)).scalars().all()
        return [
            GSTOutputEntry(
                invoice_date=inv.invoice_date,
                invoice_number=inv.invoice_number,
                customer_name=inv.customer.legal_name if inv.customer else "",
                gstin=inv.customer.gstin if inv.customer else None,
                taxable_amount=inv.taxable_amount,
                cgst_amount=inv.cgst_amount,
                sgst_amount=inv.sgst_amount,
                igst_amount=inv.igst_amount,
                total_amount=inv.total_amount,
            )
            for inv in invoices
        ]

    # ── GST on credit notes (reduces output tax) ──────────────────────────────

    async def get_gst_credit_notes(
        self, company_id: UUID, from_date=None, to_date=None,
    ) -> list[GSTCreditNoteEntry]:
        q = (
            select(CreditNote, Invoice.invoice_number)
            .outerjoin(Invoice, Invoice.id == CreditNote.invoice_id)
            .where(CreditNote.company_id == company_id, CreditNote.status != "cancelled")
            .options(selectinload(CreditNote.customer))
            .order_by(CreditNote.credit_note_date, CreditNote.credit_note_number)
        )
        if from_date:
            q = q.where(CreditNote.credit_note_date >= from_date)
        if to_date:
            q = q.where(CreditNote.credit_note_date <= to_date)
        return [
            GSTCreditNoteEntry(
                credit_note_date=cn.credit_note_date, credit_note_number=cn.credit_note_number,
                customer_name=cn.customer.legal_name if cn.customer else "",
                gstin=cn.customer.gstin if cn.customer else None, invoice_number=inv_no,
                taxable_amount=cn.taxable_amount, cgst_amount=cn.cgst_amount, sgst_amount=cn.sgst_amount,
                igst_amount=cn.igst_amount, total_amount=cn.total_amount,
            )
            for cn, inv_no in (await self.db.execute(q)).all()
        ]

    # ── GST Input Register (purchases) ────────────────────────────────────────

    async def get_gst_input(
        self, company_id: UUID, from_date=None, to_date=None,
    ) -> list[GSTInputEntry]:
        q = (
            select(PurchaseEntry)
            .where(PurchaseEntry.company_id == company_id, PurchaseEntry.status.notin_(("draft", "cancelled")))
            .options(selectinload(PurchaseEntry.vendor))
            .order_by(PurchaseEntry.entry_date, PurchaseEntry.entry_number)
        )
        if from_date:
            q = q.where(PurchaseEntry.entry_date >= from_date)
        if to_date:
            q = q.where(PurchaseEntry.entry_date <= to_date)
        entries = (await self.db.execute(q)).scalars().all()
        return [
            GSTInputEntry(
                entry_date=pe.entry_date,
                entry_number=pe.entry_number,
                vendor_name=pe.vendor.name if pe.vendor else "",
                gstin=pe.vendor.gstin if pe.vendor else None,
                invoice_number=pe.invoice_number,
                taxable_amount=pe.taxable_amount,
                cgst_amount=pe.cgst_amount,
                sgst_amount=pe.sgst_amount,
                igst_amount=pe.igst_amount,
                total_amount=pe.total_amount,
            )
            for pe in entries
        ]

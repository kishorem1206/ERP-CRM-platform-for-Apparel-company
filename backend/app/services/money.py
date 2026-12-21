"""Money (102): Bill to Bill for receipts and Voucher for vendor payments.

Both work over a party's open lines: what's left of its opening balance first,
then its open bills (invoices, or GRNs) oldest first. Also the receivables and
payables ageing, advances (money not yet applied to a bill) and the balance of
each cash or bank account."""
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.utils.dates import business_today
from app.domain.business_rules import BusinessRulesError
from app.models.company import CompanyBankAccount
from app.models.finance import (
    CreditNote, DebitNote, Payment, PaymentAllocation, VendorPayment, VendorPaymentAllocation,
)
from app.models.purchase import PurchaseEntry, Vendor
from app.models.sales import Customer, Invoice, ProformaInvoice, SalesOrder
from app.schemas.finance import (
    AdvanceOut, AgeingRowOut, ApplyAdvanceIn, BillRowOut, BillToBillOut, CashBankAccountOut,
    CashBankTxnOut, FifoLineOut, FifoPreviewOut,
)
from app.services.payables import debited_by_entry, owed, owed_expr, settle

ZERO = Decimal("0")
CENT = Decimal("0.01")


# ── Shared checks ──────────────────────────────────────────────────────────────

async def check_account(
    db: AsyncSession, company_id: UUID, account_id: UUID | None, mode: str, what: str = "receipt",
) -> CompanyBankAccount | None:
    """The company's cash or bank account the money went into (or came out
    of): in use, and cash only with a cash account."""
    if account_id is None:
        return None
    account = (await db.execute(select(CompanyBankAccount).where(
        CompanyBankAccount.id == account_id, CompanyBankAccount.company_id == company_id)
    )).scalar_one_or_none()
    if account is None:
        raise LookupError("Account not found")
    if not account.is_active:
        raise BusinessRulesError("ACCOUNT_INACTIVE", f"{account.name} is no longer in use.")
    if (account.kind == "cash") != (mode == "cash"):
        raise BusinessRulesError(
            "WRONG_ACCOUNT",
            "Cash goes to a cash account." if mode == "cash"
            else f"{account.name} is a cash account; a {mode.upper()} {what} goes to a bank account.")
    return account


async def customer_opening_used(db: AsyncSession, customer_ids) -> dict[UUID, Decimal]:
    """How much of each customer's opening balance receipts have paid."""
    ids = list({i for i in customer_ids if i})
    if not ids:
        return {}
    rows = (await db.execute(
        select(Payment.customer_id, func.sum(PaymentAllocation.allocated_amount))
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(Payment.customer_id.in_(ids), Payment.status != "cancelled", PaymentAllocation.kind == "opening")
        .group_by(Payment.customer_id)
    )).all()
    return {r[0]: Decimal(r[1] or 0) for r in rows}


async def vendor_opening_used(db: AsyncSession, vendor_ids) -> dict[UUID, Decimal]:
    """How much of each vendor's opening balance payments have paid."""
    ids = list({i for i in vendor_ids if i})
    if not ids:
        return {}
    rows = (await db.execute(
        select(VendorPayment.vendor_id, func.sum(VendorPaymentAllocation.allocated_amount))
        .join(VendorPayment, VendorPayment.id == VendorPaymentAllocation.vendor_payment_id)
        .where(VendorPayment.vendor_id.in_(ids), VendorPayment.status != "cancelled",
               VendorPaymentAllocation.kind == "opening")
        .group_by(VendorPayment.vendor_id)
    )).all()
    return {r[0]: Decimal(r[1] or 0) for r in rows}


def fifo(rows: list[BillRowOut], amount: Decimal) -> FifoPreviewOut:
    """Spread an amount over the rows in order (opening balance first, then
    the oldest bill); what's left over is an advance."""
    left = amount
    lines = []
    for r in rows:
        take = min(left, r.balance) if left > 0 else ZERO
        lines.append(FifoLineOut(kind=r.kind, id=r.id, number=r.number, balance=r.balance, take=take))
        left -= take
    return FifoPreviewOut(lines=lines, applied=amount - left, advance=left)


def _bucket(row: AgeingRowOut, days: int, balance: Decimal) -> None:
    if days <= 0:
        row.not_due += balance
    elif days <= 30:
        row.d1_30 += balance
    elif days <= 60:
        row.d31_60 += balance
    elif days <= 90:
        row.d61_90 += balance
    else:
        row.d90_plus += balance


# Credit notes not taken by an invoice: all of one with no invoice, and what a
# return's note left over after settling its invoice.
_CN_ON_ACCOUNT = CreditNote.total_amount - func.coalesce(
    CreditNote.applied_amount, case((CreditNote.invoice_id.is_(None), 0), else_=CreditNote.total_amount))


class MoneyService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ── Bill to Bill (customers) ───────────────────────────────────────────────

    async def _customer(self, company_id: UUID, customer_id: UUID) -> Customer:
        c = (await self.db.execute(
            select(Customer).where(Customer.id == customer_id, Customer.company_id == company_id)
        )).scalar_one_or_none()
        if c is None:
            raise LookupError("Customer not found")
        return c

    async def _customer_advances(self, company_id: UUID, customer_ids=None) -> dict[UUID, Decimal]:
        applied = (select(func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0))
                   .where(PaymentAllocation.payment_id == Payment.id).correlate(Payment).scalar_subquery())
        q = (select(Payment.customer_id, func.sum(Payment.amount - applied))
             .where(Payment.company_id == company_id, Payment.status != "cancelled")
             .group_by(Payment.customer_id))
        if customer_ids is not None:
            q = q.where(Payment.customer_id.in_(list(customer_ids)))
        return {r[0]: Decimal(r[1] or 0) for r in (await self.db.execute(q)).all()}

    async def _customer_credits(self, company_id: UUID, customer_ids=None) -> dict[UUID, Decimal]:
        q = (select(CreditNote.customer_id, func.sum(_CN_ON_ACCOUNT))
             .where(CreditNote.company_id == company_id, CreditNote.status != "cancelled")
             .group_by(CreditNote.customer_id))
        if customer_ids is not None:
            q = q.where(CreditNote.customer_id.in_(list(customer_ids)))
        return {r[0]: Decimal(r[1] or 0) for r in (await self.db.execute(q)).all()}

    async def bill_to_bill(self, company_id: UUID, customer_id: UUID) -> BillToBillOut:
        """The customer's open lines: what's left of the opening balance, then
        each open invoice oldest first."""
        cust = await self._customer(company_id, customer_id)
        today = business_today()
        opening = (cust.receivable_opening_balance or ZERO).quantize(CENT)
        used = (await customer_opening_used(self.db, [cust.id])).get(cust.id, ZERO)
        rows: list[BillRowOut] = []
        if opening - used > 0:
            rows.append(BillRowOut(kind="opening", number="Opening balance", amount=opening,
                                   paid=used, balance=(opening - used).quantize(CENT)))
        invoices = (await self.db.execute(
            select(Invoice).where(Invoice.company_id == company_id, Invoice.customer_id == cust.id,
                                  Invoice.status != "cancelled", Invoice.balance_amount > 0)
            .order_by(Invoice.invoice_date, Invoice.invoice_number)
        )).scalars().all()
        credited = dict((await self.db.execute(
            select(CreditNote.invoice_id, func.sum(func.coalesce(CreditNote.applied_amount, CreditNote.total_amount)))
            .where(CreditNote.invoice_id.in_([i.id for i in invoices]), CreditNote.status != "cancelled")
            .group_by(CreditNote.invoice_id)
        )).all()) if invoices else {}
        for inv in invoices:
            due = inv.due_date or (inv.invoice_date + timedelta(days=cust.credit_days or 0))
            rows.append(BillRowOut(
                kind="bill", id=inv.id, number=inv.invoice_number, bill_date=inv.invoice_date, due_date=due,
                amount=inv.total_amount, credited=Decimal(credited.get(inv.id) or 0), paid=inv.paid_amount or ZERO,
                balance=inv.balance_amount, overdue_days=max((today - due).days, 0)))
        return BillToBillOut(
            party_id=cust.id, party_name=cust.legal_name, opening_balance=opening, rows=rows,
            outstanding=sum((r.balance for r in rows), ZERO),
            advances=(await self._customer_advances(company_id, [cust.id])).get(cust.id, ZERO),
            credits=(await self._customer_credits(company_id, [cust.id])).get(cust.id, ZERO),
        )

    async def receipt_fifo(self, company_id: UUID, customer_id: UUID, amount: Decimal, on: date) -> FifoPreviewOut:
        """How a receipt of this amount on this date settles the customer's
        lines oldest first. Invoices dated after the receipt are left out."""
        b2b = await self.bill_to_bill(company_id, customer_id)
        return fifo([r for r in b2b.rows if r.kind == "opening" or r.bill_date <= on], amount)

    # ── Voucher (vendors) ──────────────────────────────────────────────────────

    async def _vendor(self, company_id: UUID, vendor_id: UUID) -> Vendor:
        v = (await self.db.execute(
            select(Vendor).where(Vendor.id == vendor_id, Vendor.company_id == company_id)
        )).scalar_one_or_none()
        if v is None:
            raise LookupError("Vendor not found")
        return v

    async def _vendor_advances(self, company_id: UUID, vendor_ids=None) -> dict[UUID, Decimal]:
        applied = (select(func.coalesce(func.sum(VendorPaymentAllocation.allocated_amount), 0))
                   .where(VendorPaymentAllocation.vendor_payment_id == VendorPayment.id)
                   .correlate(VendorPayment).scalar_subquery())
        q = (select(VendorPayment.vendor_id, func.sum(VendorPayment.amount - applied))
             .where(VendorPayment.company_id == company_id, VendorPayment.status != "cancelled")
             .group_by(VendorPayment.vendor_id))
        if vendor_ids is not None:
            q = q.where(VendorPayment.vendor_id.in_(list(vendor_ids)))
        return {r[0]: Decimal(r[1] or 0) for r in (await self.db.execute(q)).all()}

    async def _vendor_credits(self, company_id: UUID, vendor_ids=None) -> dict[UUID, Decimal]:
        """Debit notes on the vendor's account (not against a GRN)."""
        q = (select(DebitNote.vendor_id, func.sum(DebitNote.total_amount))
             .where(DebitNote.company_id == company_id, DebitNote.status != "cancelled",
                    DebitNote.purchase_entry_id.is_(None))
             .group_by(DebitNote.vendor_id))
        if vendor_ids is not None:
            q = q.where(DebitNote.vendor_id.in_(list(vendor_ids)))
        return {r[0]: Decimal(r[1] or 0) for r in (await self.db.execute(q)).all()}

    async def _open_grns(self, company_id: UUID, vendor_id: UUID | None = None) -> list[PurchaseEntry]:
        q = (select(PurchaseEntry).where(
                PurchaseEntry.company_id == company_id, PurchaseEntry.status.notin_(("cancelled", "draft")),
                owed_expr() > 0)
             .order_by(PurchaseEntry.entry_date, PurchaseEntry.entry_number))
        if vendor_id:
            q = q.where(PurchaseEntry.vendor_id == vendor_id)
        return (await self.db.execute(q)).scalars().all()

    async def voucher(self, company_id: UUID, vendor_id: UUID) -> BillToBillOut:
        """The vendor's open lines: what's left of the opening balance, then
        each GRN still owed, oldest first."""
        ven = await self._vendor(company_id, vendor_id)
        today = business_today()
        opening = (ven.payable_opening_balance or ZERO).quantize(CENT)
        used = (await vendor_opening_used(self.db, [ven.id])).get(ven.id, ZERO)
        rows: list[BillRowOut] = []
        if opening - used > 0:
            rows.append(BillRowOut(kind="opening", number="Opening balance", amount=opening,
                                   paid=used, balance=(opening - used).quantize(CENT)))
        grns = await self._open_grns(company_id, ven.id)
        debited = await debited_by_entry(self.db, [e.id for e in grns])
        for e in grns:
            due = e.entry_date + timedelta(days=ven.payment_terms or 0)
            rows.append(BillRowOut(
                kind="bill", id=e.id, number=e.entry_number, bill_date=e.entry_date, due_date=due,
                reference=e.invoice_number, amount=e.total_amount, credited=debited.get(e.id, ZERO),
                paid=e.paid_amount or ZERO, balance=owed(e, debited.get(e.id, ZERO)),
                overdue_days=max((today - due).days, 0)))
        return BillToBillOut(
            party_id=ven.id, party_name=ven.name, opening_balance=opening, rows=rows,
            outstanding=sum((r.balance for r in rows), ZERO),
            advances=(await self._vendor_advances(company_id, [ven.id])).get(ven.id, ZERO),
            credits=(await self._vendor_credits(company_id, [ven.id])).get(ven.id, ZERO),
        )

    async def voucher_fifo(self, company_id: UUID, vendor_id: UUID, amount: Decimal, on: date) -> FifoPreviewOut:
        v = await self.voucher(company_id, vendor_id)
        return fifo([r for r in v.rows if r.kind == "opening" or r.bill_date <= on], amount)

    # ── Ageing ─────────────────────────────────────────────────────────────────

    async def receivables(self, company_id: UUID) -> list[AgeingRowOut]:
        """What each customer owes: opening balance left, open invoices by how
        long they're overdue, less advances and credit on account."""
        today = business_today()
        customers = {c.id: c for c in (await self.db.execute(
            select(Customer).where(Customer.company_id == company_id))).scalars().all()}
        rows: dict[UUID, AgeingRowOut] = {}

        def row(cid: UUID) -> AgeingRowOut:
            if cid not in rows:
                rows[cid] = AgeingRowOut(party_id=cid, party_name=customers[cid].legal_name)
            return rows[cid]

        used = await customer_opening_used(self.db, customers)
        for c in customers.values():
            left = (c.receivable_opening_balance or ZERO) - used.get(c.id, ZERO)
            if left > 0:
                row(c.id).opening = left.quantize(CENT)
        for inv in (await self.db.execute(
            select(Invoice).where(Invoice.company_id == company_id, Invoice.status != "cancelled",
                                  Invoice.balance_amount > 0)
        )).scalars().all():
            if inv.customer_id not in customers:
                continue
            r = row(inv.customer_id)
            due = inv.due_date or (inv.invoice_date + timedelta(days=customers[inv.customer_id].credit_days or 0))
            r.bills += 1
            _bucket(r, (today - due).days, inv.balance_amount)
            if due == today:
                r.due_today += inv.balance_amount
        for cid, amt in (await self._customer_advances(company_id)).items():
            if amt > 0 and cid in customers:
                row(cid).advances = amt
        for cid, amt in (await self._customer_credits(company_id)).items():
            if amt > 0 and cid in customers:
                row(cid).credits = amt
        return self._finish(rows)

    async def payables(self, company_id: UUID) -> list[AgeingRowOut]:
        """What we owe each vendor: opening balance left, GRNs still owed by
        how long they're overdue, less advances paid and debit notes on account."""
        today = business_today()
        vendors = {v.id: v for v in (await self.db.execute(
            select(Vendor).where(Vendor.company_id == company_id))).scalars().all()}
        rows: dict[UUID, AgeingRowOut] = {}

        def row(vid: UUID) -> AgeingRowOut:
            if vid not in rows:
                rows[vid] = AgeingRowOut(party_id=vid, party_name=vendors[vid].name)
            return rows[vid]

        used = await vendor_opening_used(self.db, vendors)
        for v in vendors.values():
            left = (v.payable_opening_balance or ZERO) - used.get(v.id, ZERO)
            if left > 0:
                row(v.id).opening = left.quantize(CENT)
        grns = await self._open_grns(company_id)
        debited = await debited_by_entry(self.db, [e.id for e in grns])
        for e in grns:
            if e.vendor_id not in vendors:
                continue
            r = row(e.vendor_id)
            due = e.entry_date + timedelta(days=vendors[e.vendor_id].payment_terms or 0)
            bal = owed(e, debited.get(e.id, ZERO))
            r.bills += 1
            _bucket(r, (today - due).days, bal)
            if due == today:
                r.due_today += bal
        for vid, amt in (await self._vendor_advances(company_id)).items():
            if amt > 0 and vid in vendors:
                row(vid).advances = amt
        for vid, amt in (await self._vendor_credits(company_id)).items():
            if amt > 0 and vid in vendors:
                row(vid).credits = amt
        return self._finish(rows)

    @staticmethod
    def _finish(rows: dict[UUID, AgeingRowOut]) -> list[AgeingRowOut]:
        for r in rows.values():
            r.outstanding = r.opening + r.not_due + r.d1_30 + r.d31_60 + r.d61_90 + r.d90_plus
            r.net = r.outstanding - r.advances - r.credits
        return sorted(rows.values(), key=lambda r: (-r.outstanding, r.party_name.lower()))

    # ── Advances ───────────────────────────────────────────────────────────────

    async def receipt_advances(self, company_id: UUID, customer_id: UUID | None = None) -> list[AdvanceOut]:
        """Receipts with money not yet applied to an invoice, oldest first."""
        applied = (select(func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0))
                   .where(PaymentAllocation.payment_id == Payment.id).correlate(Payment).scalar_subquery())
        q = (select(Payment, applied, Customer.legal_name, SalesOrder.order_number, SalesOrder.customer_po_number,
                    ProformaInvoice.proforma_number)
             .join(Customer, Customer.id == Payment.customer_id)
             .outerjoin(SalesOrder, SalesOrder.id == Payment.sales_order_id)
             .outerjoin(ProformaInvoice, ProformaInvoice.id == Payment.proforma_id)
             .where(Payment.company_id == company_id, Payment.status != "cancelled", Payment.amount > applied)
             .order_by(Payment.payment_date, Payment.payment_number))
        if customer_id:
            q = q.where(Payment.customer_id == customer_id)
        return [AdvanceOut(
            id=p.id, number=p.payment_number, party_id=p.customer_id, party_name=name,
            payment_date=p.payment_date, amount=p.amount, applied=Decimal(ap), unapplied=p.amount - Decimal(ap),
            payment_mode=p.payment_mode, reference=p.reference, order_number=po or so_no, proforma_number=pf,
        ) for p, ap, name, so_no, po, pf in (await self.db.execute(q)).all()]

    async def vendor_advances(self, company_id: UUID, vendor_id: UUID | None = None) -> list[AdvanceOut]:
        applied = (select(func.coalesce(func.sum(VendorPaymentAllocation.allocated_amount), 0))
                   .where(VendorPaymentAllocation.vendor_payment_id == VendorPayment.id)
                   .correlate(VendorPayment).scalar_subquery())
        q = (select(VendorPayment, applied, Vendor.name)
             .join(Vendor, Vendor.id == VendorPayment.vendor_id)
             .where(VendorPayment.company_id == company_id, VendorPayment.status != "cancelled",
                    VendorPayment.amount > applied)
             .order_by(VendorPayment.payment_date, VendorPayment.payment_number))
        if vendor_id:
            q = q.where(VendorPayment.vendor_id == vendor_id)
        return [AdvanceOut(
            id=p.id, number=p.payment_number, party_id=p.vendor_id, party_name=name,
            payment_date=p.payment_date, amount=p.amount, applied=Decimal(ap), unapplied=p.amount - Decimal(ap),
            payment_mode=p.payment_mode, reference=p.reference,
        ) for p, ap, name in (await self.db.execute(q)).all()]

    async def apply_receipt(self, company_id: UUID, payment_id: UUID, body: ApplyAdvanceIn) -> Payment:
        """Apply the unapplied part of a receipt to the customer's invoices —
        any invoice, also one dated after the receipt (an advance)."""
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        pay = (await self.db.execute(
            select(Payment).where(Payment.id == payment_id, Payment.company_id == company_id).with_for_update()
        )).scalar_one_or_none()
        if pay is None:
            raise LookupError("Receipt not found")
        if pay.status == "cancelled":
            raise BusinessRulesError("PAYMENT_CANCELLED", f"Receipt {pay.payment_number} is cancelled.")
        applied = (await self.db.execute(
            select(func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0))
            .where(PaymentAllocation.payment_id == pay.id))).scalar() or ZERO
        unapplied = pay.amount - Decimal(applied)
        want = sum((x.amount for x in body.lines), ZERO)
        if want > unapplied:
            raise BusinessRulesError(
                "OVER_APPLIED", f"Receipt {pay.payment_number} has only ₹{max(unapplied, ZERO):,.2f} not yet "
                                f"applied, but ₹{want:,.2f} was applied.")
        invoices = {i.id: i for i in (await self.db.execute(
            select(Invoice).where(Invoice.id.in_([x.bill_id for x in body.lines]), Invoice.company_id == company_id)
            .order_by(Invoice.id).with_for_update())).scalars().all()}
        existing = {a.invoice_id: a for a in (await self.db.execute(
            select(PaymentAllocation).where(PaymentAllocation.payment_id == pay.id,
                                            PaymentAllocation.kind == "bill"))).scalars().all()}
        for x in body.lines:
            inv = invoices.get(x.bill_id)
            if inv is None:
                raise LookupError("Invoice not found")
            if inv.customer_id != pay.customer_id:
                raise BusinessRulesError("WRONG_CUSTOMER", f"Invoice {inv.invoice_number} is another customer's.")
            if inv.status == "cancelled":
                raise BusinessRulesError("INVOICE_CANCELLED", f"Invoice {inv.invoice_number} is cancelled.")
            if x.amount > inv.balance_amount:
                raise BusinessRulesError(
                    "OVER_ALLOCATED", f"Invoice {inv.invoice_number} has only ₹{max(inv.balance_amount, ZERO):,.2f} "
                                      f"left to pay, but ₹{x.amount:,.2f} was applied.")
        for x in body.lines:
            inv = invoices[x.bill_id]
            if x.bill_id in existing:
                existing[x.bill_id].allocated_amount += x.amount
            else:
                self.db.add(PaymentAllocation(payment_id=pay.id, invoice_id=inv.id, kind="bill",
                                              allocated_amount=x.amount))
            inv.paid_amount = ((inv.paid_amount or ZERO) + x.amount).quantize(CENT)
            inv.balance_amount = (inv.balance_amount - x.amount).quantize(CENT)
            inv.status = "paid" if inv.balance_amount <= ZERO else "partial"
            inv.updated_at = now
        await self.db.flush()
        return pay

    async def apply_vendor_payment(self, company_id: UUID, payment_id: UUID, body: ApplyAdvanceIn) -> VendorPayment:
        """Apply the unapplied part of a vendor payment to the vendor's GRNs."""
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        vp = (await self.db.execute(
            select(VendorPayment).where(VendorPayment.id == payment_id, VendorPayment.company_id == company_id)
            .with_for_update())).scalar_one_or_none()
        if vp is None:
            raise LookupError("Vendor payment not found")
        if vp.status == "cancelled":
            raise BusinessRulesError("PAYMENT_CANCELLED", f"Payment {vp.payment_number} is cancelled.")
        applied = (await self.db.execute(
            select(func.coalesce(func.sum(VendorPaymentAllocation.allocated_amount), 0))
            .where(VendorPaymentAllocation.vendor_payment_id == vp.id))).scalar() or ZERO
        unapplied = vp.amount - Decimal(applied)
        want = sum((x.amount for x in body.lines), ZERO)
        if want > unapplied:
            raise BusinessRulesError(
                "OVER_APPLIED", f"Payment {vp.payment_number} has only ₹{max(unapplied, ZERO):,.2f} not yet "
                                f"applied, but ₹{want:,.2f} was applied.")
        entries = {e.id: e for e in (await self.db.execute(
            select(PurchaseEntry).where(PurchaseEntry.id.in_([x.bill_id for x in body.lines]),
                                        PurchaseEntry.company_id == company_id)
            .order_by(PurchaseEntry.id).with_for_update())).scalars().all()}
        debited = await debited_by_entry(self.db, entries)
        existing = {a.purchase_entry_id: a for a in (await self.db.execute(
            select(VendorPaymentAllocation).where(VendorPaymentAllocation.vendor_payment_id == vp.id,
                                                  VendorPaymentAllocation.kind == "bill"))).scalars().all()}
        for x in body.lines:
            pe = entries.get(x.bill_id)
            if pe is None:
                raise LookupError("GRN not found")
            if pe.vendor_id != vp.vendor_id:
                raise BusinessRulesError("WRONG_VENDOR", f"GRN {pe.entry_number} is from another vendor.")
            if pe.status in ("cancelled", "draft"):
                raise BusinessRulesError("GRN_NOT_PAYABLE", f"GRN {pe.entry_number} is {pe.status}, so it can't be paid.")
            bal = owed(pe, debited.get(pe.id, ZERO))
            if x.amount > bal:
                raise BusinessRulesError(
                    "OVER_ALLOCATED", f"GRN {pe.entry_number} has only ₹{max(bal, ZERO):,.2f} left to pay, "
                                      f"but ₹{x.amount:,.2f} was applied.")
        for x in body.lines:
            pe = entries[x.bill_id]
            if x.bill_id in existing:
                existing[x.bill_id].allocated_amount += x.amount
            else:
                self.db.add(VendorPaymentAllocation(vendor_payment_id=vp.id, purchase_entry_id=pe.id, kind="bill",
                                                    allocated_amount=x.amount))
            pe.paid_amount = ((pe.paid_amount or ZERO) + x.amount).quantize(CENT)
            settle(pe, debited.get(pe.id, ZERO))
            pe.updated_at = now
        await self.db.flush()
        return vp

    # ── Cash & bank ────────────────────────────────────────────────────────────

    async def cash_bank(self, company_id: UUID) -> list[CashBankAccountOut]:
        """Each cash or bank account: receipts in, vendor payments out. Money
        recorded with no account chosen shows under "Not assigned"."""
        ins = {r[0]: (Decimal(r[1] or 0), r[2]) for r in (await self.db.execute(
            select(Payment.bank_account_id, func.sum(Payment.amount), func.count())
            .where(Payment.company_id == company_id, Payment.status != "cancelled")
            .group_by(Payment.bank_account_id))).all()}
        outs = {r[0]: (Decimal(r[1] or 0), r[2]) for r in (await self.db.execute(
            select(VendorPayment.bank_account_id, func.sum(VendorPayment.amount), func.count())
            .where(VendorPayment.company_id == company_id, VendorPayment.status != "cancelled")
            .group_by(VendorPayment.bank_account_id))).all()}
        accounts = (await self.db.execute(
            select(CompanyBankAccount).where(CompanyBankAccount.company_id == company_id)
            .order_by(CompanyBankAccount.kind.desc(), CompanyBankAccount.name))).scalars().all()
        out = []
        for a in accounts:
            i, ic = ins.get(a.id, (ZERO, 0))
            o, oc = outs.get(a.id, (ZERO, 0))
            if not a.is_active and not (ic or oc):
                continue
            out.append(CashBankAccountOut(id=a.id, name=a.name, kind=a.kind, is_active=a.is_active,
                                          money_in=i, money_out=o, balance=i - o, count=ic + oc))
        i, ic = ins.get(None, (ZERO, 0))
        o, oc = outs.get(None, (ZERO, 0))
        if ic or oc:
            out.append(CashBankAccountOut(id=None, name="Not assigned", kind="unassigned",
                                          money_in=i, money_out=o, balance=i - o, count=ic + oc))
        return out

    async def cash_bank_txns(
        self, company_id: UUID, account_id: UUID | None, from_date: date | None = None,
        to_date: date | None = None, limit: int = 500,
    ) -> list[CashBankTxnOut]:
        """Receipts and vendor payments through one account (or with none),
        newest first, with the running balance."""
        if account_id is not None:
            exists = (await self.db.execute(select(CompanyBankAccount.id).where(
                CompanyBankAccount.id == account_id, CompanyBankAccount.company_id == company_id))).scalar()
            if exists is None:
                raise LookupError("Account not found")
        pq = (select(Payment, Customer.legal_name).join(Customer, Customer.id == Payment.customer_id)
              .where(Payment.company_id == company_id, Payment.status != "cancelled",
                     Payment.bank_account_id == account_id if account_id else Payment.bank_account_id.is_(None)))
        vq = (select(VendorPayment, Vendor.name).join(Vendor, Vendor.id == VendorPayment.vendor_id)
              .where(VendorPayment.company_id == company_id, VendorPayment.status != "cancelled",
                     VendorPayment.bank_account_id == account_id if account_id
                     else VendorPayment.bank_account_id.is_(None)))
        if to_date:
            pq = pq.where(Payment.payment_date <= to_date)
            vq = vq.where(VendorPayment.payment_date <= to_date)
        txns = [(p.payment_date, p.created_at, CashBankTxnOut(
                    id=p.id, direction="in", number=p.payment_number, txn_date=p.payment_date, party_name=n,
                    payment_mode=p.payment_mode, reference=p.reference, amount=p.amount))
                for p, n in (await self.db.execute(pq)).all()]
        txns += [(p.payment_date, p.created_at, CashBankTxnOut(
                    id=p.id, direction="out", number=p.payment_number, txn_date=p.payment_date, party_name=n,
                    payment_mode=p.payment_mode, reference=p.reference, amount=p.amount))
                 for p, n in (await self.db.execute(vq)).all()]
        txns.sort(key=lambda t: (t[0], t[1].timestamp() if t[1] else 0.0))
        running = ZERO
        for _, _, t in txns:
            running += t.amount if t.direction == "in" else -t.amount
            t.running = running
        rows = [t for d, _, t in txns if not from_date or d >= from_date]
        return list(reversed(rows))[:limit]

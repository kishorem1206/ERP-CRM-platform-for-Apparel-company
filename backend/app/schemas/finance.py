"""Pydantic schemas for the Finance module."""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# ── Payment (customer receipt) ─────────────────────────────────────────────────

class PaymentAllocationCreate(BaseModel):
    """One line of a receipt: what it pays on a bill (an invoice) or on the
    customer's opening balance, and any settlement discount given on the bill."""
    kind: Literal["bill", "opening"] = "bill"
    invoice_id: UUID | None = None
    allocated_amount: Decimal = Field(ge=0, max_digits=15, decimal_places=2)
    discount_amount: Decimal = Field(Decimal("0"), ge=0, max_digits=15, decimal_places=2)

    @model_validator(mode="after")
    def _target(self):
        if self.kind == "bill" and self.invoice_id is None:
            raise ValueError("Choose the invoice this line pays")
        if self.kind == "opening" and (self.invoice_id is not None or self.discount_amount):
            raise ValueError("The opening balance line takes no invoice and no discount")
        if self.allocated_amount + self.discount_amount <= 0:
            raise ValueError("A line must pay or discount something")
        return self


class PaymentAllocationOut(BaseModel):
    id: UUID
    kind: str = "bill"
    invoice_id: UUID | None = None
    invoice_number: str | None = None
    allocated_amount: Decimal
    discount_amount: Decimal = Decimal("0")
    model_config = {"from_attributes": True}


class PaymentCreate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    customer_id: UUID
    payment_date: date
    amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    payment_mode: str = "neft"
    reference: str | None = Field(None, max_length=100)
    bank_account: str | None = Field(None, max_length=100)
    bank_account_id: UUID | None = None
    notes: str | None = Field(None, max_length=5000)
    allocations: list[PaymentAllocationCreate] = []

    @model_validator(mode="after")
    def _allocations_fit(self):
        ids = [a.invoice_id for a in self.allocations if a.kind == "bill"]
        if len(ids) != len(set(ids)):
            raise ValueError("An invoice can only appear once on a receipt")
        if sum(1 for a in self.allocations if a.kind == "opening") > 1:
            raise ValueError("The opening balance can only appear once on a receipt")
        applied = sum((a.allocated_amount for a in self.allocations), Decimal("0"))
        if applied > self.amount:
            raise ValueError(f"₹{applied:,.2f} is applied to invoices, more than the ₹{self.amount:,.2f} received")
        return self

    @field_validator("payment_mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        allowed = {"cash", "cheque", "neft", "rtgs", "upi", "other"}
        if v not in allowed:
            raise ValueError(f"payment_mode must be one of {allowed}")
        return v


class PaymentOut(BaseModel):
    id: UUID
    payment_number: str
    customer_id: UUID
    customer_name: str | None = None
    payment_date: date
    amount: Decimal
    payment_mode: str
    reference: str | None
    bank_account: str | None
    notes: str | None
    status: str
    allocations: list[PaymentAllocationOut] = []
    applied_amount: Decimal = Decimal("0")
    advance_amount: Decimal = Decimal("0")
    discount_amount: Decimal = Decimal("0")
    bank_account_id: UUID | None = None
    sales_order_id: UUID | None = None
    proforma_id: UUID | None = None
    model_config = {"from_attributes": True}


class OpenInvoiceOut(BaseModel):
    """An invoice with money still to come, as a receipt can settle it."""
    id: UUID
    invoice_number: str
    customer_id: UUID
    customer_name: str | None = None
    invoice_date: date
    due_date: date | None
    taxable_amount: Decimal = Decimal("0")
    cgst_amount: Decimal = Decimal("0")
    sgst_amount: Decimal = Decimal("0")
    igst_amount: Decimal = Decimal("0")
    total_amount: Decimal
    paid_amount: Decimal
    balance_amount: Decimal


# ── Vendor Payment ────────────────────────────────────────────────────────────

class VendorPaymentAllocationCreate(BaseModel):
    """One line of a vendor payment: what it pays on a GRN or on the vendor's
    opening balance, and any settlement discount taken on the GRN."""
    kind: Literal["bill", "opening"] = "bill"
    purchase_entry_id: UUID | None = None
    allocated_amount: Decimal = Field(ge=0, max_digits=15, decimal_places=2)
    discount_amount: Decimal = Field(Decimal("0"), ge=0, max_digits=15, decimal_places=2)

    @model_validator(mode="after")
    def _target(self):
        if self.kind == "bill" and self.purchase_entry_id is None:
            raise ValueError("Choose the GRN this line pays")
        if self.kind == "opening" and (self.purchase_entry_id is not None or self.discount_amount):
            raise ValueError("The opening balance line takes no GRN and no discount")
        if self.allocated_amount + self.discount_amount <= 0:
            raise ValueError("A line must pay or discount something")
        return self


class VendorPaymentAllocationOut(BaseModel):
    id: UUID
    kind: str = "bill"
    purchase_entry_id: UUID | None = None
    entry_number: str | None = None
    allocated_amount: Decimal
    discount_amount: Decimal = Decimal("0")
    model_config = {"from_attributes": True}


class VendorPaymentCreate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    vendor_id: UUID
    payment_date: date
    amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    payment_mode: str = "neft"
    reference: str | None = Field(None, max_length=100)
    bank_account: str | None = Field(None, max_length=100)
    bank_account_id: UUID | None = None
    notes: str | None = Field(None, max_length=5000)
    allocations: list[VendorPaymentAllocationCreate] = []

    @model_validator(mode="after")
    def _allocations_fit(self):
        ids = [a.purchase_entry_id for a in self.allocations if a.kind == "bill"]
        if len(ids) != len(set(ids)):
            raise ValueError("A GRN can only appear once on a payment")
        if sum(1 for a in self.allocations if a.kind == "opening") > 1:
            raise ValueError("The opening balance can only appear once on a payment")
        applied = sum((a.allocated_amount for a in self.allocations), Decimal("0"))
        if applied > self.amount:
            raise ValueError(f"₹{applied:,.2f} is applied to GRNs, more than the ₹{self.amount:,.2f} paid")
        return self

    @field_validator("payment_mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        allowed = {"cash", "cheque", "neft", "rtgs", "upi", "other"}
        if v not in allowed:
            raise ValueError(f"payment_mode must be one of {allowed}")
        return v


class VendorPaymentOut(BaseModel):
    id: UUID
    payment_number: str
    vendor_id: UUID
    vendor_name: str | None = None
    payment_date: date
    amount: Decimal
    payment_mode: str
    reference: str | None
    bank_account: str | None
    notes: str | None
    status: str
    allocations: list[VendorPaymentAllocationOut] = []
    applied_amount: Decimal = Decimal("0")
    advance_amount: Decimal = Decimal("0")
    discount_amount: Decimal = Decimal("0")
    bank_account_id: UUID | None = None
    model_config = {"from_attributes": True}


class OpenBillOut(BaseModel):
    """A GRN with money still owed to the vendor, as a payment can settle it."""
    id: UUID
    entry_number: str
    vendor_id: UUID
    vendor_name: str | None = None
    entry_date: date
    invoice_number: str | None = None
    invoice_date: date | None = None
    total_amount: Decimal
    paid_amount: Decimal
    balance_amount: Decimal


# ── Credit Note ───────────────────────────────────────────────────────────────

class CreditNoteCreate(BaseModel):
    """Money given back to a customer: against one invoice (it then owes that
    much less) or on account. GST is either IGST or equal CGST + SGST."""
    model_config = {"str_strip_whitespace": True}
    customer_id: UUID
    invoice_id: UUID | None = None
    credit_note_date: date
    reason: str | None = Field(None, max_length=500)
    taxable_amount: Decimal = Field(Decimal("0"), ge=0, max_digits=15, decimal_places=2)
    cgst_amount: Decimal = Field(Decimal("0"), ge=0, max_digits=15, decimal_places=2)
    sgst_amount: Decimal = Field(Decimal("0"), ge=0, max_digits=15, decimal_places=2)
    igst_amount: Decimal = Field(Decimal("0"), ge=0, max_digits=15, decimal_places=2)
    total_amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    notes: str | None = Field(None, max_length=5000)

    @model_validator(mode="after")
    def _adds_up(self):
        if self.igst_amount > 0 and (self.cgst_amount > 0 or self.sgst_amount > 0):
            raise ValueError("Use either IGST or CGST + SGST, not both")
        if self.cgst_amount != self.sgst_amount:
            raise ValueError("CGST and SGST must be equal")
        parts = self.taxable_amount + self.cgst_amount + self.sgst_amount + self.igst_amount
        if abs(parts - self.total_amount) > Decimal("0.01"):
            raise ValueError(f"The total ₹{self.total_amount:,.2f} isn't the taxable amount plus GST (₹{parts:,.2f})")
        return self


class CreditNoteOut(BaseModel):
    id: UUID
    credit_note_number: str
    customer_id: UUID
    customer_name: str | None = None
    invoice_id: UUID | None
    invoice_number: str | None = None
    credit_note_date: date
    reason: str | None
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    total_amount: Decimal
    status: str
    notes: str | None
    sales_return_id: UUID | None = None
    sales_return_number: str | None = None
    round_off: Decimal = Decimal("0")
    applied_amount: Decimal | None = None
    model_config = {"from_attributes": True}


# ── Debit Note ────────────────────────────────────────────────────────────────

class DebitNoteCreate(BaseModel):
    """Money a vendor owes back: against one GRN (it then owes that much
    less to the vendor) or on the vendor's account."""
    model_config = {"str_strip_whitespace": True}
    vendor_id: UUID
    purchase_entry_id: UUID | None = None
    debit_note_date: date
    reason: str | None = Field(None, max_length=500)
    total_amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    notes: str | None = Field(None, max_length=5000)


class DebitNoteOut(BaseModel):
    id: UUID
    debit_note_number: str
    vendor_id: UUID
    vendor_name: str | None = None
    purchase_entry_id: UUID | None
    entry_number: str | None = None
    debit_note_date: date
    reason: str | None
    total_amount: Decimal
    status: str
    notes: str | None
    model_config = {"from_attributes": True}


# ── Ledger ────────────────────────────────────────────────────────────────────

class LedgerEntry(BaseModel):
    entry_date: date
    doc_type: str
    doc_number: str
    description: str
    debit: Decimal
    credit: Decimal
    balance: Decimal


# ── GST Register ──────────────────────────────────────────────────────────────

class GSTOutputEntry(BaseModel):
    invoice_date: date
    invoice_number: str
    customer_name: str
    gstin: str | None
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    total_amount: Decimal


class GSTCreditNoteEntry(BaseModel):
    """A credit note's GST, which reduces output tax for its period."""
    credit_note_date: date
    credit_note_number: str
    customer_name: str
    gstin: str | None
    invoice_number: str | None = None
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    total_amount: Decimal


class GSTInputEntry(BaseModel):
    entry_date: date
    entry_number: str
    vendor_name: str
    gstin: str | None
    invoice_number: str | None
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    total_amount: Decimal


# ── Money page: Bill to Bill, Voucher, receivables, payables, cash & bank (102) ──

class BillRowOut(BaseModel):
    """One open line of a party's Bill to Bill / Voucher grid: the opening
    balance (kind 'opening') or a bill (an invoice, or a GRN)."""
    kind: Literal["bill", "opening"]
    id: UUID | None = None
    number: str
    bill_date: date | None = None
    due_date: date | None = None
    reference: str | None = None          # vendor bill no. on a GRN
    amount: Decimal                       # the bill's total, or the opening balance
    credited: Decimal = Decimal("0")      # credit notes / debit notes against it
    paid: Decimal = Decimal("0")          # received / paid on it so far
    balance: Decimal
    overdue_days: int = 0


class BillToBillOut(BaseModel):
    party_id: UUID
    party_name: str
    opening_balance: Decimal
    rows: list[BillRowOut]
    outstanding: Decimal
    advances: Decimal                     # money in (or out) not yet applied to a bill
    credits: Decimal                      # notes on account, not taken by a bill


class FifoPreviewIn(BaseModel):
    party_id: UUID
    amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    payment_date: date


class FifoLineOut(BaseModel):
    kind: Literal["bill", "opening"]
    id: UUID | None = None
    number: str
    balance: Decimal
    take: Decimal


class FifoPreviewOut(BaseModel):
    lines: list[FifoLineOut]
    applied: Decimal
    advance: Decimal


class AgeingRowOut(BaseModel):
    """A party's outstanding with its ageing (receivables or payables)."""
    party_id: UUID
    party_name: str
    opening: Decimal = Decimal("0")
    bills: int = 0
    not_due: Decimal = Decimal("0")
    d1_30: Decimal = Decimal("0")
    d31_60: Decimal = Decimal("0")
    d61_90: Decimal = Decimal("0")
    d90_plus: Decimal = Decimal("0")
    outstanding: Decimal = Decimal("0")
    advances: Decimal = Decimal("0")
    credits: Decimal = Decimal("0")
    net: Decimal = Decimal("0")
    due_today: Decimal = Decimal("0")


class AdvanceOut(BaseModel):
    """A receipt (or vendor payment) with money not yet applied to a bill."""
    id: UUID
    number: str
    party_id: UUID
    party_name: str | None = None
    payment_date: date
    amount: Decimal
    applied: Decimal
    unapplied: Decimal
    payment_mode: str
    reference: str | None = None
    order_number: str | None = None
    proforma_number: str | None = None


class ApplyLineIn(BaseModel):
    bill_id: UUID
    amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)


class ApplyAdvanceIn(BaseModel):
    lines: list[ApplyLineIn] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _once(self):
        ids = [x.bill_id for x in self.lines]
        if len(ids) != len(set(ids)):
            raise ValueError("A bill can only appear once")
        return self


class CashBankAccountOut(BaseModel):
    id: UUID | None = None                # None: receipts/payments with no account chosen
    name: str
    kind: str
    is_active: bool = True
    money_in: Decimal
    money_out: Decimal
    balance: Decimal
    count: int


class CashBankTxnOut(BaseModel):
    id: UUID
    direction: Literal["in", "out"]
    number: str
    txn_date: date
    party_name: str | None = None
    payment_mode: str
    reference: str | None = None
    amount: Decimal
    running: Decimal = Decimal("0")

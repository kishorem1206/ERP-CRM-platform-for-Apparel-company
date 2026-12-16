"""Pydantic schemas for the Finance module."""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator


# ── Payment (customer receipt) ─────────────────────────────────────────────────

class PaymentAllocationCreate(BaseModel):
    invoice_id: UUID
    allocated_amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)


class PaymentAllocationOut(BaseModel):
    id: UUID
    invoice_id: UUID
    invoice_number: str | None = None
    allocated_amount: Decimal
    model_config = {"from_attributes": True}


class PaymentCreate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    customer_id: UUID
    payment_date: date
    amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    payment_mode: str = "neft"
    reference: str | None = Field(None, max_length=100)
    bank_account: str | None = Field(None, max_length=100)
    notes: str | None = Field(None, max_length=5000)
    allocations: list[PaymentAllocationCreate] = []

    @model_validator(mode="after")
    def _allocations_fit(self):
        ids = [a.invoice_id for a in self.allocations]
        if len(ids) != len(set(ids)):
            raise ValueError("An invoice can only appear once on a receipt")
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
    purchase_entry_id: UUID
    allocated_amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)


class VendorPaymentAllocationOut(BaseModel):
    id: UUID
    purchase_entry_id: UUID
    entry_number: str | None = None
    allocated_amount: Decimal
    model_config = {"from_attributes": True}


class VendorPaymentCreate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    vendor_id: UUID
    payment_date: date
    amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    payment_mode: str = "neft"
    reference: str | None = Field(None, max_length=100)
    bank_account: str | None = Field(None, max_length=100)
    notes: str | None = Field(None, max_length=5000)
    allocations: list[VendorPaymentAllocationCreate] = []

    @model_validator(mode="after")
    def _allocations_fit(self):
        ids = [a.purchase_entry_id for a in self.allocations]
        if len(ids) != len(set(ids)):
            raise ValueError("A GRN can only appear once on a payment")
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

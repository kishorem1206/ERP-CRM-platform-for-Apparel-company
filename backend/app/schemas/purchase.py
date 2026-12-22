"""Pydantic schemas for the Purchase module."""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.company_details import (
    clean_email, clean_gstin, clean_ifsc, clean_pan, clean_phone, clean_pincode, pan_matches_gstin,
)


# ── Vendor ──────────────────────────────────────────────────────────────────

class VendorContactOut(BaseModel):
    id: UUID
    name: str
    phone: str | None
    email: str | None
    designation: str | None = None
    notes: str | None = None
    is_primary: bool

    model_config = {"from_attributes": True}


class VendorBankDetailOut(BaseModel):
    id: UUID
    bank_name: str | None
    account_number: str | None
    ifsc: str | None
    account_name: str | None
    branch: str | None = None
    notes: str | None = None
    is_primary: bool

    model_config = {"from_attributes": True}


class VendorOut(BaseModel):
    id: UUID
    code: str
    name: str
    gstin: str | None
    pan: str | None
    vendor_type: str
    payment_terms: int
    payable_opening_balance: Decimal = Decimal("0")
    is_active: bool
    supplies_product_types: list[str] | None = None
    address_line1: str | None = None
    address_line2: str | None = None
    city: str | None = None
    state: str | None = None
    pincode: str | None = None
    contacts: list[VendorContactOut] = []
    bank_details: list[VendorBankDetailOut] = []

    model_config = {"from_attributes": True}


class VendorContactCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=150)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return clean_phone(v)

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        return clean_email(v)

    designation: str | None = Field(default=None, max_length=100)
    notes: str | None = None
    is_primary: bool = False


class VendorBankDetailCreate(BaseModel):
    bank_name: str | None = Field(default=None, max_length=100)
    account_number: str | None = Field(default=None, max_length=30)
    ifsc: str | None = Field(default=None, max_length=11)

    @field_validator("ifsc")
    @classmethod
    def _ifsc(cls, v):
        return clean_ifsc(v)

    account_name: str | None = Field(default=None, max_length=100)
    branch: str | None = Field(default=None, max_length=100)
    notes: str | None = None
    is_primary: bool = False


class VendorTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class _VendorRules(BaseModel):
    """Vendor details are checked like company details: the vendor's GSTIN (its state)
    decides intra- or inter-state GST on its GRNs."""

    @field_validator("gstin", check_fields=False)
    @classmethod
    def _gstin(cls, v):
        return clean_gstin(v)

    @field_validator("pan", check_fields=False)
    @classmethod
    def _pan(cls, v):
        return clean_pan(v)

    @field_validator("pincode", check_fields=False)
    @classmethod
    def _pincode(cls, v):
        return clean_pincode(v)

    @model_validator(mode="after")
    def _pan_gstin(self):
        pan_matches_gstin(getattr(self, "gstin", None), getattr(self, "pan", None))
        return self


class VendorCreate(_VendorRules):
    code: str = Field(min_length=1, max_length=30)
    name: str | None = Field(None, max_length=300)   # blank -> the primary contact's name
    gstin: str | None = Field(None, max_length=20)
    pan: str | None = Field(None, max_length=20)
    vendor_type: str = Field("supplier", max_length=30)
    payment_terms: int = Field(30, ge=0, le=365)
    # What we owed the vendor before starting on this app (settled by Voucher).
    payable_opening_balance: Decimal = Field(Decimal("0"), ge=0, le=10_000_000_000, decimal_places=2)

    @field_validator("code")
    @classmethod
    def _code(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("Vendor code can't be blank")
        return v
    supplies_product_types: list[str] | None = None
    address_line1: str | None = Field(default=None, max_length=200)
    address_line2: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=10)
    contacts: list[VendorContactCreate] = []
    bank_details: list[VendorBankDetailCreate] = []


class VendorUpdate(_VendorRules):
    name: str | None = Field(None, max_length=300)
    gstin: str | None = Field(None, max_length=20)
    pan: str | None = Field(None, max_length=20)
    vendor_type: str | None = Field(None, max_length=30)
    payment_terms: int | None = Field(None, ge=0, le=365)
    payable_opening_balance: Decimal | None = Field(None, ge=0, le=10_000_000_000, decimal_places=2)
    is_active: bool | None = None
    supplies_product_types: list[str] | None = None
    address_line1: str | None = Field(default=None, max_length=200)
    address_line2: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=10)
    # When given, replace the vendor's contacts / bank accounts with these.
    contacts: list[VendorContactCreate] | None = None
    bank_details: list[VendorBankDetailCreate] | None = None


# ── Purchase Order ───────────────────────────────────────────────────────────

class POItemCreate(BaseModel):
    product_id: UUID
    variant_id: UUID | None = None
    unit_id: UUID
    ordered_qty: Decimal
    unit_price: Decimal
    discount_pct: Decimal = Decimal("0")
    gst_rate: Decimal = Decimal("0")
    tolerance_pct: Decimal | None = Field(default=None, ge=0, le=100)
    notes: str | None = None


class POItemOut(BaseModel):
    id: UUID
    product_id: UUID
    variant_id: UUID | None
    unit_id: UUID
    product_name: str | None = None
    product_code: str | None = None
    sku: str | None = None
    unit_name: str | None = None
    ordered_qty: Decimal
    received_qty: Decimal
    tolerance_pct: Decimal | None = None
    unit_price: Decimal
    discount_pct: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    gst_rate: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    total_amount: Decimal
    notes: str | None

    model_config = {"from_attributes": True}


class PurchaseOrderCreate(BaseModel):
    vendor_id: UUID
    warehouse_id: UUID | None = None
    order_date: date
    expected_date: date | None = None
    notes: str | None = None
    terms: str | None = None
    items: list[POItemCreate]
    intrastate: bool = True


class POItemEdit(POItemCreate):
    id: UUID | None = None   # an existing line of this PO; None = a new line


class PurchaseOrderEdit(BaseModel):
    """Full edit of a PO that nothing has been received against yet."""
    vendor_id: UUID
    warehouse_id: UUID | None = None
    order_date: date
    expected_date: date | None = None
    notes: str | None = None
    terms: str | None = None
    items: list[POItemEdit]
    intrastate: bool | None = None   # None = keep the PO's current tax split


class PurchaseOrderUpdate(BaseModel):
    warehouse_id: UUID | None = None
    expected_date: date | None = None
    notes: str | None = None
    terms: str | None = None


class PurchaseOrderOut(BaseModel):
    id: UUID
    po_number: str
    vendor_id: UUID
    vendor_name: str | None = None
    warehouse_id: UUID | None
    order_date: date
    expected_date: date | None
    status: str
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    total_amount: Decimal
    notes: str | None
    terms: str | None
    approved_by: UUID | None
    approved_at: datetime | None
    close_reason: str | None = None
    close_requested_by_name: str | None = None
    close_requested_at: datetime | None = None
    closed_by_name: str | None = None
    closed_at: datetime | None = None
    items: list[POItemOut] = []

    model_config = {"from_attributes": True}


class POCloseRequest(BaseModel):
    reason: str | None = None


# ── Purchase Entry (GRN) ─────────────────────────────────────────────────────

class GRNItemCreate(BaseModel):
    po_item_id: UUID | None = None
    product_id: UUID
    variant_id: UUID | None = None
    unit_id: UUID
    received_qty: Decimal
    accepted_qty: Decimal
    rejected_qty: Decimal = Decimal("0")
    unit_price: Decimal
    # GST % on this line, as on the vendor's bill. Left out: the PO line's rate, else none.
    gst_rate: Decimal | None = Field(None, ge=0, le=100, max_digits=5, decimal_places=2)
    additional_cost: Decimal = Decimal("0")   # freight / loading etc. for this line, into the batch cost (not GST)
    supplier_batch_no: str | None = None
    quality_status: str = "accepted"
    notes: str | None = None

    @field_validator("quality_status")
    @classmethod
    def validate_quality_status(cls, v: str) -> str:
        allowed = {"pending", "accepted", "rejected", "partial"}
        if v not in allowed:
            raise ValueError(f"quality_status must be one of {allowed}")
        return v

    @model_validator(mode="after")
    def _quantities_fit(self) -> "GRNItemCreate":
        # As the GRN form and a GRN edit already hold: nothing below zero, and
        # what's accepted plus rejected can't be more than what arrived
        # (audit D-342: accepted 9 of 5 received put 9 into stock).
        if self.received_qty < 0 or self.accepted_qty < 0 or self.rejected_qty < 0:
            raise ValueError("Quantities can't be negative")
        if self.accepted_qty + self.rejected_qty > self.received_qty:
            raise ValueError(
                f"Accepted {self.accepted_qty.normalize():f} + rejected {self.rejected_qty.normalize():f} "
                f"is more than the {self.received_qty.normalize():f} received")
        return self


class GRNItemOut(BaseModel):
    id: UUID
    po_item_id: UUID | None
    product_id: UUID
    variant_id: UUID | None
    product_name: str | None = None
    product_code: str | None = None
    sku: str | None = None
    unit_id: UUID
    received_qty: Decimal
    accepted_qty: Decimal
    rejected_qty: Decimal
    unit_price: Decimal
    total_amount: Decimal          # taxable value of the line
    gst_rate: Decimal = Decimal("0")
    additional_cost: Decimal = Decimal("0")
    supplier_batch_no: str | None = None
    lot_id: UUID | None = None
    quality_status: str
    notes: str | None
    inv_transaction_id: UUID | None
    excess_qty: Decimal | None = None

    model_config = {"from_attributes": True}


class PurchaseEntryCreate(BaseModel):
    purchase_order_id: UUID | None = None
    vendor_id: UUID
    warehouse_id: UUID
    entry_date: date
    invoice_number: str | None = None
    invoice_date: date | None = None
    notes: str | None = None
    items: list[GRNItemCreate]


class GRNItemUpdate(BaseModel):
    id: UUID
    received_qty: Decimal
    rejected_qty: Decimal = Decimal("0")
    unit_price: Decimal
    additional_cost: Decimal | None = None
    gst_rate: Decimal | None = Field(None, ge=0, le=100, max_digits=5, decimal_places=2)   # left out: unchanged


class PurchaseEntryUpdate(BaseModel):
    """Admin correction of a saved GRN: header details and, per existing
    line, what arrived, what was rejected and the rate."""
    entry_date: date | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    notes: str | None = None
    items: list[GRNItemUpdate] = []


class PurchaseEntryOut(BaseModel):
    id: UUID
    entry_number: str
    purchase_order_id: UUID | None
    vendor_id: UUID
    vendor_name: str | None = None
    warehouse_id: UUID
    entry_date: date
    invoice_number: str | None
    invoice_date: date | None
    status: str
    taxable_amount: Decimal
    cgst_amount: Decimal = Decimal("0")
    sgst_amount: Decimal = Decimal("0")
    igst_amount: Decimal = Decimal("0")
    intrastate: bool = True
    total_amount: Decimal
    paid_amount: Decimal = Decimal("0")
    balance_amount: Decimal = Decimal("0")
    payment_status: str = "unpaid"
    notes: str | None
    items: list[GRNItemOut] = []

    model_config = {"from_attributes": True}

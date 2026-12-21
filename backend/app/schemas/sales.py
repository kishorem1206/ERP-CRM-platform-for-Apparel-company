"""Pydantic schemas for the Sales module."""
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.company_details import clean_email, clean_pan, clean_phone, clean_pincode, pan_matches_gstin


# ── Nature of Business ────────────────────────────────────────────────────────

class NatureOfBusinessOut(BaseModel):
    id: UUID
    name: str
    is_active: bool
    sort_order: int
    model_config = {"from_attributes": True}


# ── Customer ─────────────────────────────────────────────────────────────────

class CustomerAddressOut(BaseModel):
    id: UUID
    address_type: str
    line1: str | None
    line2: str | None
    city: str | None
    state: str | None
    state_code: int | None
    pincode: str | None
    country: str
    is_default: bool
    model_config = {"from_attributes": True}


class CustomerContactOut(BaseModel):
    id: UUID
    name: str
    designation: str | None
    phone: str | None
    email: str | None
    is_primary: bool
    model_config = {"from_attributes": True}


class CustomerDetailOut(BaseModel):
    id: UUID
    label: str | None
    value: str | None
    sort_order: int
    model_config = {"from_attributes": True}


class CustomerOut(BaseModel):
    id: UUID
    code: str
    legal_name: str
    trade_name: str | None
    print_name: str | None
    internal_id: str | None
    location: str | None
    gstin: str | None
    pan: str | None
    customer_type: str
    mobile: str | None
    whatsapp_no: str | None
    landline_no: str | None
    email: str | None
    contact_person_name: str | None
    nature_of_business_id: UUID | None
    contact_type: str | None
    credit_limit: Decimal
    credit_days: int
    payable_opening_balance: Decimal
    receivable_opening_balance: Decimal
    discount_percent: Decimal
    tds_percent: Decimal
    enable_tcs: bool
    due_days: int
    accounts_manager_id: UUID | None
    agent_id: UUID | None
    agent_commission_percent: Decimal
    customer_rating: int
    other_details: str | None
    remarks: str | None
    customer_portal_enabled: bool
    is_active: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None
    addresses: list[CustomerAddressOut] = []
    contacts: list[CustomerContactOut] = []
    details: list[CustomerDetailOut] = []
    model_config = {"from_attributes": True}


class CustomerListOut(BaseModel):
    id: UUID
    code: str
    legal_name: str
    trade_name: str | None
    mobile: str | None
    email: str | None
    gstin: str | None
    customer_type: str
    is_active: bool
    credit_days: int | None = None
    model_config = {"from_attributes": True}


class CustomerAddressCreate(BaseModel):
    address_type: str = Field("billing", max_length=20)
    line1: str | None = Field(None, max_length=300)
    line2: str | None = Field(None, max_length=300)
    city: str | None = Field(None, max_length=100)
    state: str | None = Field(None, max_length=100)
    state_code: int | None = Field(None, ge=1, le=99)
    pincode: str | None = Field(None, max_length=10)
    country: str = Field("India", max_length=50)
    is_default: bool = False

    @field_validator("pincode")
    @classmethod
    def _pincode(cls, v):
        return clean_pincode(v)


class CustomerContactCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    designation: str | None = Field(None, max_length=100)
    phone: str | None = Field(None, max_length=20)
    email: str | None = Field(None, max_length=200)
    is_primary: bool = False

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return clean_phone(v)

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        return clean_email(v)


class CustomerDetailCreate(BaseModel):
    label: str | None = Field(None, max_length=200)
    value: str | None = Field(None, max_length=2000)
    sort_order: int = Field(0, ge=0, le=10000)


_PCT = dict(ge=0, le=100)
_MONEY = dict(ge=0, le=10_000_000_000)
_DAYS = dict(ge=0, le=365)


class _CustomerRules(BaseModel):
    """Customer details are checked like vendors' and company details (D-313): formats, ranges,
    a real customer type, and address state codes that agree with the GSTIN."""

    @field_validator("pan", check_fields=False)
    @classmethod
    def _pan(cls, v):
        return clean_pan(v)

    @field_validator("mobile", "whatsapp_no", "landline_no", check_fields=False)
    @classmethod
    def _phones(cls, v):
        return clean_phone(v)

    @field_validator("email", check_fields=False)
    @classmethod
    def _email(cls, v):
        return clean_email(v)

    @field_validator("customer_type", check_fields=False)
    @classmethod
    def _type(cls, v):
        if v is not None and v not in {"domestic", "export", "sez"}:
            raise ValueError("customer_type must be domestic, export, or sez")
        return v

    @model_validator(mode="after")
    def _consistent(self):
        gstin = getattr(self, "gstin", None)
        pan_matches_gstin(gstin, getattr(self, "pan", None))
        for a in getattr(self, "addresses", None) or []:
            if gstin and a.state_code is not None and a.state_code != int(gstin[:2]):
                raise ValueError(f"Address state code {a.state_code} doesn't match the GSTIN (it starts with {gstin[:2]})")
        return self


_GSTIN_RE = re.compile(
    r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$"
)

def _validate_gstin(v: str | None) -> str | None:
    if v and not _GSTIN_RE.match(v.upper()):
        raise ValueError("Invalid GSTIN format")
    return v.upper() if v else v


class CustomerCreate(_CustomerRules):
    model_config = {"str_strip_whitespace": True}
    code: str = Field(min_length=1, max_length=30)
    legal_name: str = Field(min_length=1, max_length=300)
    trade_name: str | None = Field(None, max_length=300)
    print_name: str | None = Field(None, max_length=300)
    internal_id: str | None = Field(None, max_length=50)
    location: str | None = Field(None, max_length=200)
    gstin: str | None = Field(None, max_length=20)
    pan: str | None = Field(None, max_length=20)
    customer_type: str = "domestic"
    mobile: str | None = Field(None, max_length=20)
    whatsapp_no: str | None = Field(None, max_length=20)
    landline_no: str | None = Field(None, max_length=30)
    email: str | None = Field(None, max_length=200)
    contact_person_name: str | None = Field(None, max_length=200)
    nature_of_business_id: UUID | None = None
    contact_type: str | None = Field(None, max_length=50)
    credit_limit: Decimal = Field(Decimal("0"), **_MONEY)
    credit_days: int = Field(30, **_DAYS)
    payable_opening_balance: Decimal = Field(Decimal("0"), **_MONEY)
    receivable_opening_balance: Decimal = Field(Decimal("0"), **_MONEY)
    discount_percent: Decimal = Field(Decimal("0"), **_PCT)
    tds_percent: Decimal = Field(Decimal("0"), **_PCT)
    enable_tcs: bool = False
    due_days: int = Field(0, **_DAYS)
    price_list_id: UUID | None = None
    sales_person_id: UUID | None = None
    accounts_manager_id: UUID | None = None
    agent_id: UUID | None = None
    agent_commission_percent: Decimal = Field(Decimal("0"), **_PCT)
    customer_rating: int = Field(0, ge=0, le=5)
    other_details: str | None = None
    remarks: str | None = None
    customer_portal_enabled: bool = False
    addresses: list[CustomerAddressCreate] = []
    contacts: list[CustomerContactCreate] = []
    details: list[CustomerDetailCreate] = []

    @field_validator("gstin")
    @classmethod
    def validate_gstin(cls, v: str | None) -> str | None:
        return _validate_gstin(v)


class CustomerUpdate(_CustomerRules):
    model_config = {"str_strip_whitespace": True}
    legal_name: str | None = Field(None, min_length=1, max_length=300)
    trade_name: str | None = Field(None, max_length=300)
    print_name: str | None = Field(None, max_length=300)
    internal_id: str | None = Field(None, max_length=50)
    location: str | None = Field(None, max_length=200)
    gstin: str | None = Field(None, max_length=20)
    pan: str | None = Field(None, max_length=20)
    customer_type: str | None = None
    mobile: str | None = Field(None, max_length=20)
    whatsapp_no: str | None = Field(None, max_length=20)
    landline_no: str | None = Field(None, max_length=30)
    email: str | None = Field(None, max_length=200)
    contact_person_name: str | None = Field(None, max_length=200)
    nature_of_business_id: UUID | None = None
    contact_type: str | None = Field(None, max_length=50)
    credit_limit: Decimal | None = Field(None, **_MONEY)
    credit_days: int | None = Field(None, **_DAYS)
    payable_opening_balance: Decimal | None = Field(None, **_MONEY)
    receivable_opening_balance: Decimal | None = Field(None, **_MONEY)
    discount_percent: Decimal | None = Field(None, **_PCT)
    tds_percent: Decimal | None = Field(None, **_PCT)
    enable_tcs: bool | None = None
    due_days: int | None = Field(None, **_DAYS)
    price_list_id: UUID | None = None
    sales_person_id: UUID | None = None
    accounts_manager_id: UUID | None = None
    agent_id: UUID | None = None
    agent_commission_percent: Decimal | None = Field(None, **_PCT)
    customer_rating: int | None = Field(None, ge=0, le=5)
    other_details: str | None = None
    remarks: str | None = None
    customer_portal_enabled: bool | None = None
    is_active: bool | None = None
    addresses: list[CustomerAddressCreate] | None = None
    contacts: list[CustomerContactCreate] | None = None
    details: list[CustomerDetailCreate] | None = None

    @field_validator("gstin")
    @classmethod
    def validate_gstin(cls, v: str | None) -> str | None:
        return _validate_gstin(v)


# ── Quotation ─────────────────────────────────────────────────────────────────

class QuotationItemCreate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    product_id: UUID
    variant_id: UUID | None = None
    description: str | None = Field(None, max_length=500)
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=4)
    unit_id: UUID
    unit_price: Decimal = Field(ge=0, max_digits=15, decimal_places=2)
    discount_pct: Decimal = Field(Decimal("0"), ge=0, le=100)
    gst_rate: Decimal = Field(Decimal("0"), ge=0, le=100)
    hsn_code: str | None = Field(None, max_length=8)
    sort_order: int = 0


class QuotationItemOut(BaseModel):
    id: UUID
    product_id: UUID
    variant_id: UUID | None
    product_name: str | None = None
    product_code: str | None = None
    sku: str | None = None
    description: str | None
    quantity: Decimal
    unit_id: UUID
    unit_price: Decimal
    discount_pct: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    gst_rate: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    total_amount: Decimal
    hsn_code: str | None
    sort_order: int
    model_config = {"from_attributes": True}


class QuotationCreate(BaseModel):
    customer_id: UUID
    quotation_date: date
    valid_until: date | None = None
    notes: str | None = Field(None, max_length=5000)
    terms: str | None = Field(None, max_length=5000)
    intrastate: bool = True
    items: list[QuotationItemCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def _valid_after_date(self):
        if self.valid_until and self.valid_until < self.quotation_date:
            raise ValueError("Valid until can't be before the quotation date")
        return self


class QuotationUpdate(BaseModel):
    valid_until: date | None = None
    notes: str | None = Field(None, max_length=5000)
    terms: str | None = Field(None, max_length=5000)


class QuotationConvert(BaseModel):
    model_config = {"str_strip_whitespace": True}
    order_date: date
    customer_po_number: str | None = Field(None, max_length=100)
    expected_delivery: date | None = None
    # Left out, the order keeps the quotation's tax type (IGST → interstate).
    intrastate: bool | None = None

    @model_validator(mode="after")
    def _delivery_after_order(self):
        if self.expected_delivery and self.expected_delivery < self.order_date:
            raise ValueError("Expected delivery can't be before the order date")
        return self


class QuotationOut(BaseModel):
    id: UUID
    quotation_number: str
    customer_id: UUID
    customer_name: str | None = None
    quotation_date: date
    valid_until: date | None
    status: str
    subtotal: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    total_amount: Decimal
    notes: str | None
    terms: str | None
    approved_by: UUID | None
    approved_at: datetime | None
    converted_order_id: UUID | None
    items: list[QuotationItemOut] = []
    model_config = {"from_attributes": True}


# ── Sales Order ───────────────────────────────────────────────────────────────

class SOItemCreate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    product_id: UUID
    variant_id: UUID | None = None
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=4)
    unit_id: UUID
    unit_price: Decimal = Field(ge=0, max_digits=15, decimal_places=2)
    discount_pct: Decimal = Field(Decimal("0"), ge=0, le=100)
    gst_rate: Decimal = Field(Decimal("0"), ge=0, le=100)
    hsn_code: str | None = Field(None, max_length=8)
    # Left out, pieces per box come from the product's style and boxes are
    # quantity ÷ pieces per box.
    pieces_per_box: int | None = Field(None, ge=1, le=100000)
    boxes: Decimal | None = Field(None, ge=0, max_digits=15, decimal_places=2)
    # A complement (free) item: no price, discount or tax, but it is packed
    # and leaves stock like any other line.
    is_free: bool = False

    @model_validator(mode="after")
    def _free_has_no_price(self):
        if self.is_free and (self.unit_price or self.discount_pct):
            raise ValueError("A free (complement) item can't have a rate or discount")
        return self


class OrderChargeIn(BaseModel):
    """An order form's other entry: a named % or fixed discount or charge on
    the paid lines, or a coupon code (whose own rules set the amount)."""
    model_config = {"str_strip_whitespace": True}
    name: str | None = Field(None, max_length=100)
    kind: Literal["discount", "charge"] = "discount"
    pct: Decimal | None = Field(None, gt=0, le=100, max_digits=5, decimal_places=2)
    amount: Decimal | None = Field(None, gt=0, max_digits=15, decimal_places=2)
    coupon_code: str | None = Field(None, max_length=50)

    @model_validator(mode="after")
    def _one_basis(self):
        if self.coupon_code:
            if self.kind != "discount":
                raise ValueError("A coupon can only be a discount")
            if self.pct is not None or self.amount is not None:
                raise ValueError("A coupon sets its own amount; leave % and amount empty")
            return self
        if not self.name:
            raise ValueError("Give the entry a name")
        if (self.pct is None) == (self.amount is None):
            raise ValueError(f"Give {self.name} either a % or an amount")
        return self


class OrderTotalsIn(BaseModel):
    """The order form's lines and other entries, for its totals (nothing is saved)."""
    items: list[SOItemCreate] = Field(min_length=1, max_length=2000)
    charges: list[OrderChargeIn] = Field(default_factory=list, max_length=20)
    intrastate: bool = True


class OrderTotalsLine(BaseModel):
    order_discount_amount: Decimal
    taxable_amount: Decimal
    tax_amount: Decimal
    total_amount: Decimal


class OrderTotalsOut(BaseModel):
    lines: list[OrderTotalsLine]
    charges: list[Decimal]
    charge_names: list[str]
    subtotal: Decimal
    discount_amount: Decimal
    charges_amount: Decimal
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    round_off: Decimal
    total_amount: Decimal
    # Only for users with inventory.value: cost per line and the margin
    # (see services/order_costing.py).
    costs: dict | None = None


class OrderChargeOut(BaseModel):
    id: UUID
    seq: int
    name: str
    kind: str
    pct: Decimal | None
    amount: Decimal | None
    applied_amount: Decimal
    coupon_id: UUID | None = None
    model_config = {"from_attributes": True}


class SOItemOut(BaseModel):
    id: UUID
    product_id: UUID
    variant_id: UUID | None
    product_name: str | None = None
    product_code: str | None = None
    sku: str | None = None
    quantity: Decimal
    delivered_qty: Decimal
    unit_id: UUID
    unit_price: Decimal
    discount_pct: Decimal
    discount_amount: Decimal | None = None
    taxable_amount: Decimal
    gst_rate: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    total_amount: Decimal
    hsn_code: str | None
    is_free: bool = False
    pieces_per_box: int | None = None
    boxes: Decimal | None = None
    line_no: int | None = None
    order_discount_amount: Decimal | None = None
    model_config = {"from_attributes": True}


class _OrderFormFields(BaseModel):
    """Order Booking Form header fields, shared by create and edit."""
    ship_to_address_id: UUID | None = None
    agent_id: UUID | None = None
    agent_commission_pct: Decimal | None = Field(None, ge=0, le=100)
    transport_name: str | None = Field(None, max_length=150)
    destination: str | None = Field(None, max_length=150)


class SalesOrderCreate(_OrderFormFields):
    model_config = {"str_strip_whitespace": True}
    customer_id: UUID
    quotation_id: UUID | None = None
    order_date: date
    expected_delivery: date | None = None
    notes: str | None = Field(None, max_length=5000)
    # Left out, it is worked out from the company's and the ship-to (else
    # billing) address's states.
    intrastate: bool | None = None
    customer_po_number: str | None = Field(None, max_length=100)
    customer_po_quantity: Decimal | None = Field(None, gt=0)
    po_tolerance_pct: Decimal = Field(Decimal("5"), ge=0, le=100)
    # Left out, the customer's price list.
    price_list_id: UUID | None = None
    items: list[SOItemCreate] = Field(min_length=1, max_length=2000)
    # Other entries: order-level discounts and charges, spread over the paid
    # lines before tax.
    charges: list[OrderChargeIn] = Field(default_factory=list, max_length=20)
    # An advance received with the order: saved as a receipt linked to it.
    received_amount: Decimal | None = Field(None, gt=0, max_digits=15, decimal_places=2)
    receipt_mode: Literal["cash", "cheque", "neft", "rtgs", "upi", "other"] = "cash"
    receipt_reference: str | None = Field(None, max_length=100)

    @model_validator(mode="after")
    def _delivery_after_order(self):
        if self.expected_delivery and self.expected_delivery < self.order_date:
            raise ValueError("Due date can't be before the create date")
        codes = [c.coupon_code.upper() for c in self.charges if c.coupon_code]
        if len(codes) != len(set(codes)):
            raise ValueError("A coupon can only be used once on an order form")
        return self


class OrderFormCreate(SalesOrderCreate):
    """A new order form (POST /sales/orders): the buyer's PO number is its
    number, so it is required. Orders made from a quotation take it when
    given."""
    customer_po_number: str = Field(min_length=1, max_length=100)


class SalesOrderUpdate(_OrderFormFields):
    model_config = {"str_strip_whitespace": True}
    expected_delivery: date | None = None
    notes: str | None = Field(None, max_length=5000)
    customer_po_number: str | None = Field(None, min_length=1, max_length=100)


class OrderCloseIn(BaseModel):
    model_config = {"str_strip_whitespace": True}
    reason: str | None = Field(None, max_length=500)


class OpenOrderForPacking(BaseModel):
    id: UUID
    order_number: str
    customer_po_number: str | None
    order_date: date
    expected_delivery: date | None
    status: str
    qty_ordered: Decimal
    qty_left: Decimal
    boxes_left: Decimal
    transport_name: str | None
    destination: str | None


class OrderFormAddress(BaseModel):
    id: UUID
    address_type: str
    text: str
    state: str | None = None
    state_code: int | None = None
    is_default: bool = False


class OrderFormPerson(BaseModel):
    id: UUID
    name: str


class OrderFormContextOut(BaseModel):
    """What the order form fills in for a customer."""
    company_state_code: int | None = None
    price_list_id: UUID | None = None
    price_list_name: str | None = None
    agent_id: UUID | None = None
    agent_commission_pct: Decimal | None = None
    addresses: list[OrderFormAddress] = []
    ship_to_address_id: UUID | None = None
    intrastate: bool = True
    transport_name: str | None = None
    destination: str | None = None
    unpaid_balance: Decimal = Decimal("0")
    agents: list[OrderFormPerson] = []


class SalesOrderOut(BaseModel):
    id: UUID
    order_number: str
    customer_id: UUID
    customer_name: str | None = None
    quotation_id: UUID | None
    order_date: date
    expected_delivery: date | None
    status: str
    subtotal: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    total_amount: Decimal
    notes: str | None
    customer_po_number: str | None = None
    customer_po_quantity: Decimal | None = None
    po_tolerance_pct: Decimal | None = None
    ship_to_address_id: UUID | None = None
    ship_to: str | None = None
    agent_id: UUID | None = None
    agent_name: str | None = None
    agent_commission_pct: Decimal | None = None
    transport_name: str | None = None
    destination: str | None = None
    price_list_id: UUID | None = None
    price_list_name: str | None = None
    intrastate: bool = True
    round_off: Decimal = Decimal("0")
    received_amount: Decimal = Decimal("0")
    total_qty: Decimal = Decimal("0")
    total_boxes: Decimal = Decimal("0")
    invoiced_amount: Decimal | None = None
    closed_short_at: datetime | None = None
    close_reason: str | None = None
    items: list[SOItemOut] = []
    charges: list[OrderChargeOut] = []
    model_config = {"from_attributes": True}


# ── Delivery ──────────────────────────────────────────────────────────────────

class DeliveryItemCreate(BaseModel):
    so_item_id: UUID
    product_id: UUID
    variant_id: UUID | None = None
    lot_id: UUID | None = None
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=4)
    # The order line's unit is used; kept for older clients.
    unit_id: UUID | None = None
    # Left out, the order line's price is used.
    unit_price: Decimal | None = Field(None, ge=0, max_digits=15, decimal_places=2)
    returnable: bool = True
    weight_kg: Decimal | None = Field(None, ge=0, max_digits=10, decimal_places=3)


class DeliveryItemOut(BaseModel):
    id: UUID
    so_item_id: UUID
    product_id: UUID
    product_name: str | None = None
    product_code: str | None = None
    variant_id: UUID | None
    sku: str | None = None
    size_name: str | None = None
    colour_name: str | None = None
    lot_id: UUID | None = None
    lot_number: str | None = None
    quantity: Decimal
    unit_id: UUID
    unit_price: Decimal
    total_amount: Decimal
    inv_transaction_id: UUID | None
    returnable: bool
    weight_kg: Decimal | None
    returned_qty: Decimal = Decimal("0")
    model_config = {"from_attributes": True}


class DeliveryCreate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    sales_order_id: UUID
    warehouse_id: UUID
    delivery_date: date
    purpose: str = "sale"
    transporter: str | None = Field(None, max_length=200)
    lr_number: str | None = Field(None, max_length=100)
    vehicle_number: str | None = Field(None, max_length=30)
    notes: str | None = Field(None, max_length=5000)
    carton_count: int | None = Field(None, ge=0, le=1_000_000)
    package_count: int | None = Field(None, ge=0, le=1_000_000)
    packing_marks: str | None = Field(None, max_length=2000)
    gross_weight: Decimal | None = Field(None, ge=0, max_digits=10, decimal_places=3)
    net_weight: Decimal | None = Field(None, ge=0, max_digits=10, decimal_places=3)
    destination: str | None = Field(None, max_length=150)
    # "Mark the order form completed": whatever this packing list leaves
    # unpacked is closed and won't be sent.
    close_order: bool = False
    close_reason: str | None = Field(None, max_length=500)
    items: list[DeliveryItemCreate] = Field(min_length=1)

    @field_validator("purpose")
    @classmethod
    def _valid_purpose(cls, v: str) -> str:
        allowed = {"sale", "sample", "job_work_return", "branch_transfer", "other"}
        if v not in allowed:
            raise ValueError(f"purpose must be one of {sorted(allowed)}")
        return v


class DeliveryOut(BaseModel):
    id: UUID
    delivery_number: str
    sales_order_id: UUID
    sales_order_number: str | None = None
    customer_id: UUID
    customer_name: str | None = None
    warehouse_id: UUID
    delivery_date: date
    status: str
    purpose: str
    transporter: str | None
    lr_number: str | None
    vehicle_number: str | None
    destination: str | None = None
    sales_order_po: str | None = None
    # Detail only: the live invoice that bills these goods (this packing
    # list's own, or one for the whole order).
    invoice_id: UUID | None = None
    invoice_number: str | None = None
    notes: str | None
    dispatched_at: datetime | None
    carton_count: int | None = None
    package_count: int | None = None
    packing_marks: str | None = None
    gross_weight: Decimal | None = None
    net_weight: Decimal | None = None
    items: list[DeliveryItemOut] = []
    returns: list["SalesReturnOut"] = []
    model_config = {"from_attributes": True}


# ── Sales Returns ─────────────────────────────────────────────────────────────

class SalesReturnItemCreate(BaseModel):
    """For a challan line, product, variant (SKU) and unit come from the
    challan line; the ones sent must match it."""
    delivery_item_id: UUID | None = None
    product_id: UUID | None = None
    variant_id: UUID | None = None
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=4)
    unit_id: UUID | None = None
    disposition: str
    # Only needed when this line has no delivery_item_id to infer a
    # warehouse from (a return not tied to a specific DC line).
    warehouse_id: UUID | None = None
    notes: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def _product_without_challan(self):
        if not self.delivery_item_id and not (self.product_id and self.unit_id):
            raise ValueError("A line not taken from a challan needs its product and unit")
        return self

    @field_validator("disposition")
    @classmethod
    def _valid_disposition(cls, v: str) -> str:
        allowed = {"usable_stock", "resale_stock", "scrap", "wastage"}
        if v not in allowed:
            raise ValueError(f"disposition must be one of {sorted(allowed)}")
        return v


class SalesReturnItemOut(BaseModel):
    id: UUID
    delivery_item_id: UUID | None
    product_id: UUID
    product_name: str | None = None
    product_code: str | None = None
    sku: str | None = None
    variant_id: UUID | None
    quantity: Decimal
    unit_id: UUID
    disposition: str
    unit_cost: Decimal | None
    total_cost: Decimal | None
    inv_transaction_id: UUID | None
    notes: str | None
    model_config = {"from_attributes": True}


class SalesReturnCreate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    delivery_id: UUID | None = None
    # Taken from the challan when there is one; must match it when sent.
    customer_id: UUID | None = None
    return_date: date
    reason: str | None = Field(None, max_length=500)
    notes: str | None = Field(None, max_length=5000)
    items: list[SalesReturnItemCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def _customer_known(self):
        if not self.delivery_id and not self.customer_id:
            raise ValueError("Choose the customer (or the delivery challan) this return is from")
        return self


class SalesReturnOut(BaseModel):
    id: UUID
    return_number: str
    delivery_id: UUID | None
    delivery_number: str | None = None
    customer_id: UUID
    customer_name: str | None = None
    return_date: date
    reason: str | None
    status: str
    notes: str | None
    items: list[SalesReturnItemOut] = []
    model_config = {"from_attributes": True}


DeliveryOut.model_rebuild()


# ── Invoice ───────────────────────────────────────────────────────────────────

class InvoiceCreate(BaseModel):
    """Bill one delivery challan, or a whole sales order. The customer (and,
    for a challan, the order) come from the document billed; when sent they
    must match it."""
    model_config = {"str_strip_whitespace": True}
    sales_order_id: UUID | None = None
    delivery_id: UUID | None = None
    customer_id: UUID | None = None
    invoice_date: date
    due_date: date | None = None
    notes: str | None = Field(None, max_length=5000)

    @model_validator(mode="after")
    def _billable_and_dated(self):
        if not self.delivery_id and not self.sales_order_id:
            raise ValueError("Choose the delivery challan (or the whole sales order) this invoice bills")
        if self.due_date and self.due_date < self.invoice_date:
            raise ValueError("Due date can't be before the invoice date")
        return self


class InvoiceOut(BaseModel):
    id: UUID
    invoice_number: str
    customer_id: UUID
    customer_name: str | None = None
    sales_order_id: UUID | None
    sales_order_number: str | None = None
    delivery_id: UUID | None
    delivery_number: str | None = None
    invoice_date: date
    due_date: date | None
    status: str
    subtotal: Decimal
    discount_amount: Decimal = Decimal("0")
    taxable_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    round_off: Decimal = Decimal("0")
    total_amount: Decimal
    paid_amount: Decimal
    balance_amount: Decimal
    credited_amount: Decimal = Decimal("0")  # credit notes against it (detail only)
    notes: str | None
    model_config = {"from_attributes": True}


# ── Price Lists (Phase 7) ────────────────────────────────────────────────────

def _dates_in_order(valid_from: date | None, valid_to: date | None) -> None:
    if valid_from and valid_to and valid_to < valid_from:
        raise ValueError("Valid to can't be before valid from")


PriceListKind = Literal["wholesale", "retail"]


class PriceListCreate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    name: str = Field(min_length=1, max_length=200)
    kind: PriceListKind = "wholesale"
    is_default: bool = False
    valid_from: date | None = None
    valid_to: date | None = None

    @model_validator(mode="after")
    def _check_dates(self):
        _dates_in_order(self.valid_from, self.valid_to)
        return self


class PriceListUpdate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    name: str | None = Field(None, min_length=1, max_length=200)
    kind: PriceListKind | None = None
    is_default: bool | None = None
    valid_from: date | None = None
    valid_to: date | None = None

    @model_validator(mode="after")
    def _check_dates(self):
        _dates_in_order(self.valid_from, self.valid_to)
        return self


class PriceListOut(BaseModel):
    id: UUID
    name: str
    kind: str = "wholesale"
    is_default: bool
    valid_from: date | None
    valid_to: date | None
    item_count: int = 0
    model_config = {"from_attributes": True}


class PriceListItemCreate(BaseModel):
    product_id: UUID
    variant_id: UUID | None = None
    customer_id: UUID | None = None
    min_quantity: Decimal = Field(Decimal("0"), ge=0)
    max_quantity: Decimal | None = Field(None, ge=0)
    unit_price: Decimal = Field(gt=0)
    discount_pct: Decimal = Field(Decimal("0"), ge=0, le=100)
    valid_from: date | None = None
    valid_to: date | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.max_quantity is not None and self.max_quantity < self.min_quantity:
            raise ValueError("Max qty can't be less than min qty")
        _dates_in_order(self.valid_from, self.valid_to)
        return self


class PriceListItemUpdate(BaseModel):
    product_id: UUID | None = None
    variant_id: UUID | None = None
    customer_id: UUID | None = None
    min_quantity: Decimal | None = Field(None, ge=0)
    max_quantity: Decimal | None = Field(None, ge=0)
    unit_price: Decimal | None = Field(None, gt=0)
    discount_pct: Decimal | None = Field(None, ge=0, le=100)
    valid_from: date | None = None
    valid_to: date | None = None


class PriceListItemOut(BaseModel):
    id: UUID
    price_list_id: UUID
    product_id: UUID
    product_name: str | None = None
    variant_id: UUID | None
    variant_sku: str | None = None
    customer_id: UUID | None
    customer_name: str | None = None
    min_quantity: Decimal
    max_quantity: Decimal | None
    unit_price: Decimal
    discount_pct: Decimal
    valid_from: date | None
    valid_to: date | None
    model_config = {"from_attributes": True}


class PriceResolveOut(BaseModel):
    unit_price: Decimal
    discount_pct: Decimal
    discount_amount: Decimal
    taxable_amount: Decimal
    source: str


class StockCheckOut(BaseModel):
    ordered_quantity: Decimal
    available_stock: Decimal
    committed_quantity: Decimal
    remaining_quantity: Decimal
    can_fulfill: bool


class PriceHistoryOut(BaseModel):
    id: UUID
    product_id: UUID
    variant_id: UUID | None
    product_name: str | None = None
    product_code: str | None = None
    sku: str | None = None
    old_price: Decimal | None
    new_price: Decimal
    changed_by_name: str | None = None
    changed_at: datetime
    model_config = {"from_attributes": True}


# ── Order form SKU picker ────────────────────────────────────────────────────

class SkuPickerQuery(BaseModel):
    model_config = {"str_strip_whitespace": True}
    search: str | None = Field(None, max_length=100)
    brand_id: UUID | None = None
    category_id: UUID | None = None
    sub_category_id: UUID | None = None
    colour_ids: list[UUID] = Field(default_factory=list, max_length=200)
    size_ids: list[UUID] = Field(default_factory=list, max_length=200)
    customer_id: UUID | None = None
    price_list_id: UUID | None = None
    on_date: date | None = None


class SkuPickerRow(BaseModel):
    product_id: UUID
    variant_id: UUID | None
    product_name: str
    product_code: str | None
    sku: str | None
    colour_id: UUID | None
    colour_name: str | None
    size_id: UUID | None
    size_name: str | None
    unit_id: UUID | None
    hsn_code: str | None
    gst_rate: Decimal | None
    pieces_per_box: int | None
    rate: Decimal
    rate_source: str
    stock: Decimal
    committed: Decimal
    free: Decimal


class SkuPickerFacet(BaseModel):
    id: UUID
    name: str


class SkuPickerFacets(BaseModel):
    brands: list[SkuPickerFacet] = []
    categories: list[SkuPickerFacet] = []
    sub_categories: list[SkuPickerFacet] = []
    colours: list[SkuPickerFacet] = []
    sizes: list[SkuPickerFacet] = []


class SkuPickerOut(BaseModel):
    rows: list[SkuPickerRow]
    total: int
    truncated: bool
    facets: SkuPickerFacets


class SkuRateLine(BaseModel):
    product_id: UUID
    variant_id: UUID | None = None
    quantity: Decimal = Field(gt=0, max_digits=15, decimal_places=4)


class SkuRatesQuery(BaseModel):
    customer_id: UUID | None = None
    price_list_id: UUID | None = None
    on_date: date | None = None
    lines: list[SkuRateLine] = Field(min_length=1, max_length=2000)

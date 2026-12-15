from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class ReceiveParams(BaseModel):
    company_id: UUID
    product_id: UUID
    variant_id: UUID | None = None
    warehouse_id: UUID
    lot_id: UUID | None = None
    quantity: Decimal
    unit_id: UUID
    unit_cost: Decimal
    material_type: str = "finished_good"
    transaction_date: date
    reference_type: str | None = None
    reference_id: UUID | None = None
    notes: str | None = None


class IssueParams(BaseModel):
    company_id: UUID
    product_id: UUID
    variant_id: UUID | None = None
    warehouse_id: UUID
    lot_id: UUID | None = None
    quantity: Decimal
    unit_id: UUID
    unit_cost: Decimal
    material_type: str = "finished_good"
    transaction_date: date
    reference_type: str | None = None
    reference_id: UUID | None = None
    notes: str | None = None


class TransferParams(BaseModel):
    company_id: UUID
    product_id: UUID
    variant_id: UUID | None = None
    from_warehouse_id: UUID
    to_warehouse_id: UUID
    quantity: Decimal
    unit_id: UUID
    unit_cost: Decimal
    material_type: str = "finished_good"
    transaction_date: date
    notes: str | None = None


class AdjustParams(BaseModel):
    company_id: UUID
    product_id: UUID
    variant_id: UUID | None = None
    warehouse_id: UUID
    adjustment_type: Literal["add", "reduce", "replace"]
    quantity: Decimal
    unit_id: UUID
    unit_cost: Decimal
    material_type: str = "finished_good"
    transaction_date: date
    reason: str


# ── API-level request schemas ──────────────────────────────────────────────────

# Manual stock movements. Quantities are always positive (the movement type
# says which way stock goes); material_type is taken from the product, so
# any value sent is ignored.

class StockInRequest(BaseModel):
    product_id: UUID
    variant_id: UUID | None = None
    warehouse_id: UUID
    quantity: Decimal = Field(gt=0)
    unit_id: UUID
    unit_cost: Decimal = Field(default=Decimal("0"), ge=0)
    material_type: str | None = None
    transaction_date: date
    notes: str | None = None


class StockOutRequest(BaseModel):
    product_id: UUID
    variant_id: UUID | None = None
    warehouse_id: UUID
    quantity: Decimal = Field(gt=0)
    unit_id: UUID
    unit_cost: Decimal = Field(default=Decimal("0"), ge=0)
    material_type: str | None = None
    transaction_date: date
    notes: str | None = None


class TransferRequest(BaseModel):
    product_id: UUID
    variant_id: UUID | None = None
    from_warehouse_id: UUID
    to_warehouse_id: UUID
    quantity: Decimal = Field(gt=0)
    unit_id: UUID
    unit_cost: Decimal = Field(default=Decimal("0"), ge=0)   # not used: stock moves at its batch cost
    material_type: str | None = None
    transaction_date: date
    notes: str | None = None


class AdjustRequest(BaseModel):
    product_id: UUID
    variant_id: UUID | None = None
    warehouse_id: UUID
    adjustment_type: Literal["add", "reduce", "replace"]
    quantity: Decimal = Field(ge=0)   # amount to add / reduce, or the counted balance for replace
    unit_id: UUID
    unit_cost: Decimal = Field(default=Decimal("0"), ge=0)
    material_type: str | None = None
    transaction_date: date
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def _positive_add_reduce(self) -> "AdjustRequest":
        if self.adjustment_type in ("add", "reduce") and self.quantity <= 0:
            raise ValueError("Quantity to add or reduce must be more than 0")
        return self


# ── Response schemas ───────────────────────────────────────────────────────────

class TransactionOut(BaseModel):
    id: UUID
    transaction_type: str
    reference_type: str | None
    reference_id: UUID | None = None
    reference_number: str | None = None   # e.g. GRN00001, the document it came from
    reference_link: str | None = None     # app page of that document
    product_id: UUID
    product_name: str | None = None
    product_code: str | None = None
    sku: str | None = None
    variant_id: UUID | None
    warehouse_id: UUID
    warehouse_name: str | None = None
    quantity: Decimal
    unit_name: str | None = None
    unit_cost: Decimal | None = None
    total_cost: Decimal | None = None
    direction: int
    transaction_date: date
    notes: str | None
    previous_balance: Decimal | None = None
    new_balance: Decimal | None = None
    adjustment_type: str | None = None
    transfer_group_id: UUID | None = None
    material_type: str
    created_by_name: str | None = None
    corrected_date: date | None = None
    model_config = {"from_attributes": True}


class TransactionDateCorrect(BaseModel):
    corrected_date: date


class StockBalanceRow(BaseModel):
    product_id: str
    product_name: str
    product_code: str | None = None
    product_type: str
    category_id: str | None = None
    category_name: str | None = None
    variant_id: str | None = None
    sku: str | None = None
    warehouse_id: str
    warehouse_name: str
    unit_symbol: str
    balance: Decimal
    stock_value: Decimal | None = None

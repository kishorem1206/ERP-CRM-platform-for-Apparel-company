from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.schemas.company_details import CompanyDetails


class UserOut(BaseModel):
    id: UUID
    email: str
    full_name: str | None
    phone: str | None
    is_active: bool
    is_owner: bool
    last_login_at: datetime | None
    roles: list[str] = []
    role_ids: list[UUID] = []
    must_change_password: bool = False
    totp_enabled: bool = False
    locked: bool = False

    model_config = {"from_attributes": True}


_PHONE = r"^\+?[\d\s-]{7,20}$"


class UserCreate(BaseModel):
    """A new user. The password is a temporary one: they must change it at first sign-in."""
    model_config = {"str_strip_whitespace": True}
    email: EmailStr
    full_name: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, pattern=_PHONE)
    password: str = Field(min_length=8, max_length=256)
    role_ids: list[UUID] = []

    @field_validator("full_name", "phone", mode="before")
    @classmethod
    def _blank(cls, v):
        return v.strip() or None if isinstance(v, str) else v


class UserUpdate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    full_name: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, pattern=_PHONE)
    is_active: bool | None = None

    @field_validator("full_name", "phone", mode="before")
    @classmethod
    def _blank(cls, v):
        return v.strip() or None if isinstance(v, str) else v


class AssignRoleBody(BaseModel):
    role_ids: list[UUID]


class PermissionOut(BaseModel):
    id: UUID
    code: str
    description: str | None

    model_config = {"from_attributes": True}


class RoleOut(BaseModel):
    id: UUID
    name: str
    description: str | None
    is_system: bool
    permission_count: int = 0

    model_config = {"from_attributes": True}


class RoleCreate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(None, max_length=500)


class RoleUpdate(BaseModel):
    model_config = {"str_strip_whitespace": True}
    name: str | None = Field(None, min_length=1, max_length=100)
    description: str | None = Field(None, max_length=500)


class SetPermissionsBody(BaseModel):
    permission_ids: list[UUID]


class CompanyUpdate(CompanyDetails):
    """The company's own settings: the same detail rules as the platform's company form, a
    state code that agrees with the GSTIN, and operational defaults within sensible limits."""
    state_code: int | None = Field(default=None, ge=1, le=99)
    fabric_variance_pct: float | None = Field(default=None, ge=0, le=20)
    negative_stock_allowed: bool | None = None   # kept for old clients; not shown, not used
    bill_alert_days: int | None = Field(default=None, ge=1, le=365)
    invoice_terms: str | None = Field(default=None, max_length=2000)

    @field_validator("invoice_terms")
    @classmethod
    def _terms(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None

    @model_validator(mode="after")
    def _state_code_matches_gstin(self):
        if self.gstin and self.state_code is not None and int(self.gstin[:2]) != self.state_code:
            raise ValueError(f"State code {self.state_code} doesn't match the GSTIN (it starts with {self.gstin[:2]})")
        return self


class CompanyOut(BaseModel):
    id: UUID
    name: str
    gstin: str | None
    pan: str | None
    address: str | None
    city: str | None
    state: str | None
    state_code: int | None
    pincode: str | None
    phone: str | None
    email: str | None
    website: str | None
    currency: str
    fabric_variance_pct: float | None
    negative_stock_allowed: bool
    bill_alert_days: int
    invoice_terms: str | None = None

    model_config = {"from_attributes": True}


_IFSC = r"^[A-Z]{4}0[A-Z0-9]{6}$"


class BankAccountIn(BaseModel):
    """A bank account needs its bank, account no. and IFSC; a cash account
    has none of them and is never printed on an invoice."""
    model_config = {"str_strip_whitespace": True}
    name: str = Field(min_length=1, max_length=100)
    kind: str = "bank"
    bank_name: str | None = Field(None, max_length=150)
    branch: str | None = Field(None, max_length=150)
    account_number: str | None = Field(None, max_length=34)
    ifsc: str | None = Field(None, max_length=11)
    account_holder: str | None = Field(None, max_length=200)
    is_default: bool = False
    show_on_invoice: bool = True
    is_active: bool = True

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in ("bank", "cash"):
            raise ValueError("Type must be bank or cash")
        return v

    @field_validator("bank_name", "branch", "account_number", "ifsc", "account_holder")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return v or None

    @model_validator(mode="after")
    def _check(self):
        import re
        if self.kind == "cash":
            if any((self.bank_name, self.branch, self.account_number, self.ifsc)):
                raise ValueError("A cash account has no bank, branch, account no. or IFSC")
            self.is_default = False
            self.show_on_invoice = False
            return self
        if not self.bank_name:
            raise ValueError("Enter the bank's name")
        if not self.account_number or not re.fullmatch(r"\d{6,18}", self.account_number):
            raise ValueError("The account no. must be 6 to 18 digits")
        self.ifsc = (self.ifsc or "").upper() or None
        if not self.ifsc or not re.fullmatch(_IFSC, self.ifsc):
            raise ValueError("The IFSC must be 11 characters: 4 letters, a 0, then 6 letters or digits (e.g. IOBA0001330)")
        if self.is_default and not self.is_active:
            raise ValueError("An inactive account can't be the default")
        return self


class BankAccountOut(BaseModel):
    id: UUID
    name: str
    kind: str
    bank_name: str | None
    branch: str | None
    account_number: str | None
    ifsc: str | None
    account_holder: str | None
    is_default: bool
    show_on_invoice: bool
    is_active: bool
    model_config = {"from_attributes": True}

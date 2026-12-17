"""Company details as entered by the Platform Owner (new / edit company) or a Company Admin
(Company Settings): lengths that fit the columns, and real GSTIN / PAN / pincode / phone /
email / website formats. The GSTIN decides the state code, and so intra- or inter-state GST."""
import re

from pydantic import BaseModel, Field, field_validator, model_validator

GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_PAN = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class CompanyDetails(BaseModel):
    """Company details, checked before they reach the database: lengths that fit
    the columns, and real GSTIN / PAN / pincode / phone / email / website formats
    (the GSTIN decides the state code, and so intra- or inter-state GST)."""
    name: str | None = Field(None, max_length=200)
    gstin: str | None = Field(None, max_length=15)
    pan: str | None = Field(None, max_length=10)
    address: str | None = Field(None, max_length=500)
    city: str | None = Field(None, max_length=100)
    state: str | None = Field(None, max_length=100)
    pincode: str | None = Field(None, max_length=10)
    phone: str | None = Field(None, max_length=20)
    email: str | None = Field(None, max_length=200)
    website: str | None = Field(None, max_length=200)

    @field_validator("*", mode="before")
    @classmethod
    def _trim(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("gstin", "pan", mode="before")
    @classmethod
    def _upper(cls, v):
        return v.strip().upper() if isinstance(v, str) else v

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v):
        if v and not GSTIN_RE.match(v):
            raise ValueError("GSTIN should be 15 characters like 33ABCDE1234F1Z5")
        return v or None

    @field_validator("pan")
    @classmethod
    def _pan(cls, v):
        if v and not _PAN.match(v):
            raise ValueError("PAN should be 10 characters like ABCDE1234F")
        return v or None

    @field_validator("pincode")
    @classmethod
    def _pincode(cls, v):
        if v and not re.fullmatch(r"\d{6}", v):
            raise ValueError("Pincode should be 6 digits")
        return v or None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        if v and not re.fullmatch(r"\+?[\d\s-]{7,20}", v):
            raise ValueError("Phone should be digits (spaces, + and - allowed), 7 to 20 characters")
        return v or None

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        if v and not _EMAIL.match(v):
            raise ValueError("Company email should be an email address")
        return v or None

    @field_validator("website")
    @classmethod
    def _website(cls, v):
        if v and not re.match(r"^https?://[^\s/$.?#].[^\s]*$", v, re.I):
            raise ValueError("Website should start with http:// or https://")
        return v or None

    @model_validator(mode="after")
    def _pan_in_gstin(self):
        if self.gstin and self.pan and self.gstin[2:12] != self.pan:
            raise ValueError(f"PAN {self.pan} doesn't match the GSTIN (its PAN part is {self.gstin[2:12]})")
        return self


# ── The same checks, one field at a time (vendors, customers) ────────────────

def clean_gstin(v):
    v = (v or "").strip().upper() if isinstance(v, str) or v is None else v
    if v and not GSTIN_RE.match(v):
        raise ValueError("GSTIN should be 15 characters like 33ABCDE1234F1Z5")
    return v or None


def clean_pan(v):
    v = (v or "").strip().upper() if isinstance(v, str) or v is None else v
    if v and not _PAN.match(v):
        raise ValueError("PAN should be 10 characters like ABCDE1234F")
    return v or None


def clean_pincode(v):
    v = (v or "").strip() if isinstance(v, str) or v is None else v
    if v and not re.fullmatch(r"\d{6}", v):
        raise ValueError("Pincode should be 6 digits")
    return v or None


def clean_phone(v):
    v = (v or "").strip() if isinstance(v, str) or v is None else v
    if v and not re.fullmatch(r"\+?[\d\s-]{7,20}", v):
        raise ValueError("Phone should be digits (spaces, + and - allowed), 7 to 20 characters")
    return v or None


def clean_email(v):
    v = (v or "").strip() if isinstance(v, str) or v is None else v
    if v and not _EMAIL.match(v):
        raise ValueError("Email should be an email address")
    return v or None


def clean_ifsc(v):
    v = (v or "").strip().upper() if isinstance(v, str) or v is None else v
    if v and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", v):
        raise ValueError("IFSC should be 11 characters like SBIN0001234")
    return v or None


def pan_matches_gstin(gstin, pan):
    if gstin and pan and gstin[2:12] != pan:
        raise ValueError(f"PAN {pan} doesn't match the GSTIN (its PAN part is {gstin[2:12]})")

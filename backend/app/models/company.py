import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, DateTime, Numeric, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # 'active' or 'suspended'; a suspended company's users cannot sign in or
    # use an existing session.
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active")
    suspended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_by_platform_admin_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))
    gstin: Mapped[Optional[str]] = mapped_column(String(15))
    pan: Mapped[Optional[str]] = mapped_column(String(10))
    address: Mapped[Optional[str]] = mapped_column(Text)
    city: Mapped[Optional[str]] = mapped_column(String(100))
    state: Mapped[Optional[str]] = mapped_column(String(100))
    state_code: Mapped[Optional[int]] = mapped_column(SmallInteger)
    pincode: Mapped[Optional[str]] = mapped_column(String(10))
    phone: Mapped[Optional[str]] = mapped_column(String(20))
    email: Mapped[Optional[str]] = mapped_column(String(200))
    website: Mapped[Optional[str]] = mapped_column(String(200))
    logo_url: Mapped[Optional[str]] = mapped_column(Text)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    default_hsn: Mapped[Optional[str]] = mapped_column(String(8))
    fabric_variance_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("3.00"))
    cost_of_capital_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2))
    negative_stock_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    bill_alert_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=7)
    lead_score_high_threshold: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=80)
    lead_score_medium_threshold: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=50)
    response_target_high_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=30)
    response_target_medium_hours: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=24)
    response_target_low_hours: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=72)
    escalation_employee_hours: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)
    escalation_manager_hours: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=4)
    predictive_scoring_min_leads: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=200)
    predictive_scoring_min_outcomes_per_class: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=30)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

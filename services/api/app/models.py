"""SQLAlchemy ORM models for CR-EWIS v2.0 (Neon PG + SQLite compatible)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.api.app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Tenant(Base):
    __tablename__ = "crewis_tenants"

    org_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    org_name: Mapped[str] = mapped_column(String(160), nullable=False)
    desk_title: Mapped[str] = mapped_column(String(200), nullable=False)
    admin_name: Mapped[str] = mapped_column(String(120), nullable=False)
    admin_email: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    admin_phone: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="PENDING_PAYMENT_VERIFICATION")
    plan_code: Mapped[str] = mapped_column(String(20), nullable=False, default="LITE")
    plan_name: Mapped[str] = mapped_column(String(80), nullable=False, default="Lite Plan")
    plan_expires_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    purchased_seats: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    additional_seats: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_billed_inr: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    base_amount_inr: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    gst_amount_inr: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    payment_ref: Mapped[str] = mapped_column(String(120), nullable=False, default="PENDING_RAZORPAY")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    users: Mapped[list["TenantUser"]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan", lazy="selectin"
    )


class TenantUser(Base):
    __tablename__ = "crewis_users"

    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    org_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("crewis_tenants.org_id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, default="", index=True)
    telegram_chat_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(40), nullable=False, default="Analyst")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="Active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    tenant: Mapped["Tenant"] = relationship(back_populates="users")


class PaymentRequest(Base):
    __tablename__ = "crewis_payment_requests"

    request_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    org_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("crewis_tenants.org_id", ondelete="CASCADE"), nullable=False, index=True
    )
    org_name: Mapped[str] = mapped_column(String(160), nullable=False)
    admin_email: Mapped[str] = mapped_column(String(160), nullable=False)
    request_type: Mapped[str] = mapped_column(String(40), nullable=False)
    plan_code: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    gateway: Mapped[str] = mapped_column(String(32), nullable=False, default="MANUAL")
    payment_link_id: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    seats_added: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    base_inr: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    gst_inr: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    amount_inr: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    payment_ref: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AlertDisposition(Base):
    __tablename__ = "crewis_alert_dispositions"
    __table_args__ = (UniqueConstraint("org_id", "alert_id", name="uq_crewis_org_alert"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    org_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    alert_id: Mapped[str] = mapped_column(String(80), nullable=False)
    old_status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewer: Mapped[str] = mapped_column(String(160), nullable=False)
    notes: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class LoginRateLimit(Base):
    __tablename__ = "crewis_login_rate_limits"

    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    locked_until: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class UsedChallenge(Base):
    __tablename__ = "crewis_used_challenges"

    nonce_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[float] = mapped_column(Float, nullable=False)


class ErasureRequest(Base):
    __tablename__ = "crewis_erasure_requests"

    ticket_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    subject_token: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="LOGGED")
    requested_by: Mapped[str] = mapped_column(String(160), nullable=False, default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

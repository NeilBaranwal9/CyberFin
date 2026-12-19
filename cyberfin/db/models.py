"""SQLAlchemy 2.0 ORM models defining CyberFin V2's 9 normalized relational tables."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Shared declarative base for CyberFin ORM models."""


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE', 'UNDER_REVIEW', 'FROZEN')", name="ck_accounts_status"),
        CheckConstraint("declared_monthly_income >= 0", name="ck_accounts_income_nonneg"),
    )

    account_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    holder_name: Mapped[str] = mapped_column(String(128), nullable=False)
    kyc_tier: Mapped[str] = mapped_column(String(32), nullable=False, default="FULL_KYC")
    onboarding_channel: Mapped[str] = mapped_column(String(32), nullable=False, default="MOBILE_APP")
    home_city: Mapped[str] = mapped_column(String(64), nullable=False, default="Mumbai")
    home_pin_code: Mapped[str] = mapped_column(String(12), nullable=False, default="400001", index=True)
    account_age_days: Mapped[int] = mapped_column(Integer, nullable=False, default=180)
    declared_monthly_income: Mapped[float] = mapped_column(Float, nullable=False, default=50000.0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE", index=True)
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    persona: Mapped[str] = mapped_column(String(48), nullable=False, default="SALARIED")
    is_ground_truth_mule: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    ground_truth_typology: Mapped[str] = mapped_column(String(64), nullable=False, default="BENIGN", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class Device(Base):
    __tablename__ = "devices"

    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    os: Mapped[str] = mapped_column(String(48), nullable=False)
    is_emulator: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_rooted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_rat_overlay: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class CyberEvent(Base):
    __tablename__ = "cyber_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('LOGIN_SUCCESS', 'LOGIN_FAILED', 'PASSWORD_RESET', "
            "'NEW_BENEFICIARY', 'SIM_SWAP', 'RAT_SESSION_ACTIVE', 'VPN_TOR_LOGIN')",
            name="ck_cyber_event_type",
        ),
        Index("ix_cyber_account_ts", "account_id", "timestamp"),
        Index("ix_cyber_ip_ts", "ip_address", "timestamp"),
    )

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("accounts.account_id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("devices.device_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    geo_lat: Mapped[float] = mapped_column(Float, nullable=False)
    geo_lon: Mapped[float] = mapped_column(Float, nullable=False)
    geo_city: Mapped[str] = mapped_column(String(64), nullable=False)
    geo_country: Mapped[str] = mapped_column(String(64), nullable=False, default="India")
    is_vpn_or_tor: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    behavioral_anomaly_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_tx_amount_positive"),
        CheckConstraint("channel IN ('UPI', 'IMPS', 'NEFT', 'RTGS', 'WIRE')", name="ck_tx_channel"),
        CheckConstraint("decision IN ('ALLOW', 'CHALLENGE', 'HOLD', 'BLOCK')", name="ck_tx_decision"),
        Index("ix_tx_sender_ts", "sender_id", "timestamp"),
        Index("ix_tx_receiver_ts", "receiver_id", "timestamp"),
    )

    tx_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    sender_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("accounts.account_id", ondelete="CASCADE"), nullable=False, index=True
    )
    receiver_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("accounts.account_id", ondelete="CASCADE"), nullable=False, index=True
    )
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    channel: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    device_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("devices.device_id", ondelete="SET NULL"), nullable=True, index=True
    )
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    decision: Mapped[str] = mapped_column(String(16), nullable=False, default="ALLOW", index=True)


class SuspectRegistry(Base):
    __tablename__ = "suspect_registry"
    __table_args__ = (
        CheckConstraint(
            "entity_type IN ('ACCOUNT', 'DEVICE', 'IP', 'BENEFICIARY')",
            name="ck_registry_entity_type",
        ),
        CheckConstraint(
            "source IN ('I4C_REGISTRY', 'INTERNAL_FRAUD', 'BANK_CONSORTIUM')",
            name="ck_registry_source",
        ),
        CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="ck_registry_severity",
        ),
        UniqueConstraint("entity_type", "entity_value", "source", name="uq_registry_entity_source"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    entity_value: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="HIGH")
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class RiskAssessment(Base):
    __tablename__ = "risk_assessments"
    __table_args__ = (
        Index("ix_ra_entity", "entity_type", "entity_id"),
    )

    assessment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    final_risk_score: Mapped[float] = mapped_column(Float, nullable=False)
    rule_score: Mapped[float] = mapped_column(Float, nullable=False)
    graph_score: Mapped[float] = mapped_column(Float, nullable=False)
    ml_probability: Mapped[float] = mapped_column(Float, nullable=False)
    triggered_rules_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    shap_contributions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    model_version: Mapped[str] = mapped_column(String(48), nullable=False, default="v2.0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)


class MuleRing(Base):
    __tablename__ = "mule_rings"

    ring_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    detection_method: Mapped[str] = mapped_column(String(48), nullable=False)
    member_account_ids_json: Mapped[str] = mapped_column(Text, nullable=False)
    shared_devices_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    shared_ips_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    total_volume: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    ring_risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)


class Case(Base):
    __tablename__ = "cases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'IN_REVIEW', 'ESCALATED', 'CONFIRMED_MULE', 'FALSE_POSITIVE', 'CLOSED')",
            name="ck_cases_status",
        ),
    )

    case_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("accounts.account_id", ondelete="CASCADE"), nullable=False, index=True
    )
    ring_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("mule_rings.ring_id", ondelete="SET NULL"), nullable=True, index=True
    )
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="HIGH", index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN", index=True)
    assigned_analyst: Mapped[str | None] = mapped_column(String(64), nullable=True)
    analyst_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ai_brief_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    log_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)

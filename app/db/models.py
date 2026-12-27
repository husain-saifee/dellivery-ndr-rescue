from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    func,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, validates


def utcnow() -> datetime:
    """Always return timezone-aware UTC timestamp for DB storage."""
    return datetime.now(timezone.utc)


def hash_api_key(api_key: str | None) -> str:
    """Deterministic tenant isolation hash for TMS API keys."""
    clean = (api_key or "").strip()
    if not clean:
        return "default"
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()


DEFAULT_ALLOWED_ACTIONS: list[str] = ["reattempt", "address_update", "prepaid", "rto"]
DEFAULT_LANGUAGES: list[str] = ["en", "hi", "hinglish", "ta"]

SEED_BRAND_SPECS: list[dict[str, Any]] = [
    {"name": "Bewakoof", "tone": "friendly"},
    {"name": "Bombay Shaving Co", "tone": "concise"},
    {"name": "Lenskart Lite", "tone": "formal"},
    {"name": "Mamaearth", "tone": "friendly"},
    {"name": "Plum", "tone": "friendly"},
    {"name": "Snitch", "tone": "concise"},
    {"name": "Sugar Cosmetics", "tone": "friendly"},
    {"name": "The Souled Store", "tone": "friendly"},
    {"name": "Wakefit", "tone": "formal"},
    {"name": "boAt", "tone": "concise"},
]


def slugify_brand(name: str | None) -> str:
    if not name:
        return "default"
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "default"


class Base(DeclarativeBase):
    pass


class BrandConfig(Base):
    __tablename__ = "brand_configs"
    __table_args__ = (
        CheckConstraint(
            "max_reschedule_days >= 1 AND max_reschedule_days <= 3",
            name="ck_brand_max_reschedule_days",
        ),
    )

    brand_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    tone: Mapped[str] = mapped_column(String(32), default="friendly", nullable=False)
    allowed_actions: Mapped[list[str]] = mapped_column(
        JSON, default=lambda: list(DEFAULT_ALLOWED_ACTIONS), nullable=False
    )
    languages: Mapped[list[str]] = mapped_column(
        JSON, default=lambda: list(DEFAULT_LANGUAGES), nullable=False
    )
    max_reschedule_days: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    allow_prepaid_switch: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    voice_fallback_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    @validates("max_reschedule_days")
    def _validate_max_reschedule_days(self, _key: str, value: int) -> int:
        if not (1 <= int(value) <= 3):
            raise ValueError("max_reschedule_days must be between 1 and 3")
        return int(value)


class PincodeCache(Base):
    """Permanent DB-backed cache for GET /v1/pincodes/{pincode}."""

    __tablename__ = "pincode_cache"

    pincode: Mapped[str] = mapped_column(String(16), primary_key=True)
    valid: Mapped[bool] = mapped_column(Boolean, nullable=False)
    serviceable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Shipment(Base):
    """Multi-tenant shipment keyed strictly by (tms_api_key_hash, awb)."""

    __tablename__ = "shipments"
    __table_args__ = (
        PrimaryKeyConstraint("tms_api_key_hash", "awb", name="pk_shipments_tenant_awb"),
        Index("ix_shipments_awb", "awb"),
    )

    tms_api_key_hash: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    awb: Mapped[str] = mapped_column(String(64), nullable=False)
    ndr_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    brand_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    brand_name: Mapped[str] = mapped_column(String(128), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    courier_remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    cod_amount: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    payment_mode: Mapped[str] = mapped_column(String(32), default="COD", nullable=False)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    original_pincode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    preferred_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    pii_vault: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    tms_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="NDR", index=True, nullable=False)
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    conversations: Mapped[list[Conversation]] = relationship(
        back_populates="shipment",
        order_by="Conversation.created_at",
    )


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tms_api_key_hash", "awb"],
            ["shipments.tms_api_key_hash", "shipments.awb"],
            name="fk_conversations_shipment",
        ),
        Index("ix_conversations_tenant_awb", "tms_api_key_hash", "awb"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    tms_api_key_hash: Mapped[str] = mapped_column(String(64), default="default", index=True, nullable=False)
    awb: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    tms_api_key: Mapped[str | None] = mapped_column(String(256), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="live", index=True, nullable=False)
    state: Mapped[str] = mapped_column(String(32), default="INIT", index=True, nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    script: Mapped[str] = mapped_column(String(16), default="latin", nullable=False)
    slot_state: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    pending_action: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(64), nullable=True)
    human_takeover: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    needs_human: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)
    off_topic_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reminder_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    voice_fallback_status: Mapped[str] = mapped_column(
        String(32), default="NONE", nullable=False
    )
    token_cost_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    last_message_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    shipment: Mapped[Shipment] = relationship(back_populates="conversations")
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation", order_by="Message.id"
    )
    tms_actions: Mapped[list[TMSAction]] = relationship(
        back_populates="conversation", order_by="TMSAction.id"
    )
    voice_calls: Mapped[list[VoiceCall]] = relationship(
        back_populates="conversation", order_by="VoiceCall.id"
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id"), index=True, nullable=False
    )
    sender: Mapped[str] = mapped_column(String(16), nullable=False)
    text_masked: Mapped[str] = mapped_column(Text, nullable=False)
    text_display: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str | None] = mapped_column(String(32), nullable=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    script: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class TMSAction(Base):
    __tablename__ = "tms_actions"
    __table_args__ = (
        Index("ix_tms_actions_tenant_awb", "tms_api_key_hash", "awb"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("conversations.id"), index=True, nullable=True
    )
    tms_api_key_hash: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    awb: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    baseline_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reconciled_from_get: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    conversation: Mapped[Conversation | None] = relationship(back_populates="tms_actions")


class TimelineEvent(Base):
    __tablename__ = "timeline_events"
    __table_args__ = (
        Index("ix_timeline_tenant_awb", "tms_api_key_hash", "awb"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tms_api_key_hash: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    awb: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    conversation_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(32), nullable=False)
    metadata_masked: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class VoiceCall(Base):
    __tablename__ = "voice_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id"), index=True, nullable=False
    )
    tms_api_key_hash: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    awb: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False)
    script_text_masked: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="QUEUED", nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="simulator", nullable=False)
    dtmf_digit: Mapped[str | None] = mapped_column(String(4), nullable=True)
    dtmf_outcome: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    conversation: Mapped[Conversation] = relationship(back_populates="voice_calls")


def seed_brands(session: Session) -> list[BrandConfig]:
    """Idempotently seed all 10 pilot brands."""
    existing_ids = set(session.scalars(select(BrandConfig.brand_id)).all())
    added = False
    for spec in SEED_BRAND_SPECS:
        brand_id = slugify_brand(spec["name"])
        if brand_id not in existing_ids:
            session.add(
                BrandConfig(
                    brand_id=brand_id,
                    name=spec["name"],
                    tone=spec["tone"],
                    allowed_actions=list(DEFAULT_ALLOWED_ACTIONS),
                    languages=list(DEFAULT_LANGUAGES),
                    max_reschedule_days=3,
                    allow_prepaid_switch=True,
                    voice_fallback_enabled=True,
                )
            )
            existing_ids.add(brand_id)
            added = True
    if added:
        session.commit()
    return list(session.scalars(select(BrandConfig).order_by(BrandConfig.name)).all())


def resolve_brand_config(session: Session, brand_name: str | None) -> BrandConfig:
    """Case-insensitive brand config lookup with non-persisted default fallback."""
    if brand_name and brand_name.strip():
        clean_name = brand_name.strip()
        slug = slugify_brand(clean_name)
        brand = session.scalar(
            select(BrandConfig).where(
                (func.lower(BrandConfig.name) == clean_name.lower())
                | (BrandConfig.brand_id == slug)
            )
        )
        if brand is not None:
            return brand
        return BrandConfig(
            brand_id=slug,
            name=clean_name,
            tone="friendly",
            allowed_actions=list(DEFAULT_ALLOWED_ACTIONS),
            languages=list(DEFAULT_LANGUAGES),
            max_reschedule_days=3,
            allow_prepaid_switch=True,
            voice_fallback_enabled=True,
        )

    return BrandConfig(
        brand_id="default",
        name="Dellivery Partner",
        tone="friendly",
        allowed_actions=list(DEFAULT_ALLOWED_ACTIONS),
        languages=list(DEFAULT_LANGUAGES),
        max_reschedule_days=3,
        allow_prepaid_switch=True,
        voice_fallback_enabled=True,
    )

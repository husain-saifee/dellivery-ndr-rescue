from __future__ import annotations

import asyncio
import logging
import statistics
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.agent.orchestrator import send_reminder_or_escalate, start_conversation
from app.api import (
    SSEBroadcaster,
    emit_sse,
    ensure_utc,
    get_tms_client,
    serialize_brand,
    serialize_conversation,
    serialize_message,
    serialize_shipment,
    serialize_timeline_event,
    serialize_tms_action,
    serialize_voice_call,
)
from app.config import get_settings
from app.db.models import (
    BrandConfig,
    Conversation,
    Message,
    Shipment,
    TMSAction,
    TimelineEvent,
    VoiceCall,
    utcnow,
)
from app.db.session import get_db
from app.safety.pii import mask_text, register_sensitive_secret
from app.tms.client import TMSClient, TMSError
from app.tms.poller import fetch_open_ndrs
from app.voice.fallback import trigger_voice_fallback

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ops", tags=["ops"])

_RESCUED_STATES: frozenset[str] = frozenset(
    {
        "RESOLVED_RESCHEDULED",
        "RESOLVED_ADDRESS_UPDATED",
        "RESOLVED_PREPAID_SWITCH",
    }
)
_RTO_STATES: frozenset[str] = frozenset({"RESOLVED_RTO_CONFIRMED"})
_RESOLVED_STATES: frozenset[str] = _RESCUED_STATES | _RTO_STATES
_TERMINAL_OR_PAUSED_STATES: frozenset[str] = _RESOLVED_STATES | frozenset(
    {"CLOSED_OPT_OUT", "CLOSED_ABUSE", "ESCALATED_HUMAN"}
)

_VALID_TONES: frozenset[str] = frozenset({"friendly", "formal", "concise"})
_VALID_ACTIONS: frozenset[str] = frozenset({"reattempt", "address_update", "prepaid", "rto"})
_VALID_LANGUAGES: frozenset[str] = frozenset({"en", "hi", "hinglish", "ta"})


class TakeoverRequest(BaseModel):
    takeover: bool


class HumanReplyRequest(BaseModel):
    text: str


class SyncRequest(BaseModel):
    tms_api_key: str | None = None
    max_pages: int = Field(default=5, ge=1, le=50)


class SeedSandboxRequest(BaseModel):
    tenant_name: str = "Dellivery Live Demo"
    count: int = Field(default=10, ge=1, le=50)


class UpdateBrandRequest(BaseModel):
    tone: str | None = None
    allowed_actions: list[str] | None = None
    languages: list[str] | None = None
    max_reschedule_days: int | None = None
    allow_prepaid_switch: bool | None = None
    voice_fallback_enabled: bool | None = None

    @field_validator("max_reschedule_days")
    @classmethod
    def _validate_days(cls, v: int | None) -> int | None:
        if v is not None and not (1 <= v <= 3):
            raise ValueError("max_reschedule_days must be between 1 and 3")
        return v

    @field_validator("tone")
    @classmethod
    def _validate_tone(cls, v: str | None) -> str | None:
        if v is not None and v not in _VALID_TONES:
            raise ValueError(f"tone must be one of {sorted(_VALID_TONES)}")
        return v

    @field_validator("allowed_actions")
    @classmethod
    def _validate_actions(cls, v: list[str] | None) -> list[str] | None:
        if v is not None:
            invalid = [a for a in v if a not in _VALID_ACTIONS]
            if invalid:
                raise ValueError(f"Invalid allowed_actions: {invalid}")
        return v

    @field_validator("languages")
    @classmethod
    def _validate_languages(cls, v: list[str] | None) -> list[str] | None:
        if v is not None:
            if len(v) == 0:
                raise ValueError("languages must not be empty")
            invalid = [lang for lang in v if lang not in _VALID_LANGUAGES]
            if invalid:
                raise ValueError(f"Invalid languages: {invalid}")
        return v


@router.get("/metrics")
def get_ops_metrics(
    source: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Metrics aligned with eval/report.md: WhatsApp utility billed once per contacted 24h session."""
    settings = get_settings()
    stmt = select(Conversation)
    if source and source != "all":
        stmt = stmt.where(Conversation.source == source)
    conversations = list(db.scalars(stmt).all())
    contacted = len(conversations)

    rescued_count = sum(1 for c in conversations if c.state in _RESCUED_STATES)
    rto_count = sum(1 for c in conversations if c.state in _RTO_STATES)
    resolved = rescued_count + rto_count
    opted_out_count = sum(
        1 for c in conversations if c.opted_out or c.state == "CLOSED_OPT_OUT"
    )
    needs_human_count = sum(
        1 for c in conversations if c.needs_human or c.human_takeover
    )
    rescued_pct = round((rescued_count / contacted) * 100.0, 2) if contacted > 0 else 0.0

    ttr_seconds: list[float] = []
    for c in conversations:
        if c.state in _RESOLVED_STATES and c.resolved_at is not None and c.created_at is not None:
            resolved_dt = ensure_utc(c.resolved_at)
            created_dt = ensure_utc(c.created_at)
            if resolved_dt is not None and created_dt is not None:
                ttr_seconds.append(max(0.0, (resolved_dt - created_dt).total_seconds()))

    median_ttr_seconds = round(float(statistics.median(ttr_seconds)), 2) if ttr_seconds else 0.0

    token_cost = sum(float(c.token_cost_inr or 0.0) for c in conversations)
    wa_cost = contacted * float(settings.whatsapp_utility_fee_inr or 0.0)
    total_cost_inr = round(token_cost + wa_cost, 4)
    avg_cost_per_rescue_inr = (
        round(total_cost_inr / rescued_count, 4) if rescued_count > 0 else 0.0
    )

    cod_at_risk_inr = 0.0
    cod_rescued_inr = 0.0
    by_reason: dict[str, dict[str, Any]] = {}
    for c in conversations:
        ship = c.shipment
        cod = float(ship.cod_amount or 0.0) if ship is not None else 0.0
        reason = ship.reason_code if ship is not None else "UNKNOWN"
        bucket = by_reason.setdefault(
            reason,
            {"total": 0, "rescued": 0, "rto": 0, "opted_out": 0, "needs_human": 0},
        )
        bucket["total"] += 1
        cod_at_risk_inr += cod
        if c.state in _RESCUED_STATES:
            cod_rescued_inr += cod
            bucket["rescued"] += 1
        elif c.state in _RTO_STATES:
            bucket["rto"] += 1
        if c.opted_out or c.state == "CLOSED_OPT_OUT":
            bucket["opted_out"] += 1
        if c.needs_human or c.human_takeover:
            bucket["needs_human"] += 1
    for bucket in by_reason.values():
        bucket["rescued_pct"] = (
            round((bucket["rescued"] / bucket["total"]) * 100.0, 1) if bucket["total"] > 0 else 0.0
        )

    dup_stmt = select(func.count(TMSAction.id)).where(TMSAction.status == "RECONCILED")
    if source and source != "all":
        dup_stmt = dup_stmt.join(Conversation, TMSAction.conversation_id == Conversation.id).where(
            Conversation.source == source
        )
    duplicate_writes_prevented = int(db.scalar(dup_stmt) or 0)

    return {
        "contacted": contacted,
        "resolved": resolved,
        "rescued_count": rescued_count,
        "rescued_pct": rescued_pct,
        "rto_count": rto_count,
        "opted_out_count": opted_out_count,
        "needs_human_count": needs_human_count,
        "median_ttr_seconds": median_ttr_seconds,
        "avg_cost_per_rescue_inr": avg_cost_per_rescue_inr,
        "total_cost_inr": total_cost_inr,
        "rto_freight_saved_low_inr": round(rescued_count * 150.0, 2),
        "rto_freight_saved_high_inr": round(rescued_count * 200.0, 2),
        "cod_at_risk_inr": round(cod_at_risk_inr, 2),
        "cod_rescued_inr": round(cod_rescued_inr, 2),
        "duplicate_writes_prevented": duplicate_writes_prevented,
        "by_reason": dict(sorted(by_reason.items())),
    }


def _parse_bool_filter(val: str | None) -> bool | None:
    if val is None:
        return None
    low = val.strip().lower()
    if low in ("", "all"):
        return None
    if low in ("true", "1", "yes"):
        return True
    if low in ("false", "0", "no"):
        return False
    return None


@router.get("/conversations")
def list_ops_conversations(
    state: str | None = Query(default=None),
    reason_code: str | None = Query(default=None),
    language: str | None = Query(default=None),
    brand: str | None = Query(default=None),
    needs_human: str | None = Query(default=None),
    opted_out: str | None = Query(default=None),
    source: str | None = Query(default=None),
    sort: str = Query(default="urgency"),
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(Conversation).join(
        Shipment,
        and_(
            Conversation.tms_api_key_hash == Shipment.tms_api_key_hash,
            Conversation.awb == Shipment.awb,
        ),
    )
    if sort == "urgency":
        stmt = stmt.order_by(
            Conversation.needs_human.desc(),
            Shipment.attempt_no.desc(),
            Shipment.cod_amount.desc(),
            Conversation.last_message_at.desc(),
        )
    else:
        stmt = stmt.order_by(Conversation.last_message_at.desc())

    if state and state != "all":
        stmt = stmt.where(Conversation.state == state)
    if reason_code and reason_code != "all":
        stmt = stmt.where(Shipment.reason_code == reason_code)
    if language and language != "all":
        stmt = stmt.where(Conversation.language == language)
    if brand and brand != "all":
        brand_clean = brand.strip().lower()
        stmt = stmt.where(
            (func.lower(Shipment.brand_name) == brand_clean)
            | (func.lower(Shipment.brand_id) == brand_clean)
        )
    nh_bool = _parse_bool_filter(needs_human)
    if nh_bool is not None:
        stmt = stmt.where(Conversation.needs_human == nh_bool)
    oo_bool = _parse_bool_filter(opted_out)
    if oo_bool is not None:
        stmt = stmt.where(Conversation.opted_out == oo_bool)
    if source and source != "all":
        stmt = stmt.where(Conversation.source == source)
    if q and q.strip():
        stmt = stmt.where(Conversation.awb.ilike(f"%{q.strip()}%"))

    convs = list(db.scalars(stmt.offset(offset).limit(limit)).all())
    if not convs:
        return []

    conv_ids = [c.id for c in convs]
    last_msg_subq = (
        select(Message.conversation_id, func.max(Message.id).label("max_id"))
        .where(Message.conversation_id.in_(conv_ids))
        .group_by(Message.conversation_id)
        .subquery()
    )
    last_msgs = list(
        db.scalars(
            select(Message).join(last_msg_subq, Message.id == last_msg_subq.c.max_id)
        ).all()
    )
    preview_by_cid = {m.conversation_id: m.text_masked for m in last_msgs}

    return [
        serialize_conversation(
            c,
            include_shipment=True,
            last_message_preview=preview_by_cid.get(c.id),
        )
        for c in convs
    ]


@router.get("/conversations/{conversation_id}")
def get_ops_conversation_detail(
    conversation_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    key_hash = conv.tms_api_key_hash or "default"
    shipment = db.get(Shipment, (key_hash, conv.awb)) or conv.shipment
    pii_vault = shipment.pii_vault if shipment is not None else None
    messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conv.id)
            .order_by(Message.id.asc())
        ).all()
    )
    timeline_events = list(
        db.scalars(
            select(TimelineEvent)
            .where(
                TimelineEvent.tms_api_key_hash == key_hash,
                TimelineEvent.awb == conv.awb,
            )
            .order_by(TimelineEvent.id.asc())
        ).all()
    )
    tms_actions = list(
        db.scalars(
            select(TMSAction)
            .where(
                TMSAction.tms_api_key_hash == key_hash,
                TMSAction.awb == conv.awb,
            )
            .order_by(TMSAction.id.asc())
        ).all()
    )
    voice_calls = list(
        db.scalars(
            select(VoiceCall)
            .where(VoiceCall.conversation_id == conv.id)
            .order_by(VoiceCall.id.asc())
        ).all()
    )
    last_preview = messages[-1].text_masked if messages else None
    return {
        "conversation": serialize_conversation(
            conv, include_shipment=True, last_message_preview=last_preview
        ),
        "shipment": serialize_shipment(shipment) if shipment is not None else {},
        "messages": [serialize_message(m, ops_safe=True, pii_vault=pii_vault) for m in messages],
        "timeline_events": [serialize_timeline_event(ev) for ev in timeline_events],
        "tms_actions": [serialize_tms_action(act) for act in tms_actions],
        "voice_calls": [serialize_voice_call(vc) for vc in voice_calls],
    }


@router.post("/conversations/{conversation_id}/takeover")
def toggle_human_takeover(
    conversation_id: str,
    body: TakeoverRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    key_hash = conv.tms_api_key_hash or "default"
    conv.human_takeover = bool(body.takeover)
    event_type = "HUMAN_TAKEOVER_ENABLED" if body.takeover else "HUMAN_TAKEOVER_RELEASED"
    db.add(
        TimelineEvent(
            tms_api_key_hash=key_hash,
            awb=conv.awb,
            conversation_id=conv.id,
            event_type=event_type,
            actor="human_ops",
            metadata_masked={"takeover": bool(body.takeover)},
        )
    )
    db.commit()
    db.refresh(conv)

    emit_sse(
        request,
        "conversation_updated",
        {"conversation_id": conv.id, "awb": conv.awb, "human_takeover": conv.human_takeover},
    )
    emit_sse(request, "metrics_updated", {"conversation_id": conv.id})
    return serialize_conversation(conv, include_shipment=True)


@router.post("/conversations/{conversation_id}/messages")
def send_human_ops_message(
    conversation_id: str,
    body: HumanReplyRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    clean_text = body.text.strip()
    if not clean_text:
        raise HTTPException(status_code=422, detail="Message text cannot be empty")

    key_hash = conv.tms_api_key_hash or "default"
    shipment = db.get(Shipment, (key_hash, conv.awb)) or conv.shipment
    pii_vault = shipment.pii_vault if shipment is not None else None
    masked = mask_text(clean_text, pii_vault)

    # Auto-pause AI immediately when a human operator replies!
    if not conv.human_takeover:
        conv.human_takeover = True
        db.add(
            TimelineEvent(
                tms_api_key_hash=key_hash,
                awb=conv.awb,
                conversation_id=conv.id,
                event_type="HUMAN_TAKEOVER_ENABLED",
                actor="human_ops",
                metadata_masked={"takeover": True, "auto_paused_on_reply": True},
            )
        )

    msg = Message(
        conversation_id=conv.id,
        sender="human_ops",
        text_masked=masked,
        text_display=clean_text,
        intent=None,
        language=conv.language,
        script=conv.script,
    )
    db.add(msg)
    conv.last_message_at = utcnow()
    db.add(
        TimelineEvent(
            tms_api_key_hash=key_hash,
            awb=conv.awb,
            conversation_id=conv.id,
            event_type="HUMAN_REPLY_SENT",
            actor="human_ops",
            metadata_masked={"language": conv.language},
        )
    )
    db.commit()
    db.refresh(msg)
    db.refresh(conv)

    emit_sse(
        request,
        "message_created",
        {"conversation_id": conv.id, "awb": conv.awb, "sender": "human_ops"},
    )
    emit_sse(
        request,
        "conversation_updated",
        {"conversation_id": conv.id, "awb": conv.awb, "state": conv.state, "human_takeover": True},
    )
    return {
        "message": serialize_message(msg, ops_safe=True, pii_vault=pii_vault),
        "conversation": serialize_conversation(conv, include_shipment=True),
    }


@router.post("/conversations/{conversation_id}/remind")
async def remind_conversation(
    conversation_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if conv.opted_out or conv.human_takeover or conv.state in _TERMINAL_OR_PAUSED_STATES:
        raise HTTPException(
            status_code=409,
            detail="Reminder unavailable for opted-out, takeover, or terminal conversation",
        )

    res = await send_reminder_or_escalate(db, conv)
    db.refresh(conv)

    emit_sse(
        request,
        "conversation_updated",
        {"conversation_id": conv.id, "awb": conv.awb, "state": conv.state},
    )
    emit_sse(request, "metrics_updated", {"conversation_id": conv.id})
    return {
        **res,
        "conversation": serialize_conversation(conv, include_shipment=True),
    }


@router.post("/conversations/{conversation_id}/voice-fallback")
async def trigger_ops_voice_fallback(
    conversation_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if conv.opted_out or conv.state == "CLOSED_OPT_OUT":
        raise HTTPException(
            status_code=409,
            detail="Voice fallback disabled for opted-out customer",
        )

    key_hash = conv.tms_api_key_hash or "default"
    shipment = db.get(Shipment, (key_hash, conv.awb)) or conv.shipment
    if shipment is None:
        raise HTTPException(status_code=404, detail="Shipment not found")

    vc = await trigger_voice_fallback(db, conv, shipment)
    db.refresh(conv)

    emit_sse(
        request,
        "timeline_event",
        {"conversation_id": conv.id, "awb": conv.awb, "event_type": "VOICE_FALLBACK_TRIGGERED"},
    )
    emit_sse(
        request,
        "conversation_updated",
        {"conversation_id": conv.id, "awb": conv.awb, "state": conv.state},
    )
    return {
        "voice_call": serialize_voice_call(vc),
        "conversation": serialize_conversation(conv, include_shipment=True),
    }


def _resolve_sync_api_key(request: Request, explicit: str | None) -> str:
    if explicit and explicit.strip():
        key = explicit.strip()
        register_sensitive_secret(key)
        return key
    state_key = getattr(request.app.state, "default_tms_api_key", "") or ""
    if state_key.strip():
        register_sensitive_secret(state_key.strip())
        return state_key.strip()
    cfg_key = get_settings().tms_default_api_key or ""
    if cfg_key.strip():
        register_sensitive_secret(cfg_key.strip())
        return cfg_key.strip()
    return ""


@router.post("/sync")
async def sync_tms_ndrs(
    body: SyncRequest,
    request: Request,
    db: Session = Depends(get_db),
    tms_client: TMSClient = Depends(get_tms_client),
) -> dict[str, Any]:
    api_key = _resolve_sync_api_key(request, body.tms_api_key)
    if not api_key:
        raise HTTPException(
            status_code=400,
            detail="No TMS API key configured. Seed sandbox or pass tms_api_key.",
        )

    try:
        stats = await fetch_open_ndrs(db, tms_client, api_key, max_pages=body.max_pages)
    except TMSError as exc:
        raise HTTPException(status_code=502, detail=f"TMS sync failed: {exc}") from exc

    emit_sse(request, "sync_completed", stats)
    emit_sse(request, "metrics_updated", stats)
    return {
        "ok": True,
        **stats,
        "ingested": stats["shipments_upserted"],
    }


@router.post("/sandbox/seed")
async def seed_sandbox_demo(
    request: Request,
    body: SeedSandboxRequest | None = None,
    db: Session = Depends(get_db),
    tms_client: TMSClient = Depends(get_tms_client),
) -> dict[str, Any]:
    req = body or SeedSandboxRequest()
    try:
        tenant_data = await tms_client.create_sandbox_tenant(req.tenant_name)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Sandbox tenant creation failed: {exc}") from exc

    api_key = str(tenant_data.get("api_key") or "").strip()
    if not api_key:
        raise HTTPException(status_code=502, detail="Sandbox tenant response missing api_key")

    register_sensitive_secret(api_key)
    request.app.state.default_tms_api_key = api_key

    try:
        stats = await fetch_open_ndrs(db, tms_client, api_key, max_pages=1)
    except TMSError as exc:
        raise HTTPException(status_code=502, detail=f"Sandbox NDR fetch failed: {exc}") from exc

    shipments = list(
        db.scalars(
            select(Shipment).order_by(Shipment.created_at.desc()).limit(50)
        ).all()
    )
    existing_live_keys = set(
        db.execute(
            select(Conversation.tms_api_key_hash, Conversation.awb).where(
                Conversation.source == "live"
            )
        ).all()
    )

    candidates: list[Shipment] = []
    seen_reasons: set[str] = set()
    for s in shipments:
        if (s.tms_api_key_hash, s.awb) in existing_live_keys:
            continue
        if s.reason_code not in seen_reasons:
            candidates.append(s)
            seen_reasons.add(s.reason_code)
        if len(candidates) >= req.count:
            break
    if len(candidates) < req.count:
        chosen = {(s.tms_api_key_hash, s.awb) for s in candidates}
        for s in shipments:
            if (s.tms_api_key_hash, s.awb) in existing_live_keys or (s.tms_api_key_hash, s.awb) in chosen:
                continue
            candidates.append(s)
            chosen.add((s.tms_api_key_hash, s.awb))
            if len(candidates) >= req.count:
                break

    started = 0
    for s in candidates:
        await start_conversation(db, s, tms_api_key=api_key, source="live")
        started += 1

    emit_sse(
        request,
        "sync_completed",
        {"shipments_synced": stats["shipments_upserted"], "conversations_started": started},
    )
    emit_sse(request, "metrics_updated", {"conversations_started": started})

    return {
        "ok": True,
        "shipments_synced": stats["shipments_upserted"],
        "ingested": stats["shipments_upserted"],
        "conversations_started": started,
    }


@router.get("/brands")
def list_brands(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    brands = list(db.scalars(select(BrandConfig).order_by(BrandConfig.name.asc())).all())
    return [serialize_brand(b) for b in brands]


@router.put("/brands/{brand_id}")
def update_brand_config(
    brand_id: str,
    body: UpdateBrandRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    brand = db.get(BrandConfig, brand_id)
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found")

    if body.tone is not None:
        brand.tone = body.tone
    if body.allowed_actions is not None:
        brand.allowed_actions = list(body.allowed_actions)
    if body.languages is not None:
        brand.languages = list(body.languages)
    if body.max_reschedule_days is not None:
        brand.max_reschedule_days = int(body.max_reschedule_days)
    if body.allow_prepaid_switch is not None:
        brand.allow_prepaid_switch = bool(body.allow_prepaid_switch)
    if body.voice_fallback_enabled is not None:
        brand.voice_fallback_enabled = bool(body.voice_fallback_enabled)

    db.commit()
    db.refresh(brand)

    serialized = serialize_brand(brand)
    emit_sse(request, "brand_updated", {"brand_id": brand.brand_id})
    return serialized


@router.get("/stream")
async def stream_ops_events(request: Request) -> StreamingResponse:
    broadcaster = getattr(request.app.state, "sse_broadcaster", None)
    if not isinstance(broadcaster, SSEBroadcaster):
        broadcaster = SSEBroadcaster()
        request.app.state.sse_broadcaster = broadcaster

    queue = broadcaster.subscribe()

    async def event_generator():
        try:
            yield 'event: heartbeat\ndata: {"status":"connected"}\n\n'
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event_type, data_json = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"event: {event_type}\ndata: {data_json}\n\n"
                except asyncio.TimeoutError:
                    yield 'event: heartbeat\ndata: {"status":"ok"}\n\n'
        except asyncio.CancelledError:
            pass
        finally:
            broadcaster.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

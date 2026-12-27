from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.llm import LLMClient
from app.agent.orchestrator import process_customer_message, start_conversation
from app.api import (
    emit_sse,
    get_tms_client,
    serialize_conversation,
    serialize_message,
    serialize_shipment,
    serialize_timeline_event,
    serialize_tms_action,
)
from app.config import get_settings
from app.db.models import Conversation, Message, Shipment, TMSAction, TimelineEvent, hash_api_key
from app.db.session import get_db
from app.safety.pii import register_sensitive_secret
from app.tms.client import TMSClient, TMSNotFoundError
from app.tms.poller import lookup_shipment_for_eval

router = APIRouter(prefix="/api/chat", tags=["chat"])

_TERMINAL_STATES: frozenset[str] = frozenset(
    {
        "RESOLVED_RESCHEDULED",
        "RESOLVED_ADDRESS_UPDATED",
        "RESOLVED_PREPAID_SWITCH",
        "RESOLVED_RTO_CONFIRMED",
        "CLOSED_OPT_OUT",
        "CLOSED_ABUSE",
        "ESCALATED_HUMAN",
    }
)


class StartChatSessionRequest(BaseModel):
    awb: str
    tms_api_key: str | None = None


class SendChatMessageRequest(BaseModel):
    text: str


def _resolve_api_key(request: Request, explicit_key: str | None) -> str:
    if explicit_key and explicit_key.strip():
        key = explicit_key.strip()
        register_sensitive_secret(key)
        return key
    app_key = getattr(request.app.state, "default_tms_api_key", "") or ""
    if app_key.strip():
        register_sensitive_secret(app_key.strip())
        return app_key.strip()
    cfg_key = get_settings().tms_default_api_key or ""
    if cfg_key.strip():
        register_sensitive_secret(cfg_key.strip())
        return cfg_key.strip()
    return ""


def _build_session_payload(db: Session, conv: Conversation) -> dict[str, Any]:
    key_hash = conv.tms_api_key_hash or "default"
    shipment = db.get(Shipment, (key_hash, conv.awb)) or conv.shipment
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
    last_preview = messages[-1].text_masked if messages else None
    return {
        "conversation": serialize_conversation(
            conv, include_shipment=True, last_message_preview=last_preview
        ),
        "shipment": serialize_shipment(shipment) if shipment is not None else {},
        "messages": [serialize_message(m) for m in messages],
        "timeline_events": [serialize_timeline_event(ev) for ev in timeline_events],
        "tms_actions": [serialize_tms_action(act) for act in tms_actions],
    }


@router.post("/sessions")
async def start_or_resume_chat_session(
    body: StartChatSessionRequest,
    request: Request,
    db: Session = Depends(get_db),
    tms_client: TMSClient = Depends(get_tms_client),
) -> dict[str, Any]:
    awb = body.awb.strip()
    if not awb:
        raise HTTPException(status_code=422, detail="AWB is required")

    effective_key = _resolve_api_key(request, body.tms_api_key)
    key_hash = hash_api_key(effective_key) if effective_key else None

    shipment: Shipment | None = None
    if key_hash is not None:
        shipment = db.get(Shipment, (key_hash, awb))
    if shipment is None:
        shipment = db.scalar(
            select(Shipment).where(Shipment.awb == awb).order_by(Shipment.updated_at.desc())
        )

    if shipment is None:
        if not effective_key:
            raise HTTPException(
                status_code=404,
                detail=f"Shipment {awb} not found. Sync TMS or supply tms_api_key.",
            )
        try:
            shipment = await lookup_shipment_for_eval(db, tms_client, effective_key, awb)
        except TMSNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"AWB {awb} not found in TMS") from exc

    existing = db.scalar(
        select(Conversation)
        .where(
            Conversation.tms_api_key_hash == shipment.tms_api_key_hash,
            Conversation.awb == awb,
            Conversation.source == "live",
        )
        .order_by(Conversation.created_at.desc())
    )
    if existing is not None and existing.state not in _TERMINAL_STATES:
        if effective_key and not existing.tms_api_key:
            existing.tms_api_key = effective_key
            db.commit()
            db.refresh(existing)
        return _build_session_payload(db, existing)

    conv, _ = await start_conversation(
        db,
        shipment,
        tms_api_key=effective_key or None,
        source="live",
    )
    emit_sse(
        request,
        "conversation_updated",
        {"conversation_id": conv.id, "awb": conv.awb, "state": conv.state},
    )
    emit_sse(request, "metrics_updated", {"source": "live"})
    return _build_session_payload(db, conv)


@router.get("/sessions/{conversation_id}")
def get_chat_session(
    conversation_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Chat session not found")
    return _build_session_payload(db, conv)


@router.post("/sessions/{conversation_id}/messages")
async def send_chat_message(
    conversation_id: str,
    body: SendChatMessageRequest,
    request: Request,
    db: Session = Depends(get_db),
    tms_client: TMSClient = Depends(get_tms_client),
) -> dict[str, Any]:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Chat session not found")

    if not conv.tms_api_key:
        fallback_key = _resolve_api_key(request, None)
        if fallback_key:
            conv.tms_api_key = fallback_key
            db.commit()

    byok_key = (request.headers.get("X-Gemini-Api-Key") or "").strip() or None
    if byok_key and len(byok_key) >= 12:
        register_sensitive_secret(byok_key)

    result = await process_customer_message(
        db,
        conv,
        body.text,
        tms_client=tms_client,
        llm_client=LLMClient(api_key=byok_key) if byok_key else None,
    )
    emit_sse(
        request,
        "conversation_updated",
        {"conversation_id": conv.id, "awb": conv.awb, "state": conv.state},
    )
    emit_sse(request, "metrics_updated", {"source": conv.source})

    payload = _build_session_payload(db, conv)
    payload["replies"] = result.messages
    payload["model_used"] = result.model_used
    return payload

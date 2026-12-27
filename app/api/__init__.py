from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import Request

from app.db.models import (
    BrandConfig,
    Conversation,
    Message,
    Shipment,
    TMSAction,
    TimelineEvent,
    VoiceCall,
)
from app.safety.pii import mask_ops_display_text, mask_text
from app.tms.client import TMSClient

logger = logging.getLogger(__name__)

_FORBIDDEN_KEYS: frozenset[str] = frozenset(
    {
        "tms_api_key",
        "tms_api_key_hash",
        "pii_vault",
        "slot_state",
        "baseline_snapshot",
        "customer_phone",
        "customer_name",
    }
)


def get_tms_client(request: Request) -> TMSClient:
    client = getattr(request.app.state, "tms_client", None)
    if client is None:
        client = TMSClient()
        request.app.state.tms_client = client
    return client


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso_or_none(dt: datetime | None) -> str | None:
    normalized = ensure_utc(dt)
    return normalized.isoformat() if normalized is not None else None


def _sanitize_payload(obj: Any) -> Any:
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            if k in _FORBIDDEN_KEYS:
                continue
            if k in {"line1", "landmark"} and v:
                cleaned[k] = "[ADDRESS_REDACTED]"
            else:
                cleaned[k] = _sanitize_payload(v)
        return cleaned
    if isinstance(obj, list):
        return [_sanitize_payload(item) for item in obj]
    return obj


def _sanitize_tms_snapshot(snapshot: dict[str, Any] | None) -> dict[str, Any] | None:
    if not snapshot:
        return None
    safe_keys = (
        "awb",
        "ndr_id",
        "brand",
        "status",
        "payment_mode",
        "payment_link",
        "cod_amount",
        "next_attempt",
        "opted_out",
        "attempt_no",
        "reason_code",
        "courier_remark",
    )
    out: dict[str, Any] = {}
    for k in safe_keys:
        if k in snapshot and snapshot[k] is not None:
            out[k] = snapshot[k]
    addr = snapshot.get("address")
    if isinstance(addr, dict):
        out["address"] = {
            k: addr[k]
            for k in ("city", "pincode")
            if k in addr and addr[k] is not None
        }
    return out


def serialize_shipment(shipment: Shipment) -> dict[str, Any]:
    snap = _sanitize_tms_snapshot(shipment.tms_snapshot)
    next_attempt = snap.get("next_attempt") if snap else None
    payment_link = snap.get("payment_link") if snap else None
    return {
        "awb": shipment.awb,
        "ndr_id": shipment.ndr_id,
        "brand_id": shipment.brand_id,
        "brand_name": shipment.brand_name,
        "reason_code": shipment.reason_code,
        "courier_remark": shipment.courier_remark,
        "attempt_no": int(shipment.attempt_no or 1),
        "cod_amount": float(shipment.cod_amount or 0.0),
        "payment_mode": shipment.payment_mode,
        "payment_link": payment_link,
        "city": shipment.city,
        "original_pincode": shipment.original_pincode,
        "preferred_language": shipment.preferred_language,
        "status": shipment.status,
        "opted_out": bool(shipment.opted_out),
        "next_attempt": next_attempt,
        "tms_snapshot": snap,
    }


def serialize_conversation(
    conv: Conversation,
    *,
    include_shipment: bool = False,
    last_message_preview: str | None = None,
) -> dict[str, Any]:
    pending = _sanitize_payload(conv.pending_action) if conv.pending_action else None
    data: dict[str, Any] = {
        "id": conv.id,
        "awb": conv.awb,
        "source": conv.source,
        "state": conv.state,
        "language": conv.language,
        "script": conv.script,
        "outcome": conv.outcome,
        "pending_action": pending,
        "human_takeover": bool(conv.human_takeover),
        "needs_human": bool(conv.needs_human),
        "opted_out": bool(conv.opted_out),
        "off_topic_count": int(conv.off_topic_count or 0),
        "reminder_count": int(conv.reminder_count or 0),
        "voice_fallback_status": conv.voice_fallback_status,
        "token_cost_inr": float(conv.token_cost_inr or 0.0),
        "created_at": iso_or_none(conv.created_at),
        "last_message_at": iso_or_none(conv.last_message_at),
        "resolved_at": iso_or_none(conv.resolved_at),
    }
    if last_message_preview is not None:
        data["last_message_preview"] = last_message_preview
    if include_shipment and conv.shipment is not None:
        ship = serialize_shipment(conv.shipment)
        data["shipment"] = ship
        data["brand_name"] = ship["brand_name"]
        data["brand_id"] = ship["brand_id"]
        data["reason_code"] = ship["reason_code"]
        data["cod_amount"] = ship["cod_amount"]
        data["attempt_no"] = ship["attempt_no"]
        data["city"] = ship["city"]
        data["original_pincode"] = ship["original_pincode"]
        data["shipment_status"] = ship["status"]
    return data


def serialize_message(
    msg: Message,
    *,
    ops_safe: bool = False,
    pii_vault: dict[str, Any] | None = None,
) -> dict[str, Any]:
    display = mask_ops_display_text(msg.text_display, pii_vault) if ops_safe else msg.text_display
    return {
        "id": msg.id,
        "conversation_id": msg.conversation_id,
        "sender": msg.sender,
        "text_masked": msg.text_masked,
        "text_display": display,
        "intent": msg.intent,
        "language": msg.language,
        "script": msg.script,
        "created_at": iso_or_none(msg.created_at),
    }


def serialize_timeline_event(ev: TimelineEvent) -> dict[str, Any]:
    return {
        "id": ev.id,
        "awb": ev.awb,
        "conversation_id": ev.conversation_id,
        "event_type": ev.event_type,
        "actor": ev.actor,
        "metadata_masked": _sanitize_payload(ev.metadata_masked or {}),
        "created_at": iso_or_none(ev.created_at),
    }


def serialize_tms_action(act: TMSAction) -> dict[str, Any]:
    return {
        "id": act.id,
        "conversation_id": act.conversation_id,
        "awb": act.awb,
        "action_type": act.action_type,
        "idempotency_key": act.idempotency_key,
        "payload": _sanitize_payload(act.payload or {}),
        "status": act.status,
        "attempts": int(act.attempts or 1),
        "http_status": act.http_status,
        "latency_ms": act.latency_ms,
        "reconciled_from_get": bool(act.reconciled_from_get),
        "last_error": mask_text(act.last_error, include_registered=True) if act.last_error else None,
        "created_at": iso_or_none(act.created_at),
        "updated_at": iso_or_none(act.updated_at),
    }


def serialize_voice_call(vc: VoiceCall) -> dict[str, Any]:
    return {
        "id": vc.id,
        "conversation_id": vc.conversation_id,
        "awb": vc.awb,
        "language": vc.language,
        "script_text_masked": vc.script_text_masked,
        "status": vc.status,
        "provider": vc.provider,
        "dtmf_digit": vc.dtmf_digit,
        "dtmf_outcome": vc.dtmf_outcome,
        "created_at": iso_or_none(vc.created_at),
    }


def serialize_brand(brand: BrandConfig) -> dict[str, Any]:
    return {
        "brand_id": brand.brand_id,
        "name": brand.name,
        "tone": brand.tone,
        "allowed_actions": list(brand.allowed_actions or []),
        "languages": list(brand.languages or []),
        "max_reschedule_days": int(brand.max_reschedule_days),
        "allow_prepaid_switch": bool(brand.allow_prepaid_switch),
        "voice_fallback_enabled": bool(brand.voice_fallback_enabled),
        "updated_at": iso_or_none(brand.updated_at),
    }


class SSEBroadcaster:
    """In-memory bounded pub/sub broadcaster for sanitized Ops Console SSE events."""

    def __init__(self, max_queue_size: int = 100) -> None:
        self._subscribers: set[asyncio.Queue[tuple[str, str]]] = set()
        self._max_queue_size = max_queue_size

    def subscribe(self) -> asyncio.Queue[tuple[str, str]]:
        q: asyncio.Queue[tuple[str, str]] = asyncio.Queue(maxsize=self._max_queue_size)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[tuple[str, str]]) -> None:
        self._subscribers.discard(q)

    def publish(self, event_type: str, data: dict[str, Any]) -> None:
        sanitized = _sanitize_payload(data)
        payload_str = json.dumps(sanitized, default=str, ensure_ascii=False)
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait((event_type, payload_str))
            except asyncio.QueueFull:
                pass


def emit_sse(request: Request, event_type: str, data: dict[str, Any]) -> None:
    broadcaster = getattr(request.app.state, "sse_broadcaster", None)
    if isinstance(broadcaster, SSEBroadcaster):
        broadcaster.publish(event_type, data)

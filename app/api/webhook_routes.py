"""Lean TMS webhook ingress: optional HMAC secret, ndr_id dedup, live outreach trigger."""
from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.orchestrator import start_conversation
from app.api import emit_sse
from app.config import get_settings
from app.db.models import Conversation, Shipment, hash_api_key
from app.db.session import get_db
from app.tms.poller import upsert_shipment_from_ndr

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


@router.post("/tms")
async def tms_ndr_webhook(
    payload: dict[str, Any], request: Request, start_outreach: bool = Query(default=True),
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"), db: Session = Depends(get_db),
) -> dict[str, Any]:
    cfg = get_settings()
    secret = (cfg.tms_webhook_secret or "").strip()
    if secret and not (x_webhook_secret and hmac.compare_digest(x_webhook_secret, secret)):
        raise HTTPException(status_code=401, detail="Invalid or missing webhook secret")
    ndr = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    awb = str(ndr.get("awb") or "").strip()
    if not awb:
        raise HTTPException(status_code=422, detail="awb is required")
    ndr_id = str(ndr.get("ndr_id") or "").strip() or None
    api_key = (getattr(request.app.state, "default_tms_api_key", "") or cfg.tms_default_api_key or "").strip()
    key_hash = hash_api_key(api_key)
    if ndr_id and db.scalar(select(Shipment.awb).where(Shipment.tms_api_key_hash == key_hash, Shipment.ndr_id == ndr_id).limit(1)):
        return {"status": "duplicate", "awb": awb, "ndr_id": ndr_id}
    shipment = upsert_shipment_from_ndr(db, ndr, api_key, source_event="NDR_WEBHOOK_RECEIVED")
    if not start_outreach or not api_key or shipment.opted_out:
        return {"status": "recorded", "awb": shipment.awb, "ndr_id": ndr_id}
    existing = db.scalar(select(Conversation.id).where(Conversation.tms_api_key_hash == key_hash, Conversation.awb == shipment.awb, Conversation.source == "live").limit(1))
    if existing:
        return {"status": "duplicate", "awb": shipment.awb, "ndr_id": ndr_id, "conversation_id": existing}
    conv, _ = await start_conversation(db, shipment, tms_api_key=api_key, source="live")
    emit_sse(request, "conversation_updated", {"conversation_id": conv.id, "awb": conv.awb, "state": conv.state})
    emit_sse(request, "metrics_updated", {"source": "live"})
    return {"status": "started", "awb": shipment.awb, "ndr_id": ndr_id, "conversation_id": conv.id}

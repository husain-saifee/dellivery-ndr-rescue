from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Conversation, Shipment, TimelineEvent, VoiceCall, utcnow
from app.safety.pii import mask_text, register_pii_vault

logger = logging.getLogger(__name__)


def build_ivr_script_masked(
    *,
    language: str,
    brand_name: str,
    awb: str,
    cod_amount: float,
    pii_vault: dict[str, Any] | None = None,
) -> str:
    """Build a PII-free localized IVR script mentioning brand, AWB last 4, COD amount, and DTMF options."""
    from app.agent.templates import format_amount

    awb_last4 = (awb or "")[-4:] or "0000"
    amt = format_amount(cod_amount)

    if language == "hi":
        raw = (
            f"नमस्ते। यह कॉल आपके {brand_name} ऑर्डर (AWB अंतिम चार अंक {awb_last4}, राशि {amt}) की डिलीवरी के लिए है। "
            "डिलीवरी री-शेड्यूल करने के लिए 1 दबाएं, पता अपडेट कॉलबैक के लिए 2 दबाएं, या ऑर्डर रद्द करने के लिए 3 दबाएं।"
        )
    elif language == "ta":
        raw = (
            f"வணக்கம். உங்கள் {brand_name} ஆர்டர் (AWB கடைசி 4 இலக்கம் {awb_last4}, தொகை {amt}) டெலிவரிக்கான அழைப்பு. "
            "மறு-டெலிவரிக்கு 1 அழுத்தவும், முகவரி உதவிக்கு 2 அழுத்தவும், ஆர்டரை ரத்து செய்ய 3 அழுத்தவும்."
        )
    elif language == "hinglish":
        raw = (
            f"Namaste. Yeh call aapke {brand_name} order (AWB last 4 digits {awb_last4}, amount {amt}) ki delivery ke liye hai. "
            "Re-attempt schedule karne ke liye 1 dabayein, address callback ke liye 2 dabayein, ya cancel karne ke liye 3 dabayein."
        )
    else:
        raw = (
            f"Hello. This is an automated delivery call for your {brand_name} order ending in {awb_last4}, COD amount {amt}. "
            "Press 1 to reschedule delivery, press 2 for an address update callback, or press 3 to cancel."
        )

    return mask_text(raw, pii_vault=pii_vault, include_registered=True)


async def trigger_voice_fallback(
    db: Session,
    conversation: Conversation,
    shipment: Shipment,
    *,
    provider_webhook_url: str | None = None,
) -> VoiceCall:
    """Create and optionally dispatch an outbound IVR voice fallback call with zero PII."""
    register_pii_vault(shipment.pii_vault)
    key_hash = conversation.tms_api_key_hash or shipment.tms_api_key_hash or "default"

    script_masked = build_ivr_script_masked(
        language=conversation.language,
        brand_name=shipment.brand_name,
        awb=shipment.awb,
        cod_amount=shipment.cod_amount,
        pii_vault=shipment.pii_vault,
    )

    webhook = (provider_webhook_url or get_settings().voice_webhook_url or "").strip()
    provider = "simulator"
    call_status = "QUEUED"

    if webhook:
        provider = "webhook"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(
                    webhook,
                    json={
                        "conversation_id": conversation.id,
                        "awb_last4": shipment.awb[-4:],
                        "language": conversation.language,
                        "script_text_masked": script_masked,
                    },
                )
            if 200 <= resp.status_code < 300:
                call_status = "COMPLETED"
        except Exception as exc:  # pragma: no cover
            logger.warning("Voice webhook dispatch failed for %s: %s", conversation.id, type(exc).__name__)
            call_status = "QUEUED"

    voice_call = VoiceCall(
        conversation_id=conversation.id,
        tms_api_key_hash=key_hash,
        awb=shipment.awb,
        language=conversation.language,
        script_text_masked=script_masked,
        status=call_status,
        provider=provider,
    )
    db.add(voice_call)
    conversation.voice_fallback_status = call_status
    db.add(
        TimelineEvent(
            tms_api_key_hash=key_hash,
            awb=shipment.awb,
            conversation_id=conversation.id,
            event_type="VOICE_FALLBACK_TRIGGERED",
            actor="voice",
            metadata_masked={
                "language": conversation.language,
                "provider": provider,
                "status": call_status,
                "awb_last4": shipment.awb[-4:],
            },
        )
    )
    db.commit()
    db.refresh(voice_call)
    return voice_call


def _next_valid_morning_date(reference_date: date | None = None) -> str:
    from app.agent.dates import valid_reschedule_dates

    candidates = valid_reschedule_dates(max_days=3, reference_date=reference_date)
    if reference_date is not None:
        tomorrow = reference_date + timedelta(days=1)
        future = [d for d in candidates if d >= tomorrow]
        if future:
            return future[0].isoformat()
    return candidates[0].isoformat()


async def handle_voice_dtmf(
    db: Session,
    voice_call: VoiceCall,
    digit: str,
    *,
    tms_client: Any = None,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """Process interactive IVR DTMF digit (1=reattempt, 2=ops callback, 3=RTO) with real TMS write-back."""
    d = str(digit or "").strip()
    if d not in {"1", "2", "3"}:
        raise ValueError("DTMF digit must be '1', '2', or '3'")

    conv = db.get(Conversation, voice_call.conversation_id)
    if conv is None:
        raise ValueError("Conversation not found for voice call")
    if conv.opted_out or conv.state == "CLOSED_OPT_OUT":
        raise PermissionError("Customer opted out")

    key_hash = conv.tms_api_key_hash or voice_call.tms_api_key_hash or "default"
    awb = conv.awb
    api_key = conv.tms_api_key
    call_id = voice_call.id
    conv_id = conv.id

    db.add(
        TimelineEvent(
            tms_api_key_hash=key_hash,
            awb=awb,
            conversation_id=conv_id,
            event_type="VOICE_DTMF_RECEIVED",
            actor="voice",
            metadata_masked={"digit": d, "voice_call_id": call_id},
        )
    )
    db.commit()

    outcome_label = ""
    if d == "1":
        target_date = _next_valid_morning_date(reference_date)
        if tms_client is not None and api_key:
            await tms_client.execute_write(
                db,
                api_key=api_key,
                awb=awb,
                action_type="reattempt",
                payload={"date": target_date, "slot": "morning", "note": "Customer pressed 1 on IVR"},
                conversation_id=conv_id,
            )
        conv = db.get(Conversation, conv_id)
        ship = db.get(Shipment, (key_hash, awb))
        if conv is not None:
            conv.state = "RESOLVED_RESCHEDULED"
            conv.outcome = "reattempt"
            conv.resolved_at = utcnow()
            conv.voice_fallback_status = "COMPLETED"
        if ship is not None:
            ship.status = "REATTEMPT_SCHEDULED"
        outcome_label = f"reattempt:{target_date}:morning"
    elif d == "2":
        conv = db.get(Conversation, conv_id)
        if conv is not None:
            conv.state = "ESCALATED_HUMAN"
            conv.needs_human = True
            conv.human_takeover = True
            conv.voice_fallback_status = "COMPLETED"
        outcome_label = "callback_requested"
    else:
        if tms_client is not None and api_key:
            await tms_client.execute_write(
                db,
                api_key=api_key,
                awb=awb,
                action_type="rto",
                payload={"reason": "Customer pressed 3 on IVR (RTO)"},
                conversation_id=conv_id,
            )
        conv = db.get(Conversation, conv_id)
        ship = db.get(Shipment, (key_hash, awb))
        if conv is not None:
            conv.state = "RESOLVED_RTO_CONFIRMED"
            conv.outcome = "rto"
            conv.resolved_at = utcnow()
            conv.voice_fallback_status = "COMPLETED"
        if ship is not None:
            ship.status = "RTO_CONFIRMED"
        outcome_label = "rto_confirmed"

    vc = db.get(VoiceCall, call_id)
    if vc is not None:
        vc.status = "COMPLETED"
        vc.dtmf_digit = d
        vc.dtmf_outcome = outcome_label
    db.commit()
    if vc is not None:
        db.refresh(vc)
    if conv is not None:
        db.refresh(conv)
    return {"digit": d, "outcome": outcome_label, "voice_call": vc, "conversation": conv}

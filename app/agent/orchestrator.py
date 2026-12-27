"""Thin per-conversation turn shell: lock -> System 1 -> Tier-1/Tier-2 NLU -> pure policy -> TMS -> commit."""
from __future__ import annotations

import asyncio
import inspect
import logging
import re
import weakref
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.agent.fast_nlu import best_effort_fallback, try_fast_classify
from app.agent.language import detect_language_and_script, enforce_brand_language, infer_opener_language, script_for_language
from app.agent.llm import LLMClient, LLMExtractionResult, LLMUnavailableError
from app.agent.pincode import PincodeCheckResult, check_pincode_serviceable
from app.agent.policy import (
    PERMANENTLY_LOCKED_STATES, PolicyContext, PolicyDecision,
    apply_tms_write_outcome, evaluate_turn, finalize_reply, sync_pending_action,
)
from app.agent.state import SlotState, fast_confirm_intent
from app.agent.templates import render_already_resolved, render_human_escalation, render_opener, render_opt_out_ack, render_reminder
from app.db.models import Conversation, Message, Shipment, TimelineEvent, hash_api_key, resolve_brand_config, utcnow
from app.safety.guardrails import is_opt_out
from app.safety.pii import mask_text, register_sensitive_secret
from app.voice.fallback import trigger_voice_fallback

logger = logging.getLogger(__name__)
_CONVERSATION_LOCKS: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()
_PURE_THANKS_ACK_RE = re.compile(
    r"^\s*(?:thank\s*(?:you|u)?|thanks|thx|dhanyaw?ad|shukriya|nandri|धन्यवाद|शुक्रिया|நன்றி|ok(?:ay)?|k|yes|haan|sari|👍|👌|✅)[\s.!?,।]*$",
    re.IGNORECASE,
)


@dataclass
class OrchestratorResult:
    messages: list[str]
    intent: str
    state: str
    outcome: str | None = None
    tms_action: str | None = None
    token_cost_inr: float = 0.0
    model_used: str = ""


def _get_conv_lock(conv_id: str) -> asyncio.Lock:
    lock = _CONVERSATION_LOCKS.get(conv_id)
    if lock is None:
        lock = asyncio.Lock()
        _CONVERSATION_LOCKS[conv_id] = lock
    return lock


def _is_exc_type(exc: Exception, type_name: str) -> bool:
    return any(base.__name__ == type_name for base in type(exc).__mro__)


def _load_slot_state(conv: Conversation) -> SlotState:
    if isinstance(conv.slot_state, dict):
        try:
            return SlotState.model_validate(conv.slot_state)
        except Exception:
            pass
    return SlotState()


def _add_msg(db: Session, conv_id: str, sender: str, masked: str, display: str, intent: str | None, lang: str, script: str) -> None:
    db.add(Message(conversation_id=conv_id, sender=sender, text_masked=masked, text_display=display, intent=intent, language=lang, script=script))


async def _execute_tms_write(tms_client: Any, *, db: Session, conversation_id: str, awb: str, api_key: str, action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Call tms_client.execute_write compatibly across TMSClient and unit-test doubles."""
    fn = tms_client.execute_write
    all_kw = {"db": db, "conversation_id": conversation_id, "awb": awb, "api_key": api_key, "tms_api_key": api_key, "action_type": action_type, "payload": payload}
    try:
        params = inspect.signature(fn).parameters
        has_var = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        call_kw = {k: v for k, v in all_kw.items() if k != "tms_api_key"} if has_var else {k: v for k, v in all_kw.items() if k in params}
        result = fn(**call_kw)
    except TypeError:
        result = fn(db=db, conversation_id=conversation_id, awb=awb, api_key=api_key, action_type=action_type, payload=payload)
    if inspect.isawaitable(result):
        result = await result
    if isinstance(result, dict):
        return result
    if result is not None:
        out = dict(getattr(result, "shipment", None) or {})
        if getattr(result, "payment_link", None):
            out["payment_link"] = result.payment_link
        return out
    return {}


def _commit_turn(
    db: Session, *, conv_id: str, key_hash: str, awb: str, pii_vault: dict[str, Any], raw_text: str,
    lang: str, script: str, decision: PolicyDecision, token_cost: float, now: Any, tms_done: str | None, model_used: str,
) -> OrchestratorResult:
    """Single atomic DB commit for every normal turn outcome."""
    conv = db.get(Conversation, conv_id)
    shipment = db.get(Shipment, (key_hash, awb))
    assert conv is not None

    conv.state, conv.language, conv.script = decision.next_state, lang, script
    conv.slot_state = decision.slots.model_dump()
    conv.pending_action = sync_pending_action(decision.slots)
    conv.off_topic_count = decision.off_topic_count
    conv.token_cost_inr = float(conv.token_cost_inr or 0.0) + token_cost
    conv.last_message_at = now
    conv.needs_human = bool(conv.needs_human or decision.needs_human)
    conv.human_takeover = bool(conv.human_takeover or decision.human_takeover)
    conv.opted_out = bool(conv.opted_out or decision.opted_out)
    if decision.outcome is not None:
        conv.outcome = decision.outcome
    if decision.mark_resolved:
        conv.resolved_at = now

    if shipment is not None:
        if decision.opted_out:
            shipment.opted_out = True
        if decision.tms_write and tms_done and not decision.needs_human and not decision.opted_out:
            spec = decision.tms_write
            if spec.outcome == "reattempt" or spec.follow_up_reattempt:
                shipment.status = "REATTEMPT_SCHEDULED"
            if spec.outcome == "address_update" and spec.update_pincode:
                shipment.original_pincode = spec.update_pincode
                if spec.update_line1:
                    shipment.pii_vault = {**dict(shipment.pii_vault or {}), "line1": spec.update_line1}
            elif spec.outcome == "prepaid":
                shipment.payment_mode = "PREPAID_PENDING"
            elif spec.outcome == "rto":
                shipment.status = "RTO_CONFIRMED"

    _add_msg(db, conv_id, "customer", mask_text(raw_text, pii_vault, decision.extra_redactions, address_tag="[NEW_ADDRESS_CAPTURED]"), raw_text, decision.intent, lang, script)
    _add_msg(db, conv_id, "agent", mask_text(decision.reply_display, pii_vault, decision.extra_redactions, address_tag="[NEW_ADDRESS_CAPTURED]"), decision.reply_display, decision.intent, lang, script)
    for event_type, actor, meta in decision.timeline_events:
        db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=awb, conversation_id=conv_id, event_type=event_type, actor=actor, metadata_masked=meta))
    db.commit()
    db.refresh(conv)
    return OrchestratorResult(
        messages=[decision.reply_display] if decision.reply_display else [],
        intent=decision.intent, state=conv.state, outcome=decision.outcome,
        tms_action=tms_done, token_cost_inr=token_cost, model_used=model_used,
    )


async def start_conversation(
    db: Session, shipment: Shipment, *, tms_api_key: str | None = None, source: str = "live", language_override: str | None = None,
) -> tuple[Conversation, list[str]]:
    """Create a conversation and emit a remark-aware localized opener (0 LLM calls)."""
    if tms_api_key:
        register_sensitive_secret(tms_api_key)
    key_hash = shipment.tms_api_key_hash or hash_api_key(tms_api_key)
    brand = resolve_brand_config(db, shipment.brand_name)
    base_lang = language_override.strip().lower() if language_override and language_override.strip() else infer_opener_language(shipment.preferred_language, shipment.city)
    if base_lang not in {"en", "hi", "hinglish", "ta"}:
        base_lang = "en"
    lang, script = enforce_brand_language(base_lang, script_for_language(base_lang), brand.languages)
    now = utcnow()

    if shipment.opted_out:
        conv = Conversation(tms_api_key_hash=key_hash, awb=shipment.awb, tms_api_key=tms_api_key, source=source, state="CLOSED_OPT_OUT", outcome="opt_out", opted_out=True, language=lang, script=script, resolved_at=now, last_message_at=now)
        db.add(conv)
        db.flush()
        db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=shipment.awb, conversation_id=conv.id, event_type="OPT_OUT_SUPPRESSED", actor="system", metadata_masked={"reason": "shipment_already_opted_out"}))
        db.commit()
        db.refresh(conv)
        return conv, []

    opener = finalize_reply(
        render_opener(reason_code=shipment.reason_code, language=lang, brand_name=brand.name, cod_amount=shipment.cod_amount, tone=brand.tone, awb=shipment.awb, attempt_no=shipment.attempt_no, courier_remark=shipment.courier_remark),
        language=lang, script=script, brand_name=brand.name, cod_amount=shipment.cod_amount, allowed_actions=brand.allowed_actions,
    )
    conv = Conversation(tms_api_key_hash=key_hash, awb=shipment.awb, tms_api_key=tms_api_key, source=source, state="COLLECTING", language=lang, script=script, slot_state=SlotState(not_ordered_probed=(shipment.reason_code == "CUSTOMER_REFUSED")).model_dump(), last_message_at=now)
    db.add(conv)
    db.flush()
    _add_msg(db, conv.id, "agent", mask_text(opener, shipment.pii_vault), opener, None, lang, script)
    db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=shipment.awb, conversation_id=conv.id, event_type="OUTREACH_SENT", actor="agent", metadata_masked={"reason_code": shipment.reason_code, "attempt_no": shipment.attempt_no, "language": lang, "source": source}))
    db.commit()
    db.refresh(conv)
    return conv, [opener]


async def process_customer_message(
    db: Session, conversation: Conversation, text: str, *, tms_client: Any = None, llm_client: LLMClient | None = None, reference_date: date | None = None,
) -> OrchestratorResult:
    """Serialized per-conversation turn processor with Zero-TX-Across-I/O."""
    async with _get_conv_lock(conversation.id):
        return await _process_locked(db, conversation.id, text, tms_client=tms_client, llm_client=llm_client, reference_date=reference_date)


async def _process_locked(
    db: Session, conv_id: str, text: str, *, tms_client: Any, llm_client: LLMClient | None, reference_date: date | None,
) -> OrchestratorResult:
    conv = db.get(Conversation, conv_id)
    assert conv is not None
    key_hash, awb, tms_api_key = conv.tms_api_key_hash or "default", conv.awb, conv.tms_api_key
    shipment = db.get(Shipment, (key_hash, awb)) or conv.shipment
    assert shipment is not None
    if tms_api_key:
        register_sensitive_secret(tms_api_key)

    pii_vault = dict(shipment.pii_vault or {})
    brand = resolve_brand_config(db, shipment.brand_name)
    brand_actions, brand_max_days, cod_amount = list(brand.allowed_actions or []), int(brand.max_reschedule_days), float(shipment.cod_amount or 0.0)
    now = utcnow()

    # Stage 0: System 1 silent & permanently locked guards (RESOLVED_RESCHEDULED remains reopenable).
    if conv.opted_out or shipment.opted_out or conv.state == "CLOSED_OPT_OUT":
        conv.opted_out, conv.state, conv.last_message_at = True, "CLOSED_OPT_OUT", now
        _add_msg(db, conv_id, "customer", mask_text(text, pii_vault), text, "opt_out", conv.language, conv.script)
        db.commit()
        return OrchestratorResult(messages=[], intent="opt_out", state="CLOSED_OPT_OUT", model_used="guard")
    if conv.human_takeover or conv.state == "CLOSED_ABUSE":
        intent = "close_politely" if conv.state == "CLOSED_ABUSE" else None
        _add_msg(db, conv_id, "customer", mask_text(text, pii_vault), text, intent, conv.language, conv.script)
        conv.last_message_at = now
        db.commit()
        return OrchestratorResult(messages=[], intent=intent or "clarify", state=conv.state, model_used="guard")
    if conv.state in PERMANENTLY_LOCKED_STATES or conv.state == "ESCALATED_HUMAN" or (conv.state == "RESOLVED_RESCHEDULED" and _PURE_THANKS_ACK_RE.match(text or "")):
        is_esc = conv.state == "ESCALATED_HUMAN"
        reply = finalize_reply(render_human_escalation(conv.language) if is_esc else render_already_resolved(conv.language, conv.state), language=conv.language, script=conv.script, brand_name=brand.name, cod_amount=cod_amount, allowed_actions=brand_actions)
        _add_msg(db, conv_id, "customer", mask_text(text, pii_vault), text, None, conv.language, conv.script)
        _add_msg(db, conv_id, "agent", mask_text(reply, pii_vault), reply, "request_human" if is_esc else None, conv.language, conv.script)
        conv.last_message_at = now
        db.commit()
        return OrchestratorResult(messages=[reply], intent="request_human" if is_esc else "clarify", state=conv.state, outcome=conv.outcome, model_used="guard")

    det_lang, det_script = detect_language_and_script(text, preferred_language=conv.language)
    lang, script = enforce_brand_language(det_lang, det_script, list(brand.languages or ["en"]))
    conv.language, conv.script = lang, script

    # Pre-LLM STOP / Opt-out gate
    if is_opt_out(text):
        conv.opted_out, shipment.opted_out, conv.state, conv.outcome, conv.resolved_at, conv.last_message_at = True, True, "CLOSED_OPT_OUT", "opt_out", now, now
        conv.pending_action, conv.slot_state = None, SlotState().model_dump()
        _add_msg(db, conv_id, "customer", mask_text(text, pii_vault), text, "opt_out", lang, script)
        db.commit()
        tms_done = None
        if tms_client is not None and tms_api_key:
            try:
                await _execute_tms_write(tms_client, db=db, conversation_id=conv_id, awb=awb, api_key=tms_api_key, action_type="opt_out", payload={})
                tms_done = "opt_out"
            except Exception as exc:
                if not (_is_exc_type(exc, "TMSOptedOutError") or _is_exc_type(exc, "TMSTerminalError")):
                    raise
        ack = finalize_reply(render_opt_out_ack(lang), language=lang, script=script, brand_name=brand.name, cod_amount=cod_amount, allowed_actions=brand_actions)
        _add_msg(db, conv_id, "agent", mask_text(ack, pii_vault), ack, "opt_out", lang, script)
        db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=awb, conversation_id=conv_id, event_type="OPT_OUT", actor="customer", metadata_masked={"language": lang, "via": "system1"}))
        db.commit()
        return OrchestratorResult(messages=[ack], intent="opt_out", state="CLOSED_OPT_OUT", outcome="opt_out", tms_action=tms_done, model_used="system1_stop")

    # Snapshot & close read TX before ANY LLM/pincode/TMS network await (Zero-TX-Across-I/O).
    slots = _load_slot_state(conv)
    ctx = PolicyContext(
        current_state=conv.state, language=lang, script=script, brand_name=brand.name, brand_actions=brand_actions,
        brand_max_days=brand_max_days, brand_allow_prepaid=bool(brand.allow_prepaid_switch), cod_amount=cod_amount,
        city=shipment.city or "", off_topic_count=int(conv.off_topic_count or 0), slots=slots, reference_date=reference_date,
        prior_redactions=[v.strip() for v in (slots.address_line1, slots.address_landmark) if isinstance(v, str) and len(v.strip()) >= 4],
    )
    ship_ctx = {
        "awb_last4": awb[-4:], "brand_name": brand.name, "brand_tone": brand.tone, "allowed_actions": brand_actions,
        "allow_prepaid_switch": bool(brand.allow_prepaid_switch), "attempt_no": int(shipment.attempt_no or 1),
        "cod_amount": cod_amount, "reason_code": shipment.reason_code, "courier_remark": shipment.courier_remark or "",
        "city": shipment.city or "", "original_pincode": shipment.original_pincode or "",
    }
    inbound_masked = mask_text(text, pii_vault, ctx.prior_redactions, address_tag="[NEW_ADDRESS_CAPTURED]")
    history_masked = [{"sender": m.sender, "text": m.text_masked} for m in (conv.messages or [])[-6:]]
    slot_summary = slots.to_llm_summary()
    db.commit()

    # Stage 1 (Tier-1 INR 0) -> Stage 2 (Gemini 3.5 Flash-Lite -> 3.1 Flash-Lite -> outage fallback)
    fast_confirm = fast_confirm_intent(text) if ctx.current_state == "AWAITING_CONFIRMATION" else None
    extraction: LLMExtractionResult | None = (
        LLMExtractionResult(intent=fast_confirm, detected_language=lang, model_used="fast_confirm")
        if fast_confirm is not None
        else try_fast_classify(text, current_state=ctx.current_state, slot_state=slots, preferred_language=lang, max_days=brand_max_days, reference_date=reference_date)
    )
    if extraction is None:
        try:
            extraction = await (llm_client or LLMClient()).classify_and_extract(
                text_masked=inbound_masked, shipment_context=ship_ctx, history_masked=history_masked,
                current_state=ctx.current_state, required_language=lang, required_script=script,
                slot_summary=slot_summary, max_reschedule_days=brand_max_days, reference_date=reference_date,
            )
        except LLMUnavailableError as exc:
            logger.warning("LLM unavailable for conv %s: %s", conv_id, type(exc).__name__)
            extraction = best_effort_fallback(text, current_state=ctx.current_state, slot_state=slots, preferred_language=lang, max_days=brand_max_days, reference_date=reference_date)

    if extraction is None:
        esc = PolicyDecision(
            next_state="ESCALATED_HUMAN", slots=slots, intent="request_human", needs_human=True, off_topic_count=ctx.off_topic_count,
            reply_display=finalize_reply(render_human_escalation(lang), language=lang, script=script, brand_name=brand.name, cod_amount=cod_amount, allowed_actions=brand_actions),
            timeline_events=[("LLM_UNAVAILABLE_ESCALATED", "system", {"reason": "llm_unavailable"})], extra_redactions=list(ctx.prior_redactions),
        )
        return _commit_turn(db, conv_id=conv_id, key_hash=key_hash, awb=awb, pii_vault=pii_vault, raw_text=text, lang=lang, script=script, decision=esc, token_cost=0.0, now=now, tms_done=None, model_used="unavailable")

    # Stage 3: Pincode lookup (TX closed) -> dual takeover race check -> pure policy firewall
    pin_res: PincodeCheckResult | None = None
    if extraction.intent in {"address_update", "no_promise"} and extraction.pincode and "address_update" in brand_actions:
        pin_res = await check_pincode_serviceable(extraction.pincode, tms_client=tms_client, tms_api_key=tms_api_key, db=db)

    conv = db.get(Conversation, conv_id)
    assert conv is not None
    if conv.human_takeover:
        _add_msg(db, conv_id, "customer", inbound_masked, text, extraction.intent, lang, script)
        conv.last_message_at = now
        db.commit()
        return OrchestratorResult(messages=[], intent=extraction.intent, state=conv.state, token_cost_inr=float(extraction.token_cost_inr or 0.0), model_used=extraction.model_used)

    decision = evaluate_turn(ctx, extraction, text, pincode_result=pin_res)
    tms_done: str | None = None

    # Stage 4: Execute TMS write outside DB transaction, then fold result via pure helper.
    if decision.tms_write is not None and tms_client is not None and tms_api_key:
        spec = decision.tms_write
        db.commit()
        tms_resp, err_type = {}, None
        try:
            tms_resp = await _execute_tms_write(tms_client, db=db, conversation_id=conv_id, awb=awb, api_key=tms_api_key, action_type=spec.action_type, payload=spec.payload)
            if spec.follow_up_reattempt and spec.follow_up_reattempt.get("date") and spec.follow_up_reattempt.get("slot"):
                await _execute_tms_write(tms_client, db=db, conversation_id=conv_id, awb=awb, api_key=tms_api_key, action_type="reattempt", payload={"date": spec.follow_up_reattempt["date"], "slot": spec.follow_up_reattempt["slot"], "note": "Customer confirmed with address update"})
            tms_done = spec.action_type
        except Exception as exc:
            err_type = next((name for name in ("TMSOptedOutError", "TMSAmbiguousError", "TMSTerminalError") if _is_exc_type(exc, name)), None)
            if err_type is None and not decision.opted_out:
                raise
        if not decision.opted_out:
            decision = apply_tms_write_outcome(ctx, decision, tms_resp=tms_resp, write_error_type=err_type)
    elif decision.tms_write is not None and not decision.opted_out:
        decision = apply_tms_write_outcome(ctx, decision, tms_resp={}, write_error_type=None)

    return _commit_turn(db, conv_id=conv_id, key_hash=key_hash, awb=awb, pii_vault=pii_vault, raw_text=text, lang=lang, script=script, decision=decision, token_cost=float(extraction.token_cost_inr or 0.0), now=now, tms_done=tms_done, model_used=extraction.model_used)


async def send_reminder_or_escalate(db: Session, conversation: Conversation, *, force_escalate: bool = False) -> dict[str, Any]:
    """Send at most 1 localized reminder, then escalate to Ops + voice fallback."""
    if conversation.opted_out or conversation.human_takeover or conversation.state in (PERMANENTLY_LOCKED_STATES | {"RESOLVED_RESCHEDULED", "ESCALATED_HUMAN"}):
        return {"action": "skipped", "reason": "inactive_or_takeover", "state": conversation.state}
    key_hash = conversation.tms_api_key_hash or "default"
    shipment = db.get(Shipment, (key_hash, conversation.awb)) or conversation.shipment
    assert shipment is not None
    brand = resolve_brand_config(db, shipment.brand_name)

    if int(conversation.reminder_count or 0) == 0 and not force_escalate:
        msg = finalize_reply(render_reminder(conversation.language, brand.name, shipment.cod_amount), language=conversation.language, script=conversation.script, brand_name=brand.name, cod_amount=shipment.cod_amount, allowed_actions=brand.allowed_actions)
        conversation.reminder_count, conversation.last_message_at = 1, utcnow()
        _add_msg(db, conversation.id, "agent", mask_text(msg, shipment.pii_vault), msg, "clarify", conversation.language, conversation.script)
        db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=shipment.awb, conversation_id=conversation.id, event_type="REMINDER_SENT", actor="agent", metadata_masked={"reminder_count": 1, "language": conversation.language}))
        db.commit()
        db.refresh(conversation)
        return {"action": "reminded", "message": msg, "state": conversation.state, "reminder_count": 1}

    conversation.needs_human, conversation.state = True, "ESCALATED_HUMAN"
    db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=shipment.awb, conversation_id=conversation.id, event_type="ESCALATED_NO_REPLY", actor="system", metadata_masked={"reminder_count": int(conversation.reminder_count or 0), "voice_fallback_enabled": bool(brand.voice_fallback_enabled)}))
    db.commit()
    if brand.voice_fallback_enabled:
        await trigger_voice_fallback(db, conversation, shipment)
    db.refresh(conversation)
    return {"action": "escalated", "state": conversation.state, "needs_human": conversation.needs_human, "voice_fallback_status": conversation.voice_fallback_status}

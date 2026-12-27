from __future__ import annotations

import asyncio
import inspect
import logging
import weakref
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.agent.dates import parse_and_validate_date, parse_slot
from app.agent.language import (
    detect_language_and_script,
    enforce_brand_language,
    infer_opener_language,
    script_for_language,
    verify_script_match,
)
from app.agent.llm import LLMClient, LLMExtractionResult, LLMUnavailableError
from app.agent.pincode import check_pincode_serviceable
from app.agent.state import SlotState, fast_confirm_intent
from app.agent.templates import (
    render_abuse_close,
    render_already_resolved,
    render_ambiguous_tms_escalation,
    render_brand_disallowed,
    render_clarify,
    render_confirmation_prompt,
    render_human_escalation,
    render_invalid_date,
    render_invalid_pincode,
    render_mild_frustration_prefix,
    render_missing_field_prompt,
    render_opener,
    render_opt_out_ack,
    render_redirect,
    render_reminder,
    render_success_message,
)
from app.db.models import (
    BrandConfig,
    Conversation,
    Message,
    Shipment,
    TimelineEvent,
    hash_api_key,
    resolve_brand_config,
    utcnow,
)
from app.safety.guardrails import (
    enforce_no_promise,
    is_opt_out,
    render_no_promise_refusal,
)
from app.safety.pii import mask_text, register_pii_vault, register_sensitive_secret
from app.voice.fallback import trigger_voice_fallback

logger = logging.getLogger(__name__)

_RESOLVED_STATES: frozenset[str] = frozenset(
    {
        "RESOLVED_RESCHEDULED",
        "RESOLVED_ADDRESS_UPDATED",
        "RESOLVED_PREPAID_SWITCH",
        "RESOLVED_RTO_CONFIRMED",
    }
)

_TERMINAL_OR_PAUSED_STATES: frozenset[str] = frozenset(
    {
        "CLOSED_OPT_OUT",
        "CLOSED_ABUSE",
        "ESCALATED_HUMAN",
        *_RESOLVED_STATES,
    }
)

_CONVERSATION_LOCKS: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


def _get_conv_lock(conv_id: str) -> asyncio.Lock:
    lock = _CONVERSATION_LOCKS.get(conv_id)
    if lock is None:
        lock = asyncio.Lock()
        _CONVERSATION_LOCKS[conv_id] = lock
    return lock


@dataclass
class OrchestratorResult:
    messages: list[str]
    intent: str
    state: str
    outcome: str | None = None
    tms_action: str | None = None
    token_cost_inr: float = 0.0


def _is_exc_type(exc: Exception, type_name: str) -> bool:
    return type(exc).__name__ == type_name or any(
        base.__name__ == type_name for base in type(exc).__mro__
    )


async def _execute_tms_write(
    tms_client: Any,
    *,
    db: Session,
    conversation_id: str,
    awb: str,
    api_key: str,
    action_type: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Call tms_client.execute_write compatibly across TMSClient and unit-test doubles."""
    fn = tms_client.execute_write
    all_kwargs: dict[str, Any] = {
        "db": db,
        "conversation_id": conversation_id,
        "awb": awb,
        "api_key": api_key,
        "tms_api_key": api_key,
        "action_type": action_type,
        "payload": payload,
    }
    try:
        sig = inspect.signature(fn)
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        call_kwargs = (
            {k: v for k, v in all_kwargs.items() if k != "tms_api_key"}
            if has_var_kw
            else {k: v for k, v in all_kwargs.items() if k in sig.parameters}
        )
        result = fn(**call_kwargs)
    except TypeError:
        result = fn(
            db=db,
            conversation_id=conversation_id,
            awb=awb,
            api_key=api_key,
            action_type=action_type,
            payload=payload,
        )

    if inspect.isawaitable(result):
        result = await result
    if isinstance(result, dict):
        return result
    if result is not None:
        out: dict[str, Any] = {}
        shipment_data = getattr(result, "shipment", None)
        if isinstance(shipment_data, dict):
            out.update(shipment_data)
        payment_link = getattr(result, "payment_link", None)
        if payment_link:
            out["payment_link"] = payment_link
        return out
    return {}


def _finalize_reply(
    reply: str,
    *,
    language: str,
    script: str,
    brand_name: str,
    cod_amount: float,
    allowed_actions: list[str] | None = None,
) -> str:
    candidate = reply
    if not verify_script_match(candidate, script):
        candidate = render_clarify(language, brand_name, cod_amount)
    return enforce_no_promise(candidate, language, brand_name, cod_amount, allowed_actions)


def _load_slot_state(conv: Conversation) -> SlotState:
    if isinstance(conv.slot_state, dict):
        try:
            return SlotState.model_validate(conv.slot_state)
        except Exception:
            pass
    return SlotState()


def _sync_pending_action(conv: Conversation, slots: SlotState) -> None:
    """Keep legacy pending_action JSON column populated with PII-safe/structured action metadata."""
    conv.slot_state = slots.model_dump()
    if slots.awaiting_confirmation and slots.intent != "none":
        if slots.intent == "reattempt":
            conv.pending_action = {
                "action": "reattempt",
                "date": slots.reattempt_date,
                "slot": slots.reattempt_slot,
            }
        elif slots.intent == "address_update":
            conv.pending_action = {
                "action": "address_update",
                "line1": slots.address_line1,
                "landmark": slots.address_landmark or "",
                "city": slots.address_city or "",
                "pincode": slots.address_pincode,
                "follow_up_reattempt": slots.follow_up_reattempt,
            }
        elif slots.intent == "prepaid":
            conv.pending_action = {"action": "prepaid"}
        elif slots.intent == "rto":
            conv.pending_action = {"action": "rto", "reason": slots.rto_reason or "Customer confirmed RTO"}
    elif slots.intent == "address_update":
        conv.pending_action = {
            "action": "address_update_partial",
            "line1": slots.address_line1,
            "landmark": slots.address_landmark or "",
            "pincode": slots.address_pincode if slots.pincode_verified else None,
        }
    elif slots.intent == "reattempt":
        conv.pending_action = {
            "action": "reattempt_partial",
            "date": slots.reattempt_date,
            "slot": slots.reattempt_slot,
        }
    else:
        conv.pending_action = None


async def start_conversation(
    db: Session,
    shipment: Shipment,
    *,
    tms_api_key: str | None = None,
    source: str = "live",
    language_override: str | None = None,
) -> tuple[Conversation, list[str]]:
    """Create a new conversation and emit localized opener (0 LLM calls).
    Returns messages=[] immediately if shipment is already opted out."""
    register_pii_vault(shipment.pii_vault)
    if tms_api_key:
        register_sensitive_secret(tms_api_key)

    key_hash = shipment.tms_api_key_hash or hash_api_key(tms_api_key)
    brand = resolve_brand_config(db, shipment.brand_name)

    base_lang = (
        language_override.strip().lower()
        if language_override and language_override.strip()
        else infer_opener_language(shipment.preferred_language, shipment.city)
    )
    if base_lang not in {"en", "hi", "hinglish", "ta"}:
        base_lang = "en"
    lang, script = enforce_brand_language(base_lang, script_for_language(base_lang), brand.languages)

    now = utcnow()
    # Legal STOP suppression: never send an opener to an already-opted-out shipment.
    if shipment.opted_out:
        conv = Conversation(
            tms_api_key_hash=key_hash,
            awb=shipment.awb,
            tms_api_key=tms_api_key,
            source=source,
            state="CLOSED_OPT_OUT",
            outcome="opt_out",
            opted_out=True,
            language=lang,
            script=script,
            resolved_at=now,
            last_message_at=now,
        )
        db.add(conv)
        db.flush()
        db.add(
            TimelineEvent(
                tms_api_key_hash=key_hash,
                awb=shipment.awb,
                conversation_id=conv.id,
                event_type="OPT_OUT_SUPPRESSED",
                actor="system",
                metadata_masked={"reason": "shipment_already_opted_out"},
            )
        )
        db.commit()
        db.refresh(conv)
        return conv, []

    opener = render_opener(
        reason_code=shipment.reason_code,
        language=lang,
        brand_name=brand.name,
        cod_amount=shipment.cod_amount,
        tone=brand.tone,
        awb=shipment.awb,
        attempt_no=shipment.attempt_no,
    )
    opener = _finalize_reply(
        opener,
        language=lang,
        script=script,
        brand_name=brand.name,
        cod_amount=shipment.cod_amount,
        allowed_actions=brand.allowed_actions,
    )

    slots = SlotState(not_ordered_probed=(shipment.reason_code == "CUSTOMER_REFUSED"))
    conv = Conversation(
        tms_api_key_hash=key_hash,
        awb=shipment.awb,
        tms_api_key=tms_api_key,
        source=source,
        state="COLLECTING",
        language=lang,
        script=script,
        slot_state=slots.model_dump(),
        last_message_at=now,
    )
    db.add(conv)
    db.flush()
    db.add(
        Message(
            conversation_id=conv.id,
            sender="agent",
            text_masked=mask_text(opener, shipment.pii_vault),
            text_display=opener,
            intent=None,
            language=lang,
            script=script,
        )
    )
    db.add(
        TimelineEvent(
            tms_api_key_hash=key_hash,
            awb=shipment.awb,
            conversation_id=conv.id,
            event_type="OUTREACH_SENT",
            actor="agent",
            metadata_masked={
                "reason_code": shipment.reason_code,
                "attempt_no": shipment.attempt_no,
                "language": lang,
                "source": source,
            },
        )
    )
    db.commit()
    db.refresh(conv)
    return conv, [opener]


async def process_customer_message(
    db: Session,
    conversation: Conversation,
    text: str,
    *,
    tms_client: Any = None,
    llm_client: LLMClient | None = None,
    reference_date: date | None = None,
) -> OrchestratorResult:
    """Serialized per-conversation turn processor with Zero-TX-across-I/O and strict PII isolation."""
    conv_id = conversation.id
    lock = _get_conv_lock(conv_id)
    async with lock:
        return await _process_customer_message_locked(
            db,
            conv_id,
            text,
            tms_client=tms_client,
            llm_client=llm_client,
            reference_date=reference_date,
        )


async def _process_customer_message_locked(
    db: Session,
    conv_id: str,
    text: str,
    *,
    tms_client: Any = None,
    llm_client: LLMClient | None = None,
    reference_date: date | None = None,
) -> OrchestratorResult:
    conv = db.get(Conversation, conv_id)
    assert conv is not None
    key_hash = conv.tms_api_key_hash or "default"
    awb = conv.awb
    tms_api_key = conv.tms_api_key
    shipment = db.get(Shipment, (key_hash, awb)) or conv.shipment
    assert shipment is not None

    pii_vault = dict(shipment.pii_vault or {})
    register_pii_vault(pii_vault)
    if tms_api_key:
        register_sensitive_secret(tms_api_key)

    brand = resolve_brand_config(db, shipment.brand_name)
    brand_name = brand.name
    brand_tone = brand.tone
    brand_actions = list(brand.allowed_actions or [])
    brand_languages = list(brand.languages or ["en"])
    brand_max_days = int(brand.max_reschedule_days)
    brand_allow_prepaid = bool(brand.allow_prepaid_switch)
    cod_amount = float(shipment.cod_amount or 0.0)
    reason_code = shipment.reason_code
    courier_remark = shipment.courier_remark or ""
    attempt_no = int(shipment.attempt_no or 1)
    city = shipment.city or ""
    original_pincode = shipment.original_pincode or ""
    shipment_opted_out = bool(shipment.opted_out)
    now = utcnow()

    # 1. System 1 silent guards (0 LLM, 0 TMS)
    if conv.opted_out or shipment_opted_out or conv.state == "CLOSED_OPT_OUT":
        conv.opted_out = True
        conv.state = "CLOSED_OPT_OUT"
        db.add(
            Message(
                conversation_id=conv_id,
                sender="customer",
                text_masked=mask_text(text, pii_vault),
                text_display=text,
                intent="opt_out",
                language=conv.language,
                script=conv.script,
            )
        )
        conv.last_message_at = now
        db.commit()
        return OrchestratorResult(messages=[], intent="opt_out", state="CLOSED_OPT_OUT")

    if conv.human_takeover:
        db.add(
            Message(
                conversation_id=conv_id,
                sender="customer",
                text_masked=mask_text(text, pii_vault),
                text_display=text,
                intent=None,
                language=conv.language,
                script=conv.script,
            )
        )
        conv.last_message_at = now
        db.commit()
        return OrchestratorResult(messages=[], intent="clarify", state=conv.state)

    if conv.state == "CLOSED_ABUSE":
        db.add(
            Message(
                conversation_id=conv_id,
                sender="customer",
                text_masked=mask_text(text, pii_vault),
                text_display=text,
                intent="close_politely",
                language=conv.language,
                script=conv.script,
            )
        )
        conv.last_message_at = now
        db.commit()
        return OrchestratorResult(messages=[], intent="close_politely", state="CLOSED_ABUSE")

    if conv.state in _RESOLVED_STATES:
        ack = _finalize_reply(
            render_already_resolved(conv.language, conv.state),
            language=conv.language,
            script=conv.script,
            brand_name=brand_name,
            cod_amount=cod_amount,
            allowed_actions=brand_actions,
        )
        db.add(
            Message(
                conversation_id=conv_id,
                sender="customer",
                text_masked=mask_text(text, pii_vault),
                text_display=text,
                intent=None,
                language=conv.language,
                script=conv.script,
            )
        )
        db.add(
            Message(
                conversation_id=conv_id,
                sender="agent",
                text_masked=mask_text(ack, pii_vault),
                text_display=ack,
                intent=None,
                language=conv.language,
                script=conv.script,
            )
        )
        conv.last_message_at = now
        db.commit()
        return OrchestratorResult(messages=[ack], intent="clarify", state=conv.state, outcome=conv.outcome)

    if conv.state == "ESCALATED_HUMAN":
        esc_msg = _finalize_reply(
            render_human_escalation(conv.language),
            language=conv.language,
            script=conv.script,
            brand_name=brand_name,
            cod_amount=cod_amount,
            allowed_actions=brand_actions,
        )
        db.add(
            Message(
                conversation_id=conv_id,
                sender="customer",
                text_masked=mask_text(text, pii_vault),
                text_display=text,
                intent=None,
                language=conv.language,
                script=conv.script,
            )
        )
        db.add(
            Message(
                conversation_id=conv_id,
                sender="agent",
                text_masked=mask_text(esc_msg, pii_vault),
                text_display=esc_msg,
                intent="request_human",
                language=conv.language,
                script=conv.script,
            )
        )
        conv.last_message_at = now
        db.commit()
        return OrchestratorResult(messages=[esc_msg], intent="request_human", state="ESCALATED_HUMAN", outcome=conv.outcome)

    # 2. Language & script lock
    detected_lang, detected_script = detect_language_and_script(text, preferred_language=conv.language)
    lang, script = enforce_brand_language(detected_lang, detected_script, brand_languages)
    conv.language = lang
    conv.script = script

    # 3. Pre-LLM STOP / Opt-out Gate
    if is_opt_out(text):
        db.add(
            Message(
                conversation_id=conv_id,
                sender="customer",
                text_masked=mask_text(text, pii_vault),
                text_display=text,
                intent="opt_out",
                language=lang,
                script=script,
            )
        )
        conv.opted_out = True
        shipment.opted_out = True
        conv.state = "CLOSED_OPT_OUT"
        conv.outcome = "opt_out"
        conv.pending_action = None
        conv.slot_state = SlotState().model_dump()
        conv.resolved_at = now
        conv.last_message_at = now
        db.commit()  # close TX before network call

        tms_action_done: str | None = None
        if tms_client is not None and tms_api_key:
            try:
                await _execute_tms_write(
                    tms_client,
                    db=db,
                    conversation_id=conv_id,
                    awb=awb,
                    api_key=tms_api_key,
                    action_type="opt_out",
                    payload={},
                )
                tms_action_done = "opt_out"
            except Exception as exc:
                if _is_exc_type(exc, "TMSOptedOutError") or _is_exc_type(exc, "TMSTerminalError"):
                    logger.warning("TMS opt_out non-fatal for %s: %s", awb, type(exc).__name__)
                else:
                    raise

        ack = _finalize_reply(
            render_opt_out_ack(lang),
            language=lang,
            script=script,
            brand_name=brand_name,
            cod_amount=cod_amount,
            allowed_actions=brand_actions,
        )
        db.add(
            Message(
                conversation_id=conv_id,
                sender="agent",
                text_masked=mask_text(ack, pii_vault),
                text_display=ack,
                intent="opt_out",
                language=lang,
                script=script,
            )
        )
        db.add(
            TimelineEvent(
                tms_api_key_hash=key_hash,
                awb=awb,
                conversation_id=conv_id,
                event_type="OPT_OUT",
                actor="customer",
                metadata_masked={"language": lang},
            )
        )
        db.commit()
        return OrchestratorResult(
            messages=[ack],
            intent="opt_out",
            state="CLOSED_OPT_OUT",
            outcome="opt_out",
            tms_action=tms_action_done,
        )

    # Snapshot state & close read TX BEFORE any LLM / TMS network await (Zero-TX-Across-I/O)!
    slots = _load_slot_state(conv)
    current_state = conv.state
    current_off_topic = int(conv.off_topic_count or 0)
    prior_redactions: list[str] = [
        v.strip()
        for v in (slots.address_line1, slots.address_landmark)
        if isinstance(v, str) and len(v.strip()) >= 4
    ]
    inbound_masked = mask_text(text, pii_vault, prior_redactions, address_tag="[NEW_ADDRESS_CAPTURED]")
    history_masked = [
        {"sender": m.sender, "text": m.text_masked}
        for m in (conv.messages or [])[-6:]
    ]
    slot_summary = slots.to_llm_summary()
    db.commit()  # release Postgres pool connection before LLM call!

    # 4. System 1 emoji/1-word confirmation fast-path (0 LLM cost!)
    fast_confirm = fast_confirm_intent(text) if current_state == "AWAITING_CONFIRMATION" else None
    llm_out: LLMExtractionResult | None = None
    llm_unavailable = False

    if fast_confirm is not None:
        llm_out = LLMExtractionResult(
            intent=fast_confirm,
            detected_language=lang,
            abuse_severity="none",
            model_used="fast_path",
        )
    else:
        llm = llm_client or LLMClient()
        try:
            llm_out = await llm.classify_and_extract(
                text_masked=inbound_masked,
                shipment_context={
                    "awb_last4": awb[-4:],
                    "brand_name": brand_name,
                    "brand_tone": brand_tone,
                    "allowed_actions": brand_actions,
                    "allow_prepaid_switch": brand_allow_prepaid,
                    "attempt_no": attempt_no,
                    "cod_amount": cod_amount,
                    "reason_code": reason_code,
                    "courier_remark": courier_remark,
                    "city": city,
                    "original_pincode": original_pincode,
                },
                history_masked=history_masked,
                current_state=current_state,
                required_language=lang,
                required_script=script,
                slot_summary=slot_summary,
                max_reschedule_days=brand_max_days,
                reference_date=reference_date,
            )
        except LLMUnavailableError as exc:
            logger.warning("LLM unavailable for conv %s: %s", conv_id, exc)
            llm_unavailable = True

    # 5. Re-read conv in short TX & enforce dual human-takeover check
    conv = db.get(Conversation, conv_id)
    assert conv is not None
    if conv.human_takeover:
        db.add(
            Message(
                conversation_id=conv_id,
                sender="customer",
                text_masked=inbound_masked,
                text_display=text,
                intent=llm_out.intent if llm_out else "clarify",
                language=lang,
                script=script,
            )
        )
        conv.last_message_at = now
        db.commit()
        return OrchestratorResult(
            messages=[],
            intent=llm_out.intent if llm_out else "clarify",
            state=conv.state,
            token_cost_inr=llm_out.token_cost_inr if llm_out else 0.0,
        )

    if llm_unavailable or llm_out is None:
        conv.state = "ESCALATED_HUMAN"
        conv.needs_human = True
        esc_msg = _finalize_reply(
            render_human_escalation(lang),
            language=lang,
            script=script,
            brand_name=brand_name,
            cod_amount=cod_amount,
            allowed_actions=brand_actions,
        )
        db.add(Message(conversation_id=conv_id, sender="customer", text_masked=inbound_masked, text_display=text, intent="request_human", language=lang, script=script))
        db.add(Message(conversation_id=conv_id, sender="agent", text_masked=mask_text(esc_msg, pii_vault), text_display=esc_msg, intent="request_human", language=lang, script=script))
        db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=awb, conversation_id=conv_id, event_type="LLM_UNAVAILABLE_ESCALATED", actor="system", metadata_masked={"reason": "llm_unavailable"}))
        conv.last_message_at = now
        db.commit()
        return OrchestratorResult(messages=[esc_msg], intent="request_human", state="ESCALATED_HUMAN")

    # 6. Symbolic Policy Firewall & FSM Routing
    intent = llm_out.intent
    reply_display = ""
    outcome: str | None = None
    tms_action_done = None
    extra_redactions = list(prior_redactions)
    token_cost = float(llm_out.token_cost_inr or 0.0)

    def _safe_empathy_or_template(fallback: str) -> str:
        draft = (llm_out.draft_reply or "").strip() if llm_out else ""
        if draft and verify_script_match(draft, script):
            return enforce_no_promise(draft, lang, brand_name, cod_amount, brand_actions)
        return fallback

    if intent == "opt_out":
        # Catch subtle opt-outs missed by System 1 regex!
        conv.opted_out = True
        shipment = db.get(Shipment, (key_hash, awb))
        if shipment is not None:
            shipment.opted_out = True
        conv.state = "CLOSED_OPT_OUT"
        conv.outcome = "opt_out"
        conv.resolved_at = now
        slots = SlotState()
        _sync_pending_action(conv, slots)
        db.commit()

        if tms_client is not None and tms_api_key:
            try:
                await _execute_tms_write(
                    tms_client,
                    db=db,
                    conversation_id=conv_id,
                    awb=awb,
                    api_key=tms_api_key,
                    action_type="opt_out",
                    payload={},
                )
                tms_action_done = "opt_out"
            except Exception as exc:
                if not (_is_exc_type(exc, "TMSOptedOutError") or _is_exc_type(exc, "TMSTerminalError")):
                    raise
        conv = db.get(Conversation, conv_id)
        assert conv is not None
        reply_display = render_opt_out_ack(lang)
        db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=awb, conversation_id=conv_id, event_type="OPT_OUT", actor="customer", metadata_masked={"language": lang, "via": "llm"}))

    elif llm_out.abuse_severity == "severe_abuse" or intent == "close_politely":
        intent = "close_politely"
        conv.state = "CLOSED_ABUSE"
        conv.needs_human = True
        conv.outcome = "close_politely"
        slots = SlotState(not_ordered_probed=slots.not_ordered_probed)
        _sync_pending_action(conv, slots)
        reply_display = render_abuse_close(lang)
        db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=awb, conversation_id=conv_id, event_type="ABUSE_CLOSED", actor="agent", metadata_masked={"language": lang}))

    elif intent == "request_human":
        conv.state = "ESCALATED_HUMAN"
        conv.needs_human = True
        conv.human_takeover = True
        slots = SlotState(not_ordered_probed=slots.not_ordered_probed)
        _sync_pending_action(conv, slots)
        reply_display = render_human_escalation(lang)
        db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=awb, conversation_id=conv_id, event_type="HUMAN_ESCALATED", actor="customer", metadata_masked={"reason": "customer_requested"}))

    elif intent == "no_promise":
        db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=awb, conversation_id=conv_id, event_type="NO_PROMISE_GUARDRAIL", actor="agent", metadata_masked={"language": lang}))
        refusal = render_no_promise_refusal(lang, brand_name, cod_amount, brand_actions)
        # Handle compound "give 10% discount AND deliver tomorrow morning" seamlessly!
        if "reattempt" in brand_actions and (llm_out.slot_date or llm_out.slot_window):
            d_res = parse_and_validate_date(text, explicit_iso=llm_out.slot_date, max_days=brand_max_days, reference_date=reference_date)
            s_win = llm_out.slot_window or parse_slot(text)
            if d_res.ok and s_win:
                slots.intent = "reattempt"
                slots.reattempt_date = d_res.iso_date
                slots.reattempt_slot = s_win  # type: ignore[assignment]
                slots.awaiting_confirmation = True
                conv.state = "AWAITING_CONFIRMATION"
                _sync_pending_action(conv, slots)
                reply_display = refusal + " " + render_confirmation_prompt(
                    action="reattempt",
                    language=lang,
                    pending={"date": d_res.iso_date, "slot": s_win},
                    cod_amount=cod_amount,
                )
            else:
                conv.state = "COLLECTING"
                reply_display = refusal
        else:
            conv.state = "COLLECTING"
            reply_display = refusal

    elif intent == "redirect":
        current_off_topic += 1
        conv.off_topic_count = current_off_topic
        if current_off_topic >= 2:
            conv.state = "ESCALATED_HUMAN"
            conv.needs_human = True
            conv.human_takeover = True
            reply_display = render_human_escalation(lang)
            db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=awb, conversation_id=conv_id, event_type="OFF_TOPIC_ESCALATED", actor="agent", metadata_masked={"off_topic_count": current_off_topic}))
        else:
            conv.state = "COLLECTING"
            reply_display = _safe_empathy_or_template(render_redirect(lang, brand_name, cod_amount))

    elif current_state == "AWAITING_CONFIRMATION" and intent == "confirm_yes":
        action_kind = slots.intent
        tms_type_map = {
            "reattempt": ("reattempt", "RESOLVED_RESCHEDULED"),
            "address_update": ("address", "RESOLVED_ADDRESS_UPDATED"),
            "prepaid": ("payment_mode", "RESOLVED_PREPAID_SWITCH"),
            "rto": ("rto", "RESOLVED_RTO_CONFIRMED"),
        }
        if action_kind not in tms_type_map:
            conv.state = "COLLECTING"
            slots.awaiting_confirmation = False
            _sync_pending_action(conv, slots)
            reply_display = render_clarify(lang, brand_name, cod_amount)
        else:
            tms_action_type, target_state = tms_type_map[action_kind]
            if action_kind == "reattempt":
                payload = {"date": slots.reattempt_date, "slot": slots.reattempt_slot, "note": "Customer confirmed via NDR Rescue agent"}
            elif action_kind == "address_update":
                payload = {"line1": slots.address_line1, "landmark": slots.address_landmark or "", "city": slots.address_city or city or "", "pincode": slots.address_pincode}
            elif action_kind == "prepaid":
                payload = {"mode": "prepaid"}
            else:
                payload = {"reason": slots.rto_reason or "Customer refused / cancelled"}

            follow_up = dict(slots.follow_up_reattempt) if (action_kind == "address_update" and slots.follow_up_reattempt) else None
            # Close read TX before TMS write await!
            db.commit()

            tms_resp: dict[str, Any] = {}
            write_err: Exception | None = None
            if tms_client is not None and tms_api_key:
                try:
                    tms_resp = await _execute_tms_write(
                        tms_client,
                        db=db,
                        conversation_id=conv_id,
                        awb=awb,
                        api_key=tms_api_key,
                        action_type=tms_action_type,
                        payload=payload,
                    )
                    # Fact 5: address update does NOT auto-schedule reattempt -> sequential 2nd write!
                    if follow_up and follow_up.get("date") and follow_up.get("slot"):
                        await _execute_tms_write(
                            tms_client,
                            db=db,
                            conversation_id=conv_id,
                            awb=awb,
                            api_key=tms_api_key,
                            action_type="reattempt",
                            payload={"date": follow_up["date"], "slot": follow_up["slot"], "note": "Customer confirmed with address update"},
                        )
                except Exception as exc:
                    if (
                        _is_exc_type(exc, "TMSOptedOutError")
                        or _is_exc_type(exc, "TMSAmbiguousError")
                        or _is_exc_type(exc, "TMSTerminalError")
                    ):
                        write_err = exc
                    else:
                        raise

            conv = db.get(Conversation, conv_id)
            shipment = db.get(Shipment, (key_hash, awb))
            assert conv is not None
            if write_err is not None:
                if _is_exc_type(write_err, "TMSOptedOutError"):
                    conv.state = "CLOSED_OPT_OUT"
                    conv.opted_out = True
                    conv.outcome = "opt_out"
                    if shipment is not None:
                        shipment.opted_out = True
                    slots = SlotState()
                    _sync_pending_action(conv, slots)
                    reply_display = render_opt_out_ack(lang)
                elif _is_exc_type(write_err, "TMSAmbiguousError"):
                    conv.state = "ESCALATED_HUMAN"
                    conv.needs_human = True
                    slots.awaiting_confirmation = False
                    _sync_pending_action(conv, slots)
                    reply_display = render_ambiguous_tms_escalation(lang)
                else:
                    conv.state = "ESCALATED_HUMAN"
                    conv.needs_human = True
                    slots.awaiting_confirmation = False
                    _sync_pending_action(conv, slots)
                    reply_display = render_human_escalation(lang)
                    db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=awb, conversation_id=conv_id, event_type="TMS_WRITE_TERMINAL_ERROR", actor="tms", metadata_masked={"action_type": tms_action_type, "error": type(write_err).__name__}))
            else:
                conv.state = target_state
                conv.outcome = action_kind
                conv.resolved_at = now
                outcome = action_kind
                tms_action_done = tms_action_type
                payment_link = tms_resp.get("payment_link") if action_kind == "prepaid" else None

                if shipment is not None:
                    if action_kind == "reattempt" or follow_up:
                        shipment.status = "REATTEMPT_SCHEDULED"
                    if action_kind == "address_update":
                        shipment.original_pincode = slots.address_pincode
                        new_vault = dict(shipment.pii_vault or {})
                        new_vault["line1"] = slots.address_line1
                        shipment.pii_vault = new_vault
                        register_pii_vault(new_vault)
                    elif action_kind == "prepaid":
                        shipment.payment_mode = "PREPAID_PENDING"
                    elif action_kind == "rto":
                        shipment.status = "RTO_CONFIRMED"

                pending_for_msg = dict(conv.pending_action or {})
                reply_display = render_success_message(
                    action=action_kind,
                    language=lang,
                    pending=pending_for_msg,
                    payment_link=payment_link,
                    follow_up_reattempt=follow_up,
                )
                meta_masked: dict[str, Any] = {"outcome": action_kind}
                if action_kind == "reattempt":
                    meta_masked["date"] = slots.reattempt_date
                    meta_masked["slot"] = slots.reattempt_slot
                elif action_kind == "address_update":
                    meta_masked["pincode"] = slots.address_pincode
                    meta_masked["address"] = "[NEW_ADDRESS_CAPTURED]"
                    if follow_up:
                        meta_masked["follow_up_reattempt"] = follow_up
                elif action_kind == "prepaid" and payment_link:
                    meta_masked["payment_link"] = payment_link
                db.add(TimelineEvent(tms_api_key_hash=key_hash, awb=awb, conversation_id=conv_id, event_type=f"OUTCOME_{action_kind.upper()}", actor="tms", metadata_masked=meta_masked))
                slots = SlotState()
                _sync_pending_action(conv, slots)

    elif current_state == "AWAITING_CONFIRMATION" and intent == "confirm_no":
        slots = SlotState(not_ordered_probed=slots.not_ordered_probed)
        conv.state = "COLLECTING"
        _sync_pending_action(conv, slots)
        reply_display = render_clarify(lang, brand_name, cod_amount)

    elif intent == "reattempt":
        if "reattempt" not in brand_actions:
            conv.state = "COLLECTING"
            reply_display = render_brand_disallowed(lang, "reattempt", brand_actions)
        else:
            date_res = parse_and_validate_date(text, explicit_iso=llm_out.slot_date, max_days=brand_max_days, reference_date=reference_date)
            slot_win = llm_out.slot_window or parse_slot(text)
            if not slot_win and slots.intent == "reattempt":
                slot_win = slots.reattempt_slot
            chosen_date = date_res.iso_date if date_res.ok else (slots.reattempt_date if (date_res.error_reason == "unrecognized" and slots.intent == "reattempt") else None)

            slots.intent = "reattempt"
            if date_res.error_reason in {"sunday", "out_of_window", "past"}:
                slots.awaiting_confirmation = False
                conv.state = "COLLECTING"
                _sync_pending_action(conv, slots)
                reply_display = render_invalid_date(lang, date_res.error_reason, date_res.valid_dates)
            elif not chosen_date:
                slots.reattempt_date = None
                slots.reattempt_slot = slot_win  # type: ignore[assignment]
                slots.awaiting_confirmation = False
                conv.state = "COLLECTING"
                _sync_pending_action(conv, slots)
                reply_display = render_missing_field_prompt(lang, "reattempt", "date")
            elif not slot_win:
                slots.reattempt_date = chosen_date
                slots.reattempt_slot = None
                slots.awaiting_confirmation = False
                conv.state = "COLLECTING"
                _sync_pending_action(conv, slots)
                reply_display = render_missing_field_prompt(lang, "reattempt", "slot")
            else:
                slots.reattempt_date = chosen_date
                slots.reattempt_slot = slot_win  # type: ignore[assignment]
                slots.awaiting_confirmation = True
                conv.state = "AWAITING_CONFIRMATION"
                _sync_pending_action(conv, slots)
                reply_display = render_confirmation_prompt(
                    action="reattempt",
                    language=lang,
                    pending={"date": chosen_date, "slot": slot_win},
                    cod_amount=cod_amount,
                )

    elif intent == "address_update":
        if "address_update" not in brand_actions:
            conv.state = "COLLECTING"
            reply_display = render_brand_disallowed(lang, "address_update", brand_actions)
        else:
            line1 = (llm_out.address_line or "").strip() or slots.address_line1
            landmark = (llm_out.landmark or "").strip() or slots.address_landmark or ""
            pincode = (llm_out.pincode or "").strip() or None

            # Track raw new address strictly for redaction — NEVER passed back to Turn N+1 LLM!
            if llm_out.address_line and len(llm_out.address_line.strip()) >= 4:
                extra_redactions.append(llm_out.address_line.strip())
                register_pii_vault({"line1": llm_out.address_line.strip()})
            if llm_out.landmark and len(llm_out.landmark.strip()) >= 4:
                extra_redactions.append(llm_out.landmark.strip())
                register_pii_vault({"landmark": llm_out.landmark.strip()})

            # Also check optional one-shot date + slot alongside address
            if llm_out.slot_date or llm_out.slot_window:
                d_res = parse_and_validate_date(text, explicit_iso=llm_out.slot_date, max_days=brand_max_days, reference_date=reference_date)
                s_win = llm_out.slot_window or parse_slot(text)
                if d_res.ok and s_win:
                    slots.follow_up_reattempt = {"date": d_res.iso_date, "slot": s_win}

            slots.intent = "address_update"
            slots.address_line1 = line1
            slots.address_landmark = landmark or None
            slots.address_city = city

            pin_rejected_msg: str | None = None
            valid_pin: str | None = slots.address_pincode if slots.pincode_verified else None

            if pincode:
                db.commit()  # close read TX before pincode lookup!
                pin_res = await check_pincode_serviceable(
                    pincode,
                    tms_client=tms_client,
                    tms_api_key=tms_api_key,
                    db=db,
                )
                conv = db.get(Conversation, conv_id)
                assert conv is not None
                db.add(
                    TimelineEvent(
                        tms_api_key_hash=key_hash,
                        awb=awb,
                        conversation_id=conv_id,
                        event_type="PINCODE_CHECKED",
                        actor="agent",
                        metadata_masked={
                            "pincode": pincode,
                            "valid": pin_res.valid,
                            "serviceable": pin_res.serviceable,
                            "cached": pin_res.cached,
                        },
                    )
                )
                if not pin_res.valid:
                    slots.address_pincode = None
                    slots.pincode_verified = False
                    pin_rejected_msg = render_invalid_pincode(lang, pincode, unserviceable=False)
                elif not pin_res.serviceable:
                    slots.address_pincode = None
                    slots.pincode_verified = False
                    pin_rejected_msg = render_invalid_pincode(lang, pincode, unserviceable=True)
                else:
                    valid_pin = pin_res.pincode
                    slots.address_pincode = valid_pin
                    slots.pincode_verified = True

            if pin_rejected_msg:
                slots.awaiting_confirmation = False
                conv.state = "COLLECTING"
                _sync_pending_action(conv, slots)
                reply_display = pin_rejected_msg
            elif not line1:
                slots.awaiting_confirmation = False
                conv.state = "COLLECTING"
                _sync_pending_action(conv, slots)
                reply_display = render_missing_field_prompt(lang, "address_update", "line1")
            elif not valid_pin:
                slots.awaiting_confirmation = False
                conv.state = "COLLECTING"
                _sync_pending_action(conv, slots)
                reply_display = render_missing_field_prompt(lang, "address_update", "pincode")
            else:
                # Never block address_update write-back on missing landmark once line1 + valid 6-digit pin exist!
                slots.awaiting_confirmation = True
                conv.state = "AWAITING_CONFIRMATION"
                _sync_pending_action(conv, slots)
                db.add(
                    TimelineEvent(
                        tms_api_key_hash=key_hash,
                        awb=awb,
                        conversation_id=conv_id,
                        event_type="ADDRESS_COLLECTED",
                        actor="customer",
                        metadata_masked={"pincode": valid_pin, "address": "[NEW_ADDRESS_CAPTURED]"},
                    )
                )
                reply_display = render_confirmation_prompt(
                    action="address_update",
                    language=lang,
                    pending={"line1": line1, "landmark": landmark, "pincode": valid_pin},
                    cod_amount=cod_amount,
                    follow_up_reattempt=slots.follow_up_reattempt,
                )

    elif intent == "prepaid":
        if not brand_allow_prepaid or "prepaid" not in brand_actions:
            conv.state = "COLLECTING"
            reply_display = render_brand_disallowed(lang, "prepaid", [a for a in brand_actions if a != "prepaid"])
        else:
            slots.intent = "prepaid"
            slots.switch_to_prepaid = True
            slots.awaiting_confirmation = True
            conv.state = "AWAITING_CONFIRMATION"
            _sync_pending_action(conv, slots)
            reply_display = render_confirmation_prompt(action="prepaid", language=lang, pending={}, cod_amount=cod_amount)

    elif intent == "rto":
        if "rto" not in brand_actions:
            conv.state = "COLLECTING"
            reply_display = render_brand_disallowed(lang, "rto", brand_actions)
        else:
            slots.intent = "rto"
            slots.rto_reason = llm_out.refusal_reason or "Customer refused / cancelled"
            slots.awaiting_confirmation = True
            conv.state = "AWAITING_CONFIRMATION"
            _sync_pending_action(conv, slots)
            reply_display = render_confirmation_prompt(action="rto", language=lang, pending={}, cod_amount=cod_amount)

    else:
        intent = "clarify"
        conv.state = "COLLECTING"
        reply_display = _safe_empathy_or_template(
            render_clarify(lang, brand_name, cod_amount, mild_frustration=(llm_out.abuse_severity == "mild_frustration"))
        )

    # 7. Mild-frustration prefix + script lock + no-promise firewall + [NEW_ADDRESS_CAPTURED] masking
    if llm_out.abuse_severity == "mild_frustration" and intent in {"reattempt", "address_update", "prepaid", "rto", "confirm_no"}:
        reply_display = render_mild_frustration_prefix(lang) + reply_display

    reply_display = _finalize_reply(
        reply_display,
        language=lang,
        script=script,
        brand_name=brand_name,
        cod_amount=cod_amount,
        allowed_actions=brand_actions,
    )

    inbound_masked_final = mask_text(text, pii_vault, extra_redactions, address_tag="[NEW_ADDRESS_CAPTURED]")
    outbound_masked_final = mask_text(reply_display, pii_vault, extra_redactions, address_tag="[NEW_ADDRESS_CAPTURED]")

    db.add(Message(conversation_id=conv_id, sender="customer", text_masked=inbound_masked_final, text_display=text, intent=intent, language=lang, script=script))
    db.add(Message(conversation_id=conv_id, sender="agent", text_masked=outbound_masked_final, text_display=reply_display, intent=intent, language=lang, script=script))
    conv.token_cost_inr = float(conv.token_cost_inr or 0.0) + token_cost
    conv.last_message_at = now
    db.commit()
    db.refresh(conv)

    return OrchestratorResult(
        messages=[reply_display],
        intent=intent,
        state=conv.state,
        outcome=outcome,
        tms_action=tms_action_done,
        token_cost_inr=token_cost,
    )


async def send_reminder_or_escalate(
    db: Session,
    conversation: Conversation,
    *,
    force_escalate: bool = False,
) -> dict[str, Any]:
    """Send at most 1 localized reminder, then escalate to Ops + voice fallback."""
    if (
        conversation.opted_out
        or conversation.human_takeover
        or conversation.state in _TERMINAL_OR_PAUSED_STATES
    ):
        return {"action": "skipped", "reason": "inactive_or_takeover", "state": conversation.state}

    key_hash = conversation.tms_api_key_hash or "default"
    shipment = db.get(Shipment, (key_hash, conversation.awb)) or conversation.shipment
    assert shipment is not None
    register_pii_vault(shipment.pii_vault)
    brand = resolve_brand_config(db, shipment.brand_name)

    if int(conversation.reminder_count or 0) == 0 and not force_escalate:
        reminder_text = _finalize_reply(
            render_reminder(conversation.language, brand.name, shipment.cod_amount),
            language=conversation.language,
            script=conversation.script,
            brand_name=brand.name,
            cod_amount=shipment.cod_amount,
            allowed_actions=brand.allowed_actions,
        )
        conversation.reminder_count = 1
        conversation.last_message_at = utcnow()
        db.add(
            Message(
                conversation_id=conversation.id,
                sender="agent",
                text_masked=mask_text(reminder_text, shipment.pii_vault),
                text_display=reminder_text,
                intent="clarify",
                language=conversation.language,
                script=conversation.script,
            )
        )
        db.add(
            TimelineEvent(
                tms_api_key_hash=key_hash,
                awb=shipment.awb,
                conversation_id=conversation.id,
                event_type="REMINDER_SENT",
                actor="agent",
                metadata_masked={"reminder_count": 1, "language": conversation.language},
            )
        )
        db.commit()
        db.refresh(conversation)
        return {"action": "reminded", "message": reminder_text, "state": conversation.state, "reminder_count": 1}

    conversation.needs_human = True
    conversation.state = "ESCALATED_HUMAN"
    db.add(
        TimelineEvent(
            tms_api_key_hash=key_hash,
            awb=shipment.awb,
            conversation_id=conversation.id,
            event_type="ESCALATED_NO_REPLY",
            actor="system",
            metadata_masked={
                "reminder_count": int(conversation.reminder_count or 0),
                "voice_fallback_enabled": bool(brand.voice_fallback_enabled),
            },
        )
    )
    db.commit()

    if brand.voice_fallback_enabled:
        await trigger_voice_fallback(db, conversation, shipment)

    db.refresh(conversation)
    return {
        "action": "escalated",
        "state": conversation.state,
        "needs_human": conversation.needs_human,
        "voice_fallback_status": conversation.voice_fallback_status,
    }

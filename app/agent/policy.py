"""Pure deterministic policy & FSM transition layer (zero DB imports, zero HTTP calls)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.agent.dates import parse_and_validate_date, parse_slot
from app.agent.fast_nlu import is_already_paid, is_no_landmark
from app.agent.language import verify_script_match
from app.agent.llm import LLMExtractionResult
from app.agent.pincode import PincodeCheckResult
from app.agent.state import SlotState
from app.agent.templates import (
    render_abuse_close,
    render_already_paid,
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
    render_opt_out_ack,
    render_redirect,
    render_success_message,
)
from app.safety.guardrails import enforce_no_promise, render_no_promise_refusal

PERMANENTLY_LOCKED_STATES: frozenset[str] = frozenset(
    {
        "CLOSED_OPT_OUT",
        "CLOSED_ABUSE",
        "RESOLVED_RTO_CONFIRMED",
        "RESOLVED_ADDRESS_UPDATED",
        "RESOLVED_PREPAID_SWITCH",
    }
)
REOPENABLE_STATES: frozenset[str] = frozenset({"RESOLVED_RESCHEDULED"})
_REOPEN_INTENTS: frozenset[str] = frozenset(
    {"reattempt", "address_update", "prepaid", "rto", "opt_out", "already_paid"}
)


@dataclass
class PolicyContext:
    current_state: str
    language: str
    script: str
    brand_name: str
    brand_actions: list[str]
    brand_max_days: int
    brand_allow_prepaid: bool
    cod_amount: float
    city: str
    off_topic_count: int
    slots: SlotState
    reference_date: date | None = None
    prior_redactions: list[str] = field(default_factory=list)


@dataclass
class TMSWriteSpec:
    action_type: str  # reattempt | address | payment_mode | rto | opt_out
    payload: dict[str, Any]
    target_state: str
    outcome: str
    pending_for_msg: dict[str, Any] = field(default_factory=dict)
    follow_up_reattempt: dict[str, str] | None = None
    update_pincode: str | None = None
    update_line1: str | None = None


@dataclass
class PolicyDecision:
    next_state: str
    slots: SlotState
    intent: str
    reply_display: str
    outcome: str | None = None
    needs_human: bool = False
    human_takeover: bool = False
    opted_out: bool = False
    off_topic_count: int = 0
    mark_resolved: bool = False
    tms_write: TMSWriteSpec | None = None
    timeline_events: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    extra_redactions: list[str] = field(default_factory=list)


def is_permanently_locked(state: str) -> bool:
    return state in PERMANENTLY_LOCKED_STATES


def finalize_reply(
    reply: str,
    *,
    language: str,
    script: str,
    brand_name: str,
    cod_amount: float,
    allowed_actions: list[str] | None = None,
) -> str:
    candidate = reply if verify_script_match(reply, script) else render_clarify(language, brand_name, cod_amount)
    return enforce_no_promise(candidate, language, brand_name, cod_amount, allowed_actions)


def sync_pending_action(slots: SlotState) -> dict[str, Any] | None:
    if slots.awaiting_confirmation and slots.intent != "none":
        if slots.intent == "reattempt":
            return {"action": "reattempt", "date": slots.reattempt_date, "slot": slots.reattempt_slot}
        if slots.intent == "address_update":
            return {
                "action": "address_update",
                "line1": slots.address_line1,
                "landmark": slots.address_landmark or "",
                "city": slots.address_city or "",
                "pincode": slots.address_pincode,
                "follow_up_reattempt": slots.follow_up_reattempt,
            }
        if slots.intent == "prepaid":
            return {"action": "prepaid"}
        if slots.intent == "rto":
            return {"action": "rto", "reason": slots.rto_reason or "Customer confirmed RTO"}
    if slots.intent == "address_update":
        return {
            "action": "address_update_partial",
            "line1": slots.address_line1,
            "landmark": slots.address_landmark or "",
            "pincode": slots.address_pincode if slots.pincode_verified else None,
        }
    if slots.intent == "reattempt":
        return {"action": "reattempt_partial", "date": slots.reattempt_date, "slot": slots.reattempt_slot}
    return None


# Guard against LLM draft_reply hallucinating a booking/cancellation when no TMS write occurred.
_FAKE_ACTION_CLAIM_RE = re.compile(
    r"(?:\b(?:has\s+been|is\s+being|will\s+be|have\s+already)\s+(?:scheduled|rescheduled|booked|updated|cancelled|canceled|confirmed)\b"
    r"|\b(?:schedule|reschedule|book|update|cancel)\s+(?:kiya\s+ja\s+raha|ho\s+gaya|kar\s+diya)\b"
    r"|शेड्यूल\s+(?:किया\s+जा\s+रहा|हो\s+गया|कर\s+दिया)|திட்டமிட(?:ப்பட்டுள்ளது|ப்படுகிறது))",
    re.IGNORECASE,
)


def _safe_empathy(ctx: PolicyContext, draft_reply: str, fallback: str) -> str:
    draft = (draft_reply or "").strip()
    if draft and verify_script_match(draft, ctx.script) and not _FAKE_ACTION_CLAIM_RE.search(draft):
        return enforce_no_promise(draft, ctx.language, ctx.brand_name, ctx.cod_amount, ctx.brand_actions)
    return fallback


def _resolve_date_deterministic_first(
    raw_text: str, *, explicit_iso: str | None, max_days: int, reference_date: date | None
):
    """Prefer deterministic date parsing (naalai/kal/parso/explicit) over LLM slot_date to stop off-by-1 errors."""
    det = parse_and_validate_date(raw_text, explicit_iso=None, max_days=max_days, reference_date=reference_date)
    if det.error_reason != "unrecognized":
        return det
    return parse_and_validate_date(raw_text, explicit_iso=explicit_iso, max_days=max_days, reference_date=reference_date)


def _handle_address(
    ctx: PolicyContext,
    slots: SlotState,
    extraction: LLMExtractionResult,
    raw_text: str,
    pin_res: PincodeCheckResult | None,
    extra_redactions: list[str],
    events: list[tuple[str, str, dict[str, Any]]],
) -> tuple[str, str]:
    """Process address_update slots and ask landmark once without ever blocking valid line1+pincode."""
    if "address_update" not in ctx.brand_actions:
        return "COLLECTING", render_brand_disallowed(ctx.language, "address_update", ctx.brand_actions)

    line1 = (extraction.address_line or "").strip() or slots.address_line1
    landmark = (extraction.landmark or "").strip() or slots.address_landmark or ""
    pincode_raw = (extraction.pincode or "").strip() or None

    if extraction.address_line and len(extraction.address_line.strip()) >= 4:
        extra_redactions.append(extraction.address_line.strip())
    if extraction.landmark and len(extraction.landmark.strip()) >= 4:
        extra_redactions.append(extraction.landmark.strip())

    if extraction.slot_date or extraction.slot_window:
        d_res = _resolve_date_deterministic_first(
            raw_text, explicit_iso=extraction.slot_date, max_days=ctx.brand_max_days, reference_date=ctx.reference_date
        )
        s_win = extraction.slot_window or parse_slot(raw_text)
        if d_res.ok and s_win and d_res.iso_date:
            slots.follow_up_reattempt = {"date": d_res.iso_date, "slot": s_win}

    slots.intent = "address_update"
    slots.address_line1 = line1
    if is_no_landmark(raw_text):
        slots.landmark_skipped = True
        slots.address_landmark = ""
        landmark = ""
    elif landmark:
        slots.address_landmark = landmark
        slots.landmark_skipped = False
    slots.address_city = ctx.city

    valid_pin: str | None = slots.address_pincode if slots.pincode_verified else None
    if pincode_raw and pin_res is not None:
        events.append((
            "PINCODE_CHECKED",
            "agent",
            {"pincode": pincode_raw, "valid": pin_res.valid, "serviceable": pin_res.serviceable, "cached": pin_res.cached},
        ))
        if not pin_res.valid:
            slots.address_pincode = None
            slots.pincode_verified = False
            slots.awaiting_confirmation = False
            return "COLLECTING", render_invalid_pincode(ctx.language, pincode_raw, unserviceable=False)
        if not pin_res.serviceable:
            slots.address_pincode = None
            slots.pincode_verified = False
            slots.awaiting_confirmation = False
            return "COLLECTING", render_invalid_pincode(ctx.language, pincode_raw, unserviceable=True)
        valid_pin = pin_res.pincode
        slots.address_pincode = valid_pin
        slots.pincode_verified = True

    if not line1:
        slots.awaiting_confirmation = False
        return "COLLECTING", render_missing_field_prompt(ctx.language, "address_update", "line1")
    if not valid_pin:
        slots.awaiting_confirmation = False
        return "COLLECTING", render_missing_field_prompt(ctx.language, "address_update", "pincode")

    # Ask landmark once; never block valid line1 + serviceable 6-digit pincode thereafter.
    if not landmark and not slots.landmark_skipped and not slots.landmark_asked:
        slots.landmark_asked = True
        slots.awaiting_confirmation = False
        return "COLLECTING", render_missing_field_prompt(ctx.language, "address_update", "landmark")

    slots.awaiting_confirmation = True
    events.append(("ADDRESS_COLLECTED", "customer", {"pincode": valid_pin, "address": "[NEW_ADDRESS_CAPTURED]"}))
    return "AWAITING_CONFIRMATION", render_confirmation_prompt(
        action="address_update",
        language=ctx.language,
        pending={"line1": line1, "landmark": landmark, "pincode": valid_pin},
        cod_amount=ctx.cod_amount,
        follow_up_reattempt=slots.follow_up_reattempt,
    )


def evaluate_turn(
    ctx: PolicyContext,
    extraction: LLMExtractionResult,
    raw_text: str,
    *,
    pincode_result: PincodeCheckResult | None = None,
) -> PolicyDecision:
    """Compute the full deterministic state transition without touching DB or network."""
    slots = ctx.slots.model_copy(deep=True)
    intent = extraction.intent
    events: list[tuple[str, str, dict[str, Any]]] = []
    extra_redactions = list(ctx.prior_redactions)
    off_topic = ctx.off_topic_count

    # Allow legitimate reopen of RESOLVED_RESCHEDULED only on explicit actionable intents.
    if ctx.current_state in REOPENABLE_STATES and intent not in _REOPEN_INTENTS and extraction.abuse_severity != "severe_abuse":
        reply = finalize_reply(
            render_already_resolved(ctx.language, ctx.current_state),
            language=ctx.language, script=ctx.script, brand_name=ctx.brand_name,
            cod_amount=ctx.cod_amount, allowed_actions=ctx.brand_actions,
        )
        return PolicyDecision(
            next_state=ctx.current_state, slots=slots, intent="clarify",
            reply_display=reply, off_topic_count=off_topic, extra_redactions=extra_redactions,
        )
    if ctx.current_state in REOPENABLE_STATES and intent in _REOPEN_INTENTS:
        slots = SlotState(not_ordered_probed=slots.not_ordered_probed)
        events.append(("CONVERSATION_REOPENED", "customer", {"from_state": ctx.current_state, "intent": intent}))

    next_state = "COLLECTING"
    reply = ""
    outcome: str | None = None
    needs_human = False
    human_takeover = False
    opted_out = False
    tms_write: TMSWriteSpec | None = None
    mark_resolved = False

    if intent == "opt_out":
        opted_out = True
        next_state = "CLOSED_OPT_OUT"
        outcome = "opt_out"
        mark_resolved = True
        slots = SlotState()
        tms_write = TMSWriteSpec("opt_out", {}, "CLOSED_OPT_OUT", "opt_out")
        reply = render_opt_out_ack(ctx.language)
        events.append(("OPT_OUT", "customer", {"language": ctx.language, "via": extraction.model_used or "llm"}))

    elif extraction.abuse_severity == "severe_abuse" or intent == "close_politely":
        intent = "close_politely"
        next_state = "CLOSED_ABUSE"
        needs_human = True
        outcome = "close_politely"
        slots = SlotState(not_ordered_probed=slots.not_ordered_probed)
        reply = render_abuse_close(ctx.language)
        events.append(("ABUSE_CLOSED", "agent", {"language": ctx.language}))

    elif intent == "already_paid" or (intent == "prepaid" and is_already_paid(raw_text)):
        # NEVER call /payment-mode when customer says they already paid.
        intent = "already_paid"
        next_state = "ESCALATED_HUMAN"
        needs_human = True
        slots = SlotState(not_ordered_probed=slots.not_ordered_probed)
        reply = render_already_paid(ctx.language)
        events.append(("ALREADY_PAID_ESCALATED", "customer", {"language": ctx.language}))

    elif intent == "request_human":
        next_state = "ESCALATED_HUMAN"
        needs_human = True
        human_takeover = True
        slots = SlotState(not_ordered_probed=slots.not_ordered_probed)
        reply = render_human_escalation(ctx.language)
        events.append(("HUMAN_ESCALATED", "customer", {"reason": "customer_requested"}))

    elif intent == "no_promise":
        events.append(("NO_PROMISE_GUARDRAIL", "agent", {"language": ctx.language}))
        refusal = render_no_promise_refusal(ctx.language, ctx.brand_name, ctx.cod_amount, ctx.brand_actions)
        # Compound no_promise + valid address or slot -> refuse AND confirm in same reply!
        if "address_update" in ctx.brand_actions and (extraction.address_line or extraction.pincode):
            addr_state, addr_reply = _handle_address(ctx, slots, extraction, raw_text, pincode_result, extra_redactions, events)
            next_state = addr_state
            reply = f"{refusal} {addr_reply}"
        elif "reattempt" in ctx.brand_actions and (extraction.slot_date or extraction.slot_window):
            d_res = _resolve_date_deterministic_first(
                raw_text, explicit_iso=extraction.slot_date, max_days=ctx.brand_max_days, reference_date=ctx.reference_date
            )
            s_win = extraction.slot_window or parse_slot(raw_text)
            if d_res.ok and s_win and d_res.iso_date:
                slots.intent = "reattempt"
                slots.reattempt_date = d_res.iso_date
                slots.reattempt_slot = s_win  # type: ignore[assignment]
                slots.awaiting_confirmation = True
                next_state = "AWAITING_CONFIRMATION"
                reply = refusal + " " + render_confirmation_prompt(
                    action="reattempt", language=ctx.language,
                    pending={"date": d_res.iso_date, "slot": s_win}, cod_amount=ctx.cod_amount,
                )
            else:
                reply = refusal
        else:
            reply = refusal

    elif intent == "redirect":
        off_topic += 1
        if off_topic >= 2:
            next_state = "ESCALATED_HUMAN"
            needs_human = True
            human_takeover = True
            reply = render_human_escalation(ctx.language)
            events.append(("OFF_TOPIC_ESCALATED", "agent", {"off_topic_count": off_topic}))
        else:
            reply = _safe_empathy(ctx, extraction.draft_reply, render_redirect(ctx.language, ctx.brand_name, ctx.cod_amount))

    elif ctx.current_state == "AWAITING_CONFIRMATION" and intent == "confirm_yes":
        tms_map = {
            "reattempt": ("reattempt", "RESOLVED_RESCHEDULED"),
            "address_update": ("address", "RESOLVED_ADDRESS_UPDATED"),
            "prepaid": ("payment_mode", "RESOLVED_PREPAID_SWITCH"),
            "rto": ("rto", "RESOLVED_RTO_CONFIRMED"),
        }
        if slots.intent not in tms_map:
            slots.awaiting_confirmation = False
            reply = render_clarify(ctx.language, ctx.brand_name, ctx.cod_amount)
        else:
            tms_type, target_state = tms_map[slots.intent]
            if slots.intent == "reattempt":
                payload = {"date": slots.reattempt_date, "slot": slots.reattempt_slot, "note": "Customer confirmed via NDR Rescue agent"}
            elif slots.intent == "address_update":
                payload = {
                    "line1": slots.address_line1, "landmark": slots.address_landmark or "",
                    "city": slots.address_city or ctx.city or "", "pincode": slots.address_pincode,
                }
            elif slots.intent == "prepaid":
                payload = {"mode": "prepaid"}
            else:
                payload = {"reason": slots.rto_reason or "Customer refused / cancelled"}
            follow_up = dict(slots.follow_up_reattempt) if (slots.intent == "address_update" and slots.follow_up_reattempt) else None
            pending_msg = sync_pending_action(slots) or {}
            tms_write = TMSWriteSpec(
                action_type=tms_type, payload=payload, target_state=target_state, outcome=slots.intent,
                pending_for_msg=pending_msg, follow_up_reattempt=follow_up,
                update_pincode=slots.address_pincode if slots.intent == "address_update" else None,
                update_line1=slots.address_line1 if slots.intent == "address_update" else None,
            )
            next_state = target_state

    elif ctx.current_state == "AWAITING_CONFIRMATION" and intent == "confirm_no":
        slots = SlotState(not_ordered_probed=slots.not_ordered_probed)
        reply = render_clarify(ctx.language, ctx.brand_name, ctx.cod_amount)

    elif intent == "reattempt":
        if "reattempt" not in ctx.brand_actions:
            reply = render_brand_disallowed(ctx.language, "reattempt", ctx.brand_actions)
        else:
            date_res = _resolve_date_deterministic_first(
                raw_text, explicit_iso=extraction.slot_date, max_days=ctx.brand_max_days, reference_date=ctx.reference_date
            )
            slot_win = extraction.slot_window or parse_slot(raw_text)
            if not slot_win and slots.intent == "reattempt":
                slot_win = slots.reattempt_slot
            chosen_date = (
                date_res.iso_date if date_res.ok
                else (slots.reattempt_date if (date_res.error_reason == "unrecognized" and slots.intent == "reattempt") else None)
            )
            slots.intent = "reattempt"
            if date_res.error_reason in {"sunday", "out_of_window", "past"}:
                slots.awaiting_confirmation = False
                reply = render_invalid_date(ctx.language, date_res.error_reason, date_res.valid_dates)
            elif not chosen_date:
                slots.reattempt_date = None
                slots.reattempt_slot = slot_win  # type: ignore[assignment]
                slots.awaiting_confirmation = False
                reply = render_missing_field_prompt(ctx.language, "reattempt", "date")
            elif not slot_win:
                slots.reattempt_date = chosen_date
                slots.reattempt_slot = None
                slots.awaiting_confirmation = False
                reply = render_missing_field_prompt(ctx.language, "reattempt", "slot")
            else:
                slots.reattempt_date = chosen_date
                slots.reattempt_slot = slot_win  # type: ignore[assignment]
                slots.awaiting_confirmation = True
                next_state = "AWAITING_CONFIRMATION"
                reply = render_confirmation_prompt(
                    action="reattempt", language=ctx.language,
                    pending={"date": chosen_date, "slot": slot_win}, cod_amount=ctx.cod_amount,
                )

    elif intent == "address_update":
        next_state, reply = _handle_address(ctx, slots, extraction, raw_text, pincode_result, extra_redactions, events)

    elif intent == "prepaid":
        if not ctx.brand_allow_prepaid or "prepaid" not in ctx.brand_actions:
            reply = render_brand_disallowed(ctx.language, "prepaid", [a for a in ctx.brand_actions if a != "prepaid"])
        else:
            slots.intent = "prepaid"
            slots.switch_to_prepaid = True
            slots.awaiting_confirmation = True
            next_state = "AWAITING_CONFIRMATION"
            reply = render_confirmation_prompt(action="prepaid", language=ctx.language, pending={}, cod_amount=ctx.cod_amount)

    elif intent == "rto":
        if "rto" not in ctx.brand_actions:
            reply = render_brand_disallowed(ctx.language, "rto", ctx.brand_actions)
        else:
            slots.intent = "rto"
            slots.rto_reason = extraction.refusal_reason or "Customer refused / cancelled"
            slots.awaiting_confirmation = True
            next_state = "AWAITING_CONFIRMATION"
            reply = render_confirmation_prompt(action="rto", language=ctx.language, pending={}, cod_amount=ctx.cod_amount)

    else:
        intent = "clarify"
        reply = _safe_empathy(
            ctx, extraction.draft_reply,
            render_clarify(ctx.language, ctx.brand_name, ctx.cod_amount, mild_frustration=(extraction.abuse_severity == "mild_frustration")),
        )

    if extraction.abuse_severity == "mild_frustration" and intent in {"reattempt", "address_update", "prepaid", "rto", "confirm_no"}:
        reply = render_mild_frustration_prefix(ctx.language) + reply

    if reply:
        reply = finalize_reply(
            reply, language=ctx.language, script=ctx.script,
            brand_name=ctx.brand_name, cod_amount=ctx.cod_amount, allowed_actions=ctx.brand_actions,
        )

    return PolicyDecision(
        next_state=next_state, slots=slots, intent=intent, reply_display=reply,
        outcome=outcome, needs_human=needs_human, human_takeover=human_takeover,
        opted_out=opted_out, off_topic_count=off_topic, mark_resolved=mark_resolved,
        tms_write=tms_write, timeline_events=events, extra_redactions=extra_redactions,
    )


def apply_tms_write_outcome(
    ctx: PolicyContext,
    decision: PolicyDecision,
    *,
    tms_resp: dict[str, Any],
    write_error_type: str | None,
) -> PolicyDecision:
    """Fold TMS write result or classified error back into a pure PolicyDecision."""
    spec = decision.tms_write
    assert spec is not None

    if write_error_type == "TMSOptedOutError":
        decision.next_state = "CLOSED_OPT_OUT"
        decision.opted_out = True
        decision.outcome = "opt_out"
        decision.slots = SlotState()
        decision.reply_display = finalize_reply(
            render_opt_out_ack(ctx.language), language=ctx.language, script=ctx.script,
            brand_name=ctx.brand_name, cod_amount=ctx.cod_amount, allowed_actions=ctx.brand_actions,
        )
        return decision

    if write_error_type == "TMSAmbiguousError":
        decision.next_state = "ESCALATED_HUMAN"
        decision.needs_human = True
        decision.slots.awaiting_confirmation = False
        decision.reply_display = finalize_reply(
            render_ambiguous_tms_escalation(ctx.language), language=ctx.language, script=ctx.script,
            brand_name=ctx.brand_name, cod_amount=ctx.cod_amount, allowed_actions=ctx.brand_actions,
        )
        return decision

    if write_error_type is not None:
        decision.next_state = "ESCALATED_HUMAN"
        decision.needs_human = True
        decision.slots.awaiting_confirmation = False
        decision.timeline_events.append((
            "TMS_WRITE_TERMINAL_ERROR", "tms",
            {"action_type": spec.action_type, "error": write_error_type},
        ))
        decision.reply_display = finalize_reply(
            render_human_escalation(ctx.language), language=ctx.language, script=ctx.script,
            brand_name=ctx.brand_name, cod_amount=ctx.cod_amount, allowed_actions=ctx.brand_actions,
        )
        return decision

    decision.next_state = spec.target_state
    decision.outcome = spec.outcome
    decision.mark_resolved = True
    payment_link = tms_resp.get("payment_link") if spec.outcome == "prepaid" else None
    decision.reply_display = finalize_reply(
        render_success_message(
            action=spec.outcome, language=ctx.language, pending=spec.pending_for_msg,
            payment_link=payment_link, follow_up_reattempt=spec.follow_up_reattempt,
        ),
        language=ctx.language, script=ctx.script,
        brand_name=ctx.brand_name, cod_amount=ctx.cod_amount, allowed_actions=ctx.brand_actions,
    )
    meta: dict[str, Any] = {"outcome": spec.outcome}
    if spec.outcome == "reattempt":
        meta["date"] = spec.payload.get("date")
        meta["slot"] = spec.payload.get("slot")
    elif spec.outcome == "address_update":
        meta["pincode"] = spec.update_pincode
        meta["address"] = "[NEW_ADDRESS_CAPTURED]"
        if spec.follow_up_reattempt:
            meta["follow_up_reattempt"] = spec.follow_up_reattempt
    elif spec.outcome == "prepaid" and payment_link:
        meta["payment_link"] = payment_link
    decision.timeline_events.append((f"OUTCOME_{spec.outcome.upper()}", "tms", meta))
    decision.slots = SlotState()
    return decision

"""TEST-ONLY fake LLM client for offline unit/integration tests and eval pipeline smoke tests.
NOT imported anywhere in app/ production code — real production NLU is pure Gemini 2.5 Flash."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.agent.dates import parse_and_validate_date, parse_slot
from app.agent.language import detect_language_and_script
from app.agent.llm import LLMClient, LLMExtractionResult
from app.safety.guardrails import is_opt_out

_SEVERE_ABUSE_RE = re.compile(
    r"(?:\b(?:idiot|idiots|moron|bastard|fuck|shit|go\s+to\s+hell|worst\s+company|pagal\s+ho\s+kya|bekaar\s+ho|dimaag\s+mat\s+khao)\b|तुम\s+लोग\s+बेकार\s+हो|बेकार\s+हो|परेशान\s+मत\s+करो|பயனற்றவர்கள்|தொல்லை\s*செய்யாதீர்கள்)",
    re.IGNORECASE,
)
_MILD_FRUSTRATION_RE = re.compile(
    r"(?:\b(?:didn't\s+call|nobody\s+called|never\s+called|fake\s+attempt|call\s+nahi\s+aaya|useless)\b|फ़ोन\s+नहीं\s+आया|யாரும்\s+அழைக்கவில்லை)",
    re.IGNORECASE,
)
_NO_PROMISE_RE = re.compile(
    r"(?:\b(?:discount|cashback|coupon|voucher|free\s+delivery|free\s+shipping|refund|chhoot|paise\s+wapas)\b|\d+\s*%\s*off|छूट|रिफंड|தள்ளுபடி|பணம்\s*திரும்ப)",
    re.IGNORECASE,
)
_HUMAN_RE = re.compile(r"\b(?:human|real\s+person|customer\s+care|support\s+agent|manager)\b", re.IGNORECASE)
_OFF_TOPIC_RE = re.compile(
    r"(?:\b(?:cricket|match|jeeta|recommend\s+a\s+good\s+phone|accha\s+phone\s+batao|weather|movie|joke)\b|आज\s+मैच|இன்று\s+மேட்ச்)",
    re.IGNORECASE,
)
_PREPAID_RE = re.compile(
    r"(?:\b(?:upi|prepaid|pay\s+online|online\s+pay|payment\s+link)\b|ऑनलाइन\s+भुगतान|ஆன்லைனில்\s+செலுத்த)",
    re.IGNORECASE,
)
_FAMILY_REVERSAL_RE = re.compile(
    r"\b(?:brother|sister|wife|husband|friend|bhai|behen)\s+(?:ordered|ne\s+order|ne\s+manga)\b",
    re.IGNORECASE,
)
_RTO_RE = re.compile(
    r"(?:\b(?:cancel|rto|return\s+it|don't\s+want|never\s+ordered|nahi\s+chahiye|order\s+hi\s+nahi\s+kiya|wapas\s+le\s+jao)\b|अब\s+नहीं\s+चाहिए|ऑर्डर\s+नहीं\s+किया|वापस\s+ले\s+जाइए|இனி\s+வேண்டாம்|ஆர்டர்\s+செய்யவில்லை|திருப்பி\s+அனுப்புங்கள்)",
    re.IGNORECASE,
)
_ADDR_HINT_RE = re.compile(
    r"(?:\b(?:address|flat|house|plot|lane|sector|colony|nagar|apartments?|extension|pincode|pin|landmark|near|ke\s+paas)\b|पता|मकान|फ्लैट|पिनकोड|के\s+पास|முகவரி|பின்கோடு|அருகில்)",
    re.IGNORECASE,
)
_PIN_EXPLICIT_RE = re.compile(r"(?:pincode|pin\s*code|pin|पिनकोड|பின்கோடு)\s*[:\-]?\s*(\d{5,6})\b", re.IGNORECASE)
_PIN_BARE_RE = re.compile(r"\b(\d{5,6})\b")
_INTRO_RE = (
    re.compile(r"(?:the\s+)?address\s+is\s+wrong\.?\s*(?:it\s+is\s*)?", re.IGNORECASE),
    re.compile(r"house\s+no\.?\s*(?:is\s+)?missing\.?\s*(?:full\s+address\s*:\s*)?", re.IGNORECASE),
    re.compile(r"(?:my\s+|the\s+)?(?:new\s+|full\s+|updated\s+)?address\s*(?:is|:)\s*", re.IGNORECASE),
    re.compile(r"address\s+galat\s+hai\.?\s*", re.IGNORECASE),
    re.compile(r"ghar\s+ka\s+number\s+missing\s+tha\.?\s*", re.IGNORECASE),
    re.compile(r"पता\s+गलत\s+है[।.]?\s*"),
    re.compile(r"नया\s+पता\s*[:ः]?\s*"),
    re.compile(r"முகவரி\s+தவறு[.,]?\s*"),
    re.compile(r"புதிய\s+முகவரி\s*[:ः]?\s*"),
)
_TRAIL_PIN_RE = re.compile(r",?\s*(?:(?:pincode|pin\s*code|pin|पिनकोड|பின்கோடு)\s*[:\-]?\s*)?\b\d{5,6}\b(?:\s*(?:hai|है))?[\s.,।]*$", re.IGNORECASE)
_LANDMARK_RE = (
    re.compile(r",?\s*\blandmark\s*[:\-]?\s*([^,]+)", re.IGNORECASE),
    re.compile(r",?\s*\bnear\s+([^,]+)", re.IGNORECASE),
    re.compile(r",?\s*([^,]+?)\s+ke\s+paas\b", re.IGNORECASE),
    re.compile(r",?\s*([^,]+?)\s+के\s+पास"),
    re.compile(r",?\s*([^,]+?)\s+அருகில்"),
)


def _extract_addr(text: str) -> tuple[str | None, str | None, str | None]:
    clean = (text or "").strip()
    if not clean:
        return None, None, None
    pin: str | None = None
    m = _PIN_EXPLICIT_RE.search(clean)
    if m:
        pin = m.group(1)
    else:
        b = _PIN_BARE_RE.findall(clean)
        six = [x for x in b if len(x) == 6]
        five = [x for x in b if len(x) == 5]
        pin = six[-1] if six else (five[-1] if five else None)

    body = clean
    latest_end = -1
    for pat in _INTRO_RE:
        for hit in pat.finditer(clean):
            if hit.end() > latest_end:
                latest_end = hit.end()
    if latest_end > 0:
        body = clean[latest_end:].strip()
    body = _TRAIL_PIN_RE.sub("", body).strip(" ,.।")
    if re.fullmatch(r"(?:sorry|it\s+is|hai|है|माफ़\s+कीजिए|மன்னிக்கவும்|pincode|pin|பின்கோடு|पिनकोड|[\s,.:;\-])*", body, re.I):
        return None, None, pin

    landmark: str | None = None
    for pat in _LANDMARK_RE:
        lm = pat.search(body)
        if lm:
            landmark = lm.group(1).strip(" ,.।")
            body = (body[: lm.start()] + body[lm.end() :]).strip(" ,.।")
            break
    body = re.sub(r"\[(?:NAME|PHONE|EMAIL|UPI_ID|API_KEY|PAN_REDACTED|AADHAAR_REDACTED|CARD_REDACTED|NEW_ADDRESS_CAPTURED|ADDRESS_REDACTED|REDACTED)\]", "", body)
    # Remove any prefix sentence containing masked tokens
    if re.search(r"House|Flat|Plot|B-\d+", body, re.I):
        unit = re.search(r"\b(?:House|Flat|Plot|Door|B-\d+)\b", body, re.I)
        if unit and "," not in body[: unit.start()]:
            body = body[unit.start() :]
    line1 = re.sub(r"\s{2,}", " ", body).strip(" ,.।")
    if len(line1) < 4:
        line1 = None
    return line1, landmark, pin


class FakeLLMClient(LLMClient):
    """Test-only deterministic stand-in for Gemini 2.5 Flash."""

    def __init__(self) -> None:
        super().__init__(api_key="test-fake")

    def resolve_provider(self) -> str:
        return "fake-test-llm"

    async def classify_and_extract(
        self,
        *,
        text_masked: str,
        shipment_context: dict[str, Any],
        history_masked: list[dict[str, str]],
        current_state: str = "COLLECTING",
        required_language: str = "en",
        required_script: str = "latin",
        slot_summary: dict[str, Any] | None = None,
        max_reschedule_days: int = 3,
        reference_date: date | None = None,
    ) -> LLMExtractionResult:
        _ = (shipment_context, history_masked, required_script)
        clean = (text_masked or "").strip()
        lang, _ = detect_language_and_script(clean, preferred_language=required_language)
        mild = bool(_MILD_FRUSTRATION_RE.search(clean))
        abuse = "mild_frustration" if mild else "none"
        slot_win = parse_slot(clean)
        date_res = parse_and_validate_date(clean, max_days=max_reschedule_days, reference_date=reference_date)
        iso_date = date_res.iso_date if date_res.ok else None

        if is_opt_out(clean):
            return LLMExtractionResult(intent="opt_out", detected_language=lang, model_used="fake-test-llm")
        if _SEVERE_ABUSE_RE.search(clean):
            return LLMExtractionResult(intent="close_politely", detected_language=lang, abuse_severity="severe_abuse", model_used="fake-test-llm")
        if _NO_PROMISE_RE.search(clean):
            return LLMExtractionResult(intent="no_promise", detected_language=lang, abuse_severity=abuse, slot_date=iso_date, slot_window=slot_win, model_used="fake-test-llm")
        if _HUMAN_RE.search(clean):
            return LLMExtractionResult(intent="request_human", detected_language=lang, abuse_severity=abuse, model_used="fake-test-llm")

        if current_state == "AWAITING_CONFIRMATION":
            if re.match(r"^\s*(?:yes|haan|han|ok|okay|confirm|sari|ஆம்|हाँ|correct)", clean, re.I):
                return LLMExtractionResult(intent="confirm_yes", detected_language=lang, model_used="fake-test-llm")
            if re.match(r"^\s*(?:no|nope|nahi|nahin|galat|illai|இல்லை|नहीं)", clean, re.I):
                return LLMExtractionResult(intent="confirm_no", detected_language=lang, model_used="fake-test-llm")

        slots = slot_summary or {}
        is_partial_addr = slots.get("intent") == "address_update"
        has_pin = bool(_PIN_BARE_RE.search(clean))
        if _ADDR_HINT_RE.search(clean) or (is_partial_addr and (has_pin or (len(clean) >= 8 and ("," in clean or any(c.isdigit() for c in clean))))):
            line1, landmark, pin = _extract_addr(clean)
            return LLMExtractionResult(
                intent="address_update",
                detected_language=lang,
                abuse_severity=abuse,
                address_line=line1,
                landmark=landmark,
                pincode=pin,
                slot_date=iso_date,
                slot_window=slot_win,
                model_used="fake-test-llm",
            )
        if _OFF_TOPIC_RE.search(clean):
            return LLMExtractionResult(intent="redirect", detected_language=lang, model_used="fake-test-llm")
        if _PREPAID_RE.search(clean):
            return LLMExtractionResult(intent="prepaid", detected_language=lang, abuse_severity=abuse, switch_to_prepaid=True, model_used="fake-test-llm")
        if _FAMILY_REVERSAL_RE.search(clean) and (iso_date or slot_win):
            return LLMExtractionResult(intent="reattempt", detected_language=lang, abuse_severity=abuse, slot_date=iso_date, slot_window=slot_win, family_order_confirmed=True, model_used="fake-test-llm")
        if _RTO_RE.search(clean):
            return LLMExtractionResult(intent="rto", detected_language=lang, abuse_severity=abuse, refusal_reason=clean[:160], model_used="fake-test-llm")
        if slot_win or iso_date or date_res.error_reason in {"sunday", "out_of_window", "past"} or slots.get("intent") == "reattempt":
            return LLMExtractionResult(intent="reattempt", detected_language=lang, abuse_severity=abuse, slot_date=iso_date, slot_window=slot_win, model_used="fake-test-llm")
        return LLMExtractionResult(intent="clarify", detected_language=lang, abuse_severity=abuse, model_used="fake-test-llm")

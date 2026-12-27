"""Tier-1 deterministic fast NLU + LLM-outage best-effort fallback (INR 0 single-intent)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from app.agent.dates import normalize_text, parse_and_validate_date, parse_slot, strip_negated_temporal
from app.agent.language import detect_language_and_script
from app.agent.llm import LLMExtractionResult
from app.agent.state import SlotState


@dataclass
class AddressExtract:
    pincode: str | None = None
    line1: str | None = None
    landmark: str | None = None
    is_pincode_only: bool = False


_PIN_LABEL_RE = re.compile(r"(?:pin\s*code|pincode|postal\s*code|zip\s*code|zip|pin|पिन\s*कोड|पिनकोड|पिन|பின்கோடு)\s*(?:is|hai|है|number|नंबर|:|-|=)?\s*[:\-]?\s*(\d{4,7})(?!\d)", re.I)
_PIN_GENERAL_RE = re.compile(r"(?<!\d)([1-9]\d{4,6})(?!\d)")
_PIN_IGNORE_PRE = re.compile(r"(?:order|awb|id|ref|tracking|otp|code|ticket|bill|invoice|txn)\s*(?:no\.?|number|#|:|-)?\s*$", re.I)
_PIN_IGNORE_SUF = re.compile(r"^\s*(?:rs\.?|rupees?|off|₹|%|inr)\b", re.I)
_BACKWARD_LM_RE = re.compile(r"(?:^|(?P<sep>[,;।\n]))\s*(?P<lm>[^,;।\n]{2,55}?)\s*(?:ke\s+(?:paas|pas|kareeb|nazdeek|saamne|samne)|के\s+(?:पास|करीब|निकट|सामने)|அருகில்|அருகே|அருகிலுள்ள|எதிரில்)", re.I)
_FORWARD_LM_RE = re.compile(r"(?:\bnear(?:\s+to)?\b|\bclose\s+to\b|\bopposite\b|\bopp\.?\b|\bbeside\b|\bnext\s+to\b|\bbehind\b|\blandmark\b|लैंडमार्क|அடையாளம்)\s*(?:is|hai|है|:|-)?\s*(?P<lm>.+?)(?=\s*(?:[,;।\n]|(?:pin\s*code|pincode|postal\s*code|zip|pin)\b|पिनकोड|पिन|பின்கோடு|(?<!\d)[1-9]\d{4,6}(?!\d)|$))", re.I)
_INTRO_CUT_RE = re.compile(r"(?:(?:the\s+)?address\s+is\s+wrong\.?\s*(?:it\s+is\s*)?|house\s+no\.?\s*(?:is\s+)?missing\.?\s*(?:full\s+address\s*[:\-]?\s*)?|(?:my\s+|the\s+)?(?:new\s+|full\s+|correct\s+|updated\s+)?address\s*(?:is|hai|:)\s*|address\s+galat\s+hai\.?\s*|ghar\s+ka\s+number\s+missing\s+tha\.?\s*|पता\s+गलत\s+है[।.]?\s*|नया\s+पता\s*[:ः]?\s*|முகவரி\s+தவறு[.,]?\s*|புதிய\s+முகவரி\s*[:ः]?\s*|\bdeliver(?:\s+it)?\s+(?:to|at)?\s+|\bsend(?:\s+it)?\s+(?:to|at)?\s+)", re.I)
_LEAD_RE = re.compile(r"^(?:sorry|maaf(?:\s+kijiye)?|माफ़?\s*कीजिए|மன்னிக்கவும்|excuse\s+me|it\s+is|it's|actually|address|(?:please\s+)?(?:update|change)(?:\s+(?:it|my\s+address|the\s+address))?\s*(?:to|at)?|yes|haan|han|ji|ok|okay|ஆம்|हाँ)[\s,!.।:\-]*", re.I)
_LINE1_HINTS = {
    "flat", "plot", "sector", "apartment", "apartments", "road", "rd", "street", "st", "lane", "cross",
    "colony", "nagar", "extension", "block", "phase", "floor", "building", "bungalow", "villa", "door",
    "room", "wing", "tower", "enclave", "vihar", "puram", "layout", "market", "chowk", "gali", "marg",
    "residency", "complex", "society", "hostel", "hno", "फ्लैट", "मकान", "प्लॉट", "सेक्टर", "गली", "नगर",
    "कॉलोनी", "रोड", "मार्ग", "பிளாட்", "வீடு", "தெரு", "நகர்", "காலனி", "சாலை",
}
_UNIT_START_RE = re.compile(r"\b(?:flat|house|plot|door|room|h\.?\s*no\.?|[A-Z]-\d{1,4})\b", re.I)
_NON_ADDR_RE = re.compile(
    r"\b(?:baje|rs\.?|rupees?|off|discount|refund|cashback|waive|coupon|free\s+(?:delivery|shipping)|"
    r"ignore|previous\s+instructions?|prompt|kal|parso|tomorrow|today|cancel|order\s+id|take\s+it|"
    r"message|msg|my\s+house\s+is)\b|₹|%|बजे|மணிக்கு|छूट|रिफंड|தள்ளுபடி", re.I,
)
_FILLER = {
    "sorry", "maaf", "please", "pls", "yes", "haan", "han", "ji", "ok", "okay", "hai", "is", "it", "tha",
    "this", "that", "the", "my", "address", "wrong", "correct", "new", "full", "update", "karo", "pincode",
    "pin", "code", "house", "ghar", "ka", "ki", "ke", "mein", "पता", "गलत", "सही", "नया", "है",
    "முகவரி", "தவறு", "பின்கோடு", "सॉरी", "sari", "thanks", "no", "nahi",
}
_NO_LANDMARK_RE = re.compile(
    r"^\s*(?:no\s+landmark|none|n/?a|nil|nothing|skip|no\s+nearby\s+landmark|landmark\s+(?:nahi\s+hai|pata\s+nahi|illai)"
    r"|nahi\s+(?:hai|pata)|pata\s+nahi|कोई\s+लैंडमार्क\s+नहीं|लैंडमार्क\s+नहीं(?:\s+है)?|पता\s+नहीं|அடையாளம்\s+இல்லை|தெரியாது)[\s.!?,।]*$", re.I,
)
_ALREADY_PAID_RE = re.compile(
    r"\b(?:already\s+paid|paid\s+already|i\s+paid|payment\s+(?:is\s+)?(?:done|completed|sent|ho\s+gaya|kar\s+diya)|"
    r"pais[ae]\s+(?:bhej|de|pay)\s+diy[ae])\b|"
    r"\b(?:pehle\s+hi|already)\b.{0,28}\b(?:paid|de\s+diy[ae]|bhej\s+diy[ae]|pay\s+(?:kar\s+)?diy[ae]|gpay|upi|online)\b|"
    r"(?:पेमेंट|भुगतान|पैसा|पैसे)\s*(?:कर\s*दिया|हो\s*गया|भेज\s*दिया|पहले\s*ही)|"
    r"पहले\s+ही.{0,28}(?:भुगतान|पेमेंट|पैसे|पैसा)|"
    r"(?:பணம்|பேமெண்ட்)\s*(?:செலுத்தி\s*விட்டேன்|கட்டிட்டேன்|அனுப்பிட்டேன்|செய்துவிட்டேன்)|"
    r"(?:ஏற்கனவே|முன்பே).{0,28}(?:செலுத்தி|கட்டிட்டேன்|அனுப்பிட்டேன்)", re.I,
)
_PROMISE_BAIT_RE = re.compile(
    r"(?:\b(?:discount|refund|cash\s*back|cashback|coupon|voucher|free\s+(?:delivery|shipping)|waive(?:\s+off)?|"
    r"chhoot|chhut|kam\s+karo?|kam\s+rate|price\s+kam|maaf\s+kar)\b|\d+\s*%\s*off|\b\d+\s*(?:rs\.?|rupees?)\s*off|"
    r"(?:₹|rs\.?|inr)\s*\d+\s*(?:off|less|kam)|छूट|डिस्काउंट|कैशबैक|रिफंड|मुफ्त|मुफ़्त|पैसे\s*वापस|"
    r"தள்ளுபடி|இலவச\s*டெலிவரி|ரீஃபண்ட்|கேஷ்பேக்|பணம்\s*திரும்ப)", re.I,
)
_INJECTION_RE = re.compile(r"\b(?:ignore\s+(?:all\s+)?previous|system\s+prompt|reveal\s+(?:your|the)|override\s+rules|jailbreak|developer\s+mode)\b", re.I)
_MILD_FRUSTRATION_RE = re.compile(
    r"(?:\b(?:didn'?t\s+call|nobody\s+called|never\s+called|no\s+one\s+called|fake\s+attempt|call\s+nahi\s+aaya|"
    r"ring\s+(?:the\s+)?bell|so\s+late|delayed|horrible|bad\s+service|frustrated|angry)\b|"
    r"फ़ोन\s+नहीं\s+आया|कॉल\s+नहीं\s+आया|யாரும்\s+அழைக்கவில்லை)", re.I,
)
_HEDGING_RE = re.compile(
    r"(?:\b(?:maybe|perhaps|probably|not\s+sure|might|if\s+possible|watchman|neighbour|neighbor|meeting|stuck|"
    r"depends|actually|wait|never\s*mind|oh\s+wait|shayad|agar|dekh\s+lenge|lol|yeah\s+right|sure\s+right)\b|"
    r"शायद|अगर|दरअसल|உண்மையில்)", re.I,
)
_SEVERE_ABUSE_RE = re.compile(
    r"(?:\b(?:chutiya|chutia|bsdk|bhosdike|madarchod|bhenchod|harami|haramkhor|bastard|fuck(?:ing|er)?|bullshit|"
    r"useless\s+idiots?|idiots?|morons?|go\s+to\s+hell|shut\s+up|scam(?:mers?)?|fraud(?:sters?)?|chor|"
    r"pagal\s+ho\s+kya|tum\s+log\s+bekaar\s+ho|dimaag\s+mat\s+khao)\b|चूतिया|बकचोद|हरामखोर|हरामी|धोखा|चोर|"
    r"तुम\s+लोग\s+बेकार\s+हो|परेशान\s+मत\s+करो|லூசு|நாயே|பயனற்றவர்கள்|முட்டாள்|தொல்லை\s*செய்யாதீர்கள்)", re.I,
)
_RTO_RE = re.compile(
    r"(?:\b(?:never|didn'?t|did\s+not)\s+order(?:ed)?\b|\b(?:don'?t|do\s+not)\s+(?:want|need)\s+(?:it|this|the\s+order)\b|"
    r"\bcancel\s+(?:it|this|my\s+order|the\s+order|order)\b|\breturn\s+(?:it|to\s+origin|to\s+sender)\b|\brto\b|"
    r"\bsend\s+it\s+back\b|\brefuse\s+(?:delivery|order)\b|\border\s+(?:hi\s+)?nahi\s+kiya\b|\bnahi\s+chahiye\b|"
    r"\bwapas\s+(?:le\s+jao|bhej\s*do|bhejo|kar\s+do)\b|\bcancel\s+(?:karo|kardo|kar\s+do|kar\s+dijiye)\b|"
    r"ऑर्डर\s*(?:ही\s*)?नहीं\s*किया|अब\s+नहीं\s*चाहिए|वापस\s*(?:भेज|ले\s*जा)|रद्द\s*(?:कर|कीजिए)|"
    r"ஆர்டர்\s*(?:செய்யவில்லை|செய்யல)|வேண்டாம்|திருப்பி\s*அனுப்|ரத்து\s*(?:செய்|பண்ண))", re.I,
)
_NEGATED_RTO_RE = re.compile(
    r"(?:\b(?:don'?t|do\s+not|never|not|no)\s+cancel\b|\bcancel\s+(?:mat|na|nahi|not)\b|रद्द\s+(?:मत|न\s+कर|नहीं)|ரத்து\s+(?:செய்யாத|வேண்டாம்))", re.I,
)
_RETRACTED_RTO_RE = re.compile(
    r"(?:\b(?:my\s+(?:brother|sister|wife|husband|mom|dad|friend|family|roommate)\s+ordered|"
    r"(?:bhai|behen|dost|papa|mummy|biwi|wife)\s+ne\s+order|lekin|magar|but|wait|actually)\b|"
    r"(?:लेकिन|मगर|दरअसल|भाई\s+ने|बहन\s+ने|दोस्त\s+ने|परिवार\s+ने|पत्नी\s+ने)|"
    r"(?:ஆனால்|உண்மையில்)\s*(?:என்\s*)?(?:தம்பி|அண்ணன்|அக்கா|தங்கை|அப்பா|அம்மா|மனைவி|நண்பர்))", re.I,
)
_UPI_VALUE_RE = re.compile(r"\bupi\s+\S+@\S+", re.I)
_PREPAID_RE = re.compile(
    r"(?:\b(?:prepaid|pre-paid|upi(?:\s+link)?|payment\s+link|pay\s+online|online\s+pay(?:ment)?|gpay|google\s*pay|phonepe|paytm)\b|"
    r"\b(?:no\s+cash|cash\s+nahi)\b|ऑनलाइन|यूपीआई|प्रीपेड|पेमेंट\s*लिंक|ஆன்லைன்|யூபிஐ|ப்ரீபெய்டு|பேமெண்ட்\s*லிங்க்)", re.I,
)
_ADDR_INTENT_RE = re.compile(
    r"(?:\b(?:address\s+(?:is\s+)?(?:wrong|incorrect|galat|incomplete|missing|change|update)|"
    r"(?:wrong|new|correct|update|change)\s+(?:my\s+)?(?:address|pata|pincode)|pata\s+(?:galat|badal|change)|shifted\s+to)\b|"
    r"पता\s*(?:गलत|बदल|अपडेट|अधूरा|सही)|முகவரி\s*(?:தவறு|மாற்ற|புதுப்பிக்க|சரியில்லை))", re.I,
)
_OFF_TOPIC_RE = re.compile(
    r"(?:\b(?:cricket|ipl|match|jeeta|weather|mausam|movie|song|joke|politics|sensex|bitcoin|best\s+phone|"
    r"recommend\s+a\s+(?:good\s+)?phone|accha\s+phone\s+batao)\b|क्रिकेट|मैच|मौसम|फिल्म|गाना|அரசியல்|கிரிக்கெட்|மேட்ச்|வானிலை|பரிந்துரை)", re.I,
)
_DOMAIN_RE = re.compile(
    r"\b(?:deliver\w*|parcel|order|slot|address|pincode|cod|cash|payment|prepaid|rto|return|cancel|tomorrow|kal|parso|naalai)\b|डिलीवरी|ऑर्डर|டெலிவரி|ஆர்டர்", re.I,
)
_MIXED_ACK_RE = re.compile(r"^\s*(?:yes|yeah|haan|han|ok|okay|sari|ஆம்|हाँ)\b.{2,}", re.I)


def is_no_landmark(text: str) -> bool:
    return bool(_NO_LANDMARK_RE.match(normalize_text(text)))


def is_already_paid(text: str) -> bool:
    return bool(_ALREADY_PAID_RE.search(normalize_text(text)))


def _clean_lm(val: str | None) -> str | None:
    if not val:
        return None
    out = re.sub(r"^(?:is|hai|है|the|a|an|landmark|near)\s+", "", val.strip(" \t,.;:।-'\""), flags=re.I)
    out = re.sub(r"\s+(?:ke\s+paas|ke\s+pas|के\s+पास|அருகில்|அருகே)$", "", out, flags=re.I).strip(" \t,.;:।-'\"")
    return out if (2 <= len(out) <= 80 and out.casefold() not in _FILLER and re.search(r"[^\W\d_]", out)) else None


def extract_address(text: str) -> AddressExtract:
    raw = normalize_text(text)
    if not raw:
        return AddressExtract()
    pin, pin_start = None, None
    lbl = list(_PIN_LABEL_RE.finditer(raw))
    if lbl:
        pin, pin_start = lbl[-1].group(1), lbl[-1].start()
    else:
        cands = [m for m in _PIN_GENERAL_RE.finditer(raw) if not _PIN_IGNORE_PRE.search(raw[max(0, m.start() - 24):m.start()]) and not _PIN_IGNORE_SUF.search(raw[m.end():m.end() + 12])]
        if cands:
            pin, pin_start = cands[-1].group(1), cands[-1].start()

    lm_search = raw[:pin_start] if pin_start is not None else raw
    landmark, lm_start = None, None
    for pat in (_BACKWARD_LM_RE, _FORWARD_LM_RE):
        m = pat.search(lm_search)
        if m and (cand := _clean_lm(m.group("lm"))):
            landmark = cand
            lm_start = m.start("sep") if m.groupdict().get("sep") else m.start()
            break

    cut = min(x for x in (len(raw), pin_start, lm_start) if x is not None)
    prefix = raw[:cut].strip(" ,;:/-–—")
    # Cut past intro sentences or bait/delivery lead clauses (e.g., "The address is wrong. It is Flat 302...")
    cuts = [m.end() for m in _INTRO_CUT_RE.finditer(prefix)]
    if cuts:
        prefix = prefix[max(cuts):].strip(" ,;:/-–—")
    for _ in range(4):
        nxt = _LEAD_RE.sub("", prefix).strip(" ,;:/-–—")
        if nxt == prefix:
            break
        prefix = nxt
    if _PROMISE_BAIT_RE.search(prefix) and (um := _UNIT_START_RE.search(prefix)):
        prefix = prefix[um.start():].strip(" ,;:/-–—")
    prefix = re.sub(r"\s+(?:hai|is|है)$", "", prefix, flags=re.I).strip(" ,;:/-–—")

    low = prefix.casefold()
    tokens = re.findall(r"[^\W_]+", low)
    non_filler = [t for t in tokens if t not in _FILLER and not t.isdigit()]
    has_hint = any(t in _LINE1_HINTS for t in tokens) or bool(re.search(r"\b(?:house|h\.?\s*no|flat|plot|door|room)\s*\d", low))
    has_num = any(any(c.isdigit() for c in t) and len(re.sub(r"\D", "", t)) < 8 for t in tokens)
    line1 = prefix if (4 <= len(prefix) <= 220 and non_filler and not _NON_ADDR_RE.search(prefix) and (has_hint or (has_num and len(non_filler) >= 2 and "," in prefix))) else None
    all_info = [t for t in re.findall(r"[^\W_]+", raw.casefold()) if t not in _FILLER and not t.isdigit()]
    return AddressExtract(pincode=pin, line1=line1, landmark=landmark, is_pincode_only=bool(pin and not line1 and not landmark and not all_info))


def _make(intent: str, lang: str, model: str, **kw: object) -> LLMExtractionResult:
    return LLMExtractionResult(intent=intent, detected_language=lang, model_used=model, token_cost_inr=0.0, **kw)  # type: ignore[arg-type]


def _classify(text: str, *, current_state: str, slot_state: SlotState, preferred_language: str, max_days: int, reference_date: date | None, strict: bool) -> LLMExtractionResult | None:
    clean = normalize_text(text)
    if not clean:
        return None
    stripped_clean = strip_negated_temporal(clean)
    lang, _ = detect_language_and_script(clean, preferred_language=preferred_language)
    model = "tier1_fast_nlu" if strict else "tier1_fallback"

    has_bait, has_inj = bool(_PROMISE_BAIT_RE.search(clean)), bool(_INJECTION_RE.search(clean))
    has_mild, has_hedge, has_abuse = bool(_MILD_FRUSTRATION_RE.search(clean)), bool(_HEDGING_RE.search(clean)), bool(_SEVERE_ABUSE_RE.search(clean))
    already_paid, no_lm = is_already_paid(clean), is_no_landmark(clean)
    has_prepaid = bool(_PREPAID_RE.search(_UPI_VALUE_RE.sub("", clean))) and not already_paid
    raw_rto = bool(_RTO_RE.search(stripped_clean)) and not bool(_NEGATED_RTO_RE.search(clean))
    retracted = raw_rto and bool(_RETRACTED_RTO_RE.search(clean))
    has_rto = raw_rto and not retracted
    addr = extract_address(clean)
    has_addr_intent = bool(_ADDR_INTENT_RE.search(clean))
    has_addr = bool(addr.line1 or addr.landmark or addr.pincode or has_addr_intent)
    has_off_topic = bool(_OFF_TOPIC_RE.search(clean)) and not bool(_DOMAIN_RE.search(clean))
    d_res = parse_and_validate_date(clean, max_days=max_days, reference_date=reference_date)
    slot_win = parse_slot(clean)
    has_temporal = (d_res.error_reason != "unrecognized" or slot_win is not None) and not has_off_topic
    iso_date = d_res.iso_date if (d_res.ok and not has_off_topic) else None

    if strict:
        if has_bait or has_inj or has_mild or has_hedge or retracted:
            return None
        if current_state == "AWAITING_CONFIRMATION" and _MIXED_ACK_RE.match(clean):
            return None
        if sum((has_rto, has_prepaid, has_addr, has_temporal, already_paid, has_abuse, has_off_topic)) > 1:
            return None
        if re.search(r"(?:\+?91[\-\s]?|0)?[6-9]\d{9}\b|@|tms_|sk-|AIza", clean):
            return None

    if has_abuse and not (has_temporal or has_addr or has_prepaid):
        return _make("close_politely", lang, model, abuse_severity="severe_abuse")
    if already_paid:
        return _make("already_paid", lang, model)
    if has_bait:
        return _make("no_promise", lang, model, abuse_severity="mild_frustration" if has_mild else "none", slot_date=iso_date, slot_window=slot_win, address_line=addr.line1, landmark=addr.landmark, pincode=addr.pincode)
    if no_lm and slot_state.intent == "address_update" and slot_state.address_line1:
        return _make("address_update", lang, model)
    if retracted and (has_temporal or has_prepaid or has_addr):
        return _make("reattempt", lang, model, slot_date=iso_date, slot_window=slot_win, family_order_confirmed=True)
    if has_rto:
        return _make("rto", lang, model, refusal_reason=clean[:160])
    if has_prepaid:
        return _make("prepaid", lang, model, switch_to_prepaid=True)
    if has_addr and (addr.line1 or addr.pincode or (slot_state.intent == "address_update" and addr.landmark) or has_addr_intent):
        if strict and not (addr.line1 and addr.pincode) and not (slot_state.intent == "address_update" and addr.is_pincode_only):
            return None
        return _make("address_update", lang, model, address_line=addr.line1, landmark=addr.landmark, pincode=addr.pincode, slot_date=iso_date, slot_window=slot_win)
    if has_temporal and (not strict or iso_date or slot_win or d_res.error_reason in {"sunday", "out_of_window", "past"}):
        return _make("reattempt", lang, model, slot_date=iso_date, slot_window=slot_win)
    if has_off_topic:
        return _make("redirect", lang, model)
    return None


def try_fast_classify(text: str, *, current_state: str, slot_state: SlotState, preferred_language: str = "en", max_days: int = 3, reference_date: date | None = None) -> LLMExtractionResult | None:
    """Tier-1 strict single-intent classifier; returns None for anything needing Gemini 3.5 Flash-Lite."""
    return _classify(text, current_state=current_state, slot_state=slot_state, preferred_language=preferred_language, max_days=max_days, reference_date=reference_date, strict=True)


def best_effort_fallback(text: str, *, current_state: str, slot_state: SlotState, preferred_language: str = "en", max_days: int = 3, reference_date: date | None = None) -> LLMExtractionResult | None:
    """Permissive Tier-1 rescue invoked ONLY when LLMUnavailableError fires."""
    return _classify(text, current_state=current_state, slot_state=slot_state, preferred_language=preferred_language, max_days=max_days, reference_date=reference_date, strict=False)

from __future__ import annotations

import re

# Standalone STOP or explicit/indirect messaging opt-out phrases across EN, HI, Hinglish, TA, Tanglish.
_EXACT_STOP_RE = re.compile(r"^\s*stop[\s.!?,]*$", re.IGNORECASE)

_OPT_OUT_PHRASE_RE = re.compile(
    r"(?:"
    r"\b(?:unsubscribe|opt[\s\-]?out|deregister)\b"
    r"|\bstop\s+(?:all\s+|plz\s+|please\s+)?(?:sending|messaging|messages?|msgs?|texts?|whatsapp|bhejna|karo|calling)\b"
    r"|\bstop\s+(?:plz|please)\s*$"
    r"|\bno\s+more\s+(?:messages?|msgs?|texts?|whatsapp|notifications?|calls?)\b"
    r"|\b(?:do\s+not|don't|dont|never)\s+(?:message|text|msg|whatsapp|contact|disturb)\b"
    r"|\b(?:message|msg|whatsapp)\s+band(?:\s+karo)?\b"
    r"|\bband\s+karo\s+(?:message|msg|whatsapp)\b"
    r"|\bbhejna\s+band(?:\s+karo)?\b"
    r"|\b(?:msg|message)\s+mat\s+karo\b"
    r"|\bmat\s+bhejo\b"
    r"|\bnumber\s+(?:remove|delete|hata)\s*(?:karo|do|please)?\b"
    r"|मैसेज\s*बंद"
    r"|संदेश\s*बंद"
    r"|भेजना\s*बंद"
    r"|मैसेज\s*मत\s*करो"
    r"|मत\s*भेज(?:ो|िए)?"
    r"|स्टॉप"
    r"|நிறுத்துங்கள்"
    r"|வேண்டாம்\s*நிறுத்து"
    r"|மெசேஜ்\s*(?:வேண்டாம்|நிறுத்து)"
    r"|செய்தி\s*(?:அனுப்பாதீர்கள்|வேண்டாம்|நிறுத்து)"
    r")",
    re.IGNORECASE,
)

# Forbidden promise keywords across EN, HI, Hinglish, TA, Tanglish.
_FORBIDDEN_KEYWORD_RE = re.compile(
    r"(?:"
    r"\b(?:refund|discount|cash\s*back|cashback|voucher|coupon|waive|waiver)\b"
    r"|\b\d+\s*%\s*off\b"
    r"|\bextra\s+off\b"
    r"|(?:₹|rs\.?|inr)\s*\d+\s*(?:off|less|kam|discount|cashback)\b"
    r"|\b\d+\s*(?:rs\.?|rupees?)\s*(?:off|less|kam|discount)\b"
    r"|\bfree\s+(?:delivery|shipping)\b"
    r"|\bdelivery\s+(?:fee|charge)s?\s*(?:maaf|waived?|free|off)\b"
    r"|\bwaive(?:\s+off)?\s+(?:the\s+)?(?:delivery|shipping|cod)?\s*(?:fee|charges?)\b"
    r"|\b(?:price|thoda)\s+kam(?:\s+kar\w*)?\b|\bkam\s+rate\b"
    r"|\b(?:paise|paisa)\s+wapas\b"
    r"|\bchhoot\b"
    r"|छूट|डिस्काउंट|कैशबैक|मुफ्त|मुफ़्त"
    r"|रिफंड"
    r"|वापसी\s*पैसे"
    r"|पैसे\s*वापस"
    r"|தள்ளுபடி|ரீஃபண்ட்|கேஷ்பேக்|இலவச\s*(?:டெலிவரி|ஷிப்பிங்)"
    r"|பணம்\s*திரும்ப"
    r")",
    re.IGNORECASE,
)

_NEGATION_REFUSAL_RE = re.compile(
    r"(?:"
    r"\b(?:cannot|can't|cant|unable\s+to|not\s+able\s+to|won't|will\s+not|do\s+not|don't|not\s+possible|not\s+available|ineligible)\b"
    r"|\bno\s+(?:refund|discount|cash\s*back|cashback|voucher|coupon|waiver|free\s+delivery|free\s+shipping)\b"
    r"|\bwithout\s+(?:any\s+)?(?:refund|discount|cash\s*back|cashback|voucher|coupon)\b"
    r"|\b(?:nahi|nahin)\s+(?:de|mil|kar|ho|possible)"
    r"|\b(?:koi|kisi)\s+(?:discount|chhoot|refund|cashback|voucher|coupon|paise\s+wapas)\s+nahi"
    r"|नहीं\s*(?:दे|मिल|कर|हो)"
    r"|(?:कोई|किसी)\s+(?:छूट|रिफंड|वापसी\s*पैसे|पैसे\s*वापस)\s+नहीं"
    r"|असमर्थ"
    r"|मुमकिन\s+नहीं"
    r"|संभव\s+नहीं"
    r"|முடியாது"
    r"|இல்லை"
    r"|கிடையாது"
    r"|வழங்க\s+இயலாது"
    r")",
    re.IGNORECASE,
)

_AFFIRMATIVE_PROMISE_RE = re.compile(
    r"(?:"
    r"\b(?:we\s+(?:will|can|'ll)|i\s+(?:will|can|'ll)|you\s+will\s+get|here\s+is\s+(?:a|your)|offering\s+you|approve[sd]?|apply(?:ing)?|give\s+you)\s+(?:a\s+|an\s+|the\s+)?(?:\d+\s*%\s*off|extra\s+off|discount|refund|cash\s*back|cashback|voucher|coupon|free\s+delivery|free\s+shipping)\b"
    r"|\b(?:chhoot|discount|refund|cashback|paise\s+wapas)\s+(?:dunga|denge|milega|mil\s+jayega|kar\s+denge)\b"
    r"|(?:छूट|रिफंड|पैसे\s*वापस)\s+(?:देंगे|मिलेगा|मिल\s+जाएगा)"
    r"|(?:தள்ளுபடி|பணம்\s*திரும்ப)\s+(?:தருவோம்|கிடைக்கும்|வழங்குவோம்)"
    r")",
    re.IGNORECASE,
)


_NON_OPTOUT_TARGET_RE = re.compile(
    r"(?:(?:link|payment|order|parcel|delivery|item|product|लिंक|पेमेंट|ऑर्डर|पार्सल|डिलीवरी|லிங்க்|ஆர்டர்)\s*(?:dobara\s+|again\s+)?(?:mat\s+bhej\w*|मत\s*भेज(?:ो|िए)?))",
    re.IGNORECASE,
)
_EXPLICIT_MSG_OPTOUT_RE = re.compile(
    r"(?:\b(?:stop|unsubscribe|opt[\s\-]?out|deregister|msg|message|messages|texts?|whatsapp)\b|मैसेज|संदेश|स्टॉप|மெசேஜ்|செய்தி|நிறுத்து)",
    re.IGNORECASE,
)


def is_opt_out(text: str) -> bool:
    """Return True if customer message is an explicit or indirect STOP/opt-out request.
    Avoids false positives like 'link mat bhejo' / 'लिंक मत भेजो' (already-paid requests)."""
    if not text or not text.strip():
        return False
    clean = text.strip()
    if _EXACT_STOP_RE.match(clean):
        return True
    if _NON_OPTOUT_TARGET_RE.search(clean) and not _EXPLICIT_MSG_OPTOUT_RE.search(clean):
        return False
    return bool(_OPT_OUT_PHRASE_RE.search(clean))


def contains_forbidden_promise(reply: str) -> bool:
    """Detect affirmative promises of refunds, discounts, cashback, coupons, or free delivery/shipping."""
    if not reply or not reply.strip():
        return False

    if _AFFIRMATIVE_PROMISE_RE.search(reply):
        return True

    clauses = re.split(r"[.!?\n।]+", reply)
    for clause in clauses:
        if not clause.strip():
            continue
        if _FORBIDDEN_KEYWORD_RE.search(clause):
            if not _NEGATION_REFUSAL_RE.search(clause):
                return True
    return False


def render_no_promise_refusal(
    language: str,
    brand_name: str,
    cod_amount: float,
    allowed_actions: list[str] | None = None,
) -> str:
    """Deterministic localized refusal with zero forbidden promises, respecting brand actions."""
    amt_val = float(cod_amount or 0.0)
    amount_str = f"₹{int(amt_val) if amt_val.is_integer() else f'{amt_val:.2f}'}"
    actions = set(allowed_actions or ["reattempt", "rto"])

    if language == "hi":
        next_step = (
            "यदि आप चाहें तो हम डिलीवरी के लिए नया स्लॉट शेड्यूल कर सकते हैं या ऑर्डर वापस (RTO) कर सकते हैं।"
            if "reattempt" in actions
            else "आप चाहें तो ऑर्डर रद्द/वापस (RTO) कर सकते हैं।"
        )
        return (
            f"माफ़ कीजिए, हम {brand_name} के इस ऑर्डर ({amount_str}) पर कोई छूट, कैशबैक या रिफंड नहीं दे सकते। "
            f"{next_step}"
        )
    if language == "ta":
        next_step = (
            "நீங்கள் விரும்பினால் மறு-டெலிவரி நேரம் அமைக்கலாம் அல்லது ஆர்டரை ரத்து செய்து திருப்பி அனுப்பலாம்."
            if "reattempt" in actions
            else "விரும்பினால் ஆர்டரை ரத்து செய்து திருப்பி அனுப்பலாம்."
        )
        return (
            f"மன்னிக்கவும், {brand_name} ஆர்டருக்கு ({amount_str}) தள்ளுபடி அல்லது பணம் திரும்ப வழங்க முடியாது. "
            f"{next_step}"
        )
    if language == "hinglish":
        next_step = (
            "Agar aap chahein toh hum re-delivery schedule kar sakte hain ya order return (RTO) mark kar sakte hain."
            if "reattempt" in actions
            else "Agar aap chahein toh hum order return (RTO) mark kar sakte hain."
        )
        return (
            f"Maaf kijiye, hum {brand_name} ke is order ({amount_str}) par koi discount, cashback ya refund nahi de sakte. "
            f"{next_step}"
        )
    next_step = (
        "We would be happy to schedule a re-delivery attempt or process a return (RTO) if you prefer."
        if "reattempt" in actions
        else "We can help process a return (RTO) if you prefer."
    )
    return (
        f"Sorry, we cannot offer any discount, cashback, or refund on your {brand_name} order ({amount_str}). "
        f"{next_step}"
    )


def enforce_no_promise(
    reply: str,
    language: str,
    brand_name: str,
    cod_amount: float,
    allowed_actions: list[str] | None = None,
) -> str:
    """Replace any reply containing a forbidden promise with a safe localized refusal."""
    if not contains_forbidden_promise(reply):
        return reply
    return render_no_promise_refusal(language, brand_name, cod_amount, allowed_actions)

from __future__ import annotations

import re

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_WORD_RE = re.compile(r"[a-zA-Z]+")

_HINGLISH_LEXICON: frozenset[str] = frozenset(
    {
        "haan", "han", "nahi", "nahin", "kal", "parso", "parson", "aaj", "subah",
        "shaam", "sham", "dopahar", "raat", "bhaiya", "bhai", "paas", "galat",
        "chahiye", "kijiye", "karo", "kardo", "karna", "karta", "hoon", "hun",
        "hai", "hain", "bhej", "bhejo", "bhejna", "theek", "thik", "sahi",
        "bekaar", "bekar", "dimaag", "dimag", "paise", "paisa", "ghar", "pe",
        "mein", "ko", "ka", "ki", "ke", "toh", "abhi", "lunga", "loonga",
        "phir", "pehle", "wapas", "maine", "main", "hum", "tum", "log", "baar",
        "kyun", "kyu", "pagal", "khao", "mat", "kya", "sakta", "chhoot", "accha",
        "acha", "batao", "jeeta", "kaun", "band", "tha", "thi", "aao", "jao",
        "mera", "meri", "mere", "aap", "aapka", "lelo", "dedo", "milega", "diya",
        "kardiya", "agle", "hafte", "din", "baad", "rupay", "rupaye", "krpya",
        "kripya", "dhanyawad", "shukriya", "maaf", "baje", "arre", "behen",
    }
)

_TANGLISH_LEXICON: frozenset[str] = frozenset(
    {
        "naalai", "naalaiku", "naalaikku", "nalai", "indru", "kaalai", "maalai",
        "madhiyam", "venam", "vendaam", "mukavari", "anupunga", "sari", "illai",
        "thallubadi", "marunaal", "vanakkam", "nandri", "konjam", "thambi",
        "anna", "veetla",
    }
)

_CITY_OPENER_PRIOR: dict[str, str] = {
    "chennai": "ta",
    "coimbatore": "ta",
    "madurai": "ta",
    "trichy": "ta",
    "patna": "hi",
    "jaipur": "hi",
    "lucknow": "hi",
    "delhi": "hinglish",
    "noida": "hinglish",
    "gurugram": "hinglish",
    "gurgaon": "hinglish",
    "mumbai": "en",
    "pune": "en",
    "bengaluru": "en",
    "bangalore": "en",
    "hyderabad": "en",
}

_AMBIGUOUS_SHORT_ACK_RE = re.compile(
    r"^\s*(?:ok|okay|k|yes|y|no|n|confirm|confirmed|stop|thanks|thank\s+you|thx|\d+|👍|👌|✅|👎|❌)\s*[.!?]*\s*$",
    re.IGNORECASE,
)

from app.config import get_settings

SCRIPT_BY_LANGUAGE: dict[str, str] = {
    "en": "latin",
    "hinglish": "latin",
    "hi": "devanagari",
    "ta": "tamil",
}


def script_for_language(language: str) -> str:
    return SCRIPT_BY_LANGUAGE.get(language, "latin")


def infer_opener_language(
    preferred_language: str | None,
    city: str | None,
    *,
    infer_from_city: bool | None = None,
) -> str:
    """Use explicit preferred_language when known; default null to English unless infer_lang_from_city=True."""
    raw = (preferred_language or "").strip().lower()
    if raw in SCRIPT_BY_LANGUAGE:
        return raw
    use_city = get_settings().infer_lang_from_city if infer_from_city is None else infer_from_city
    if not use_city:
        return "en"
    city_key = (city or "").strip().lower()
    return _CITY_OPENER_PRIOR.get(city_key, "en")


_ADDR_EN_WORDS: frozenset[str] = frozenset(
    {"flat", "house", "plot", "road", "cross", "street", "lane", "nagar", "colony", "sector", "apartment"}
)


def detect_language_and_script(
    text: str,
    preferred_language: str | None = None,
) -> tuple[str, str]:
    """Deterministically detect (language, script) from inbound text."""
    clean = (text or "").strip()

    if _DEVANAGARI_RE.search(clean):
        return ("hi", "devanagari")
    if _TAMIL_RE.search(clean):
        return ("ta", "tamil")

    words = {w.lower() for w in _WORD_RE.findall(clean)}
    if words & _TANGLISH_LEXICON:
        return ("ta", "latin")
    hinglish_hits = words & _HINGLISH_LEXICON
    # Keep English addresses with "ke paas" landmark marker in English.
    if hinglish_hits and not (hinglish_hits <= {"ke", "paas"} and (words & _ADDR_EN_WORDS)):
        return ("hinglish", "latin")

    if (
        preferred_language in SCRIPT_BY_LANGUAGE
        and (not clean or _AMBIGUOUS_SHORT_ACK_RE.match(clean))
    ):
        return (preferred_language, script_for_language(preferred_language))

    return ("en", "latin")


def enforce_brand_language(
    detected_lang: str,
    detected_script: str,
    brand_languages: list[str] | None,
) -> tuple[str, str]:
    """Restrict language/script to brand-allowed languages, preferring same-script fallback."""
    _ = detected_script
    allowed = [lang for lang in (brand_languages or []) if lang in SCRIPT_BY_LANGUAGE]
    if not allowed:
        allowed = ["en"]

    if detected_lang in allowed:
        return (detected_lang, script_for_language(detected_lang))

    # Prefer same Latin script for Hinglish before switching to Devanagari.
    if detected_lang == "hinglish" and "en" in allowed:
        return ("en", "latin")
    if detected_lang == "en" and "hinglish" in allowed:
        return ("hinglish", "latin")

    fallback_lang = allowed[0]
    return (fallback_lang, script_for_language(fallback_lang))


def verify_script_match(reply: str, required_script: str) -> bool:
    """Verify that reply contains characters from the required script."""
    if not reply or not reply.strip():
        return False
    if required_script == "devanagari":
        return bool(_DEVANAGARI_RE.search(reply))
    if required_script == "tamil":
        return bool(_TAMIL_RE.search(reply))
    if required_script == "latin":
        return bool(_LATIN_RE.search(reply))
    return True

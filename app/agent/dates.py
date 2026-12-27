from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.safety.pii import to_ascii_digits

IST = ZoneInfo("Asia/Kolkata")


@dataclass
class DateValidationResult:
    ok: bool
    iso_date: str | None = None
    error_reason: str | None = None  # "sunday" | "out_of_window" | "past" | "unrecognized"
    valid_dates: list[str] = field(default_factory=list)


def normalize_text(text: str) -> str:
    """Normalize Unicode NFC, convert Devanagari/Tamil digits to ASCII, collapse whitespace."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", to_ascii_digits(str(text or "")))).strip()


_NEGATED_TEMPORAL_RE = re.compile(
    r"\b(?:not|no|never|skip)\s+(?:on\s+)?(?:today|tonight|tomorrow|tmrw|tmr|day\s+after\s+tomorrow|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|fri|sat|sun|"
    r"morning|mrng|afternoon|aftnoon|evening|evng|night)\b|"
    r"(?:\b(?:today|tomorrow|tmrw|aaj|aj|kal|parso|morning|mrng|afternoon|aftnoon|evening|evng|"
    r"subah|subh|dopahar|shaam|sham)\b|आज|कल|परसों|सुबह|दोपहर|शाम)\s*"
    r"(?:\b(?:nahi|nahin|nai|nhi|mat)\b|नहीं|नही|ना|मत)(?:\s+hai)?|"
    r"(?:இன்று|இன்றைக்கு|இன்னைக்கு|நாளை|நாளைக்கு|நாளை\s*மறுநாள்|காலை|மதியம்|மாலை|"
    r"\b(?:innaiki|naalai|kaalai|madhiyam|maalai)\b)\s*"
    r"(?:வேண்டாம்|வேண்டாங்க|இல்லை|இல்ல|\b(?:vendam|vendaam|illa|illai)\b)",
    flags=re.IGNORECASE,
)


def strip_negated_temporal(text: str) -> str:
    """Remove negated date/slot mentions so 'not today, tomorrow morning' resolves cleanly."""
    return re.sub(r"\s+", " ", _NEGATED_TEMPORAL_RE.sub(" ", normalize_text(text))).strip()


def get_ist_today(reference_date: date | None = None) -> date:
    """Return today's date strictly in Asia/Kolkata IST (verified live against TMS)."""
    if reference_date is not None:
        return reference_date
    return datetime.now(IST).date()


def valid_reschedule_dates(
    max_days: int = 3,
    reference_date: date | None = None,
) -> list[date]:
    """Return valid non-Sunday dates in [today .. today + min(max_days, 3)] IST."""
    today = get_ist_today(reference_date)
    capped = max(1, min(int(max_days), 3))
    return [
        today + timedelta(days=offset)
        for offset in range(0, capped + 1)
        if (today + timedelta(days=offset)).weekday() != 6
    ]


_MONTH_WORDS: list[tuple[int, list[str]]] = [
    (1, ["january", "jan", "जनवरी", "ஜனவரி"]),
    (2, ["february", "feb", "फ़रवरी", "फरवरी", "பிப்ரவரி"]),
    (3, ["march", "mar", "मार्च", "மார்ச்"]),
    (4, ["april", "apr", "अप्रैल", "ஏப்ரல்"]),
    (5, ["may", "मई", "மே"]),
    (6, ["june", "jun", "जून", "ஜூன்"]),
    (7, ["july", "jul", "जुलाई", "ஜூலை"]),
    (8, ["august", "aug", "अगस्त", "ஆகஸ்ட்"]),
    (9, ["september", "sept", "sep", "सितंबर", "सितम्बर", "செப்டம்பர்"]),
    (10, ["october", "oct", "अक्टूबर", "அக்டோபர்"]),
    (11, ["november", "nov", "नवंबर", "நவம்பர்"]),
    (12, ["december", "dec", "दिसंबर", "திசம்பர்", "டிசம்பர்"]),
]
_MONTH_LOOKUP: dict[str, int] = {
    w.casefold(): num for num, words in _MONTH_WORDS for w in words
}
_MONTH_ALT = "|".join(sorted((re.escape(k) for k in _MONTH_LOOKUP), key=len, reverse=True))
# Prevent matching "Flat 12/3" or "Plot 9-11" house numbers as DD/MM calendar dates.
_HOUSE_NUM_PREFIX_RE = re.compile(
    r"(?:\b(?:flat|house|h\.?\s*no\.?|plot|door|room|no\.?|unit|apt|block|sector|shop|gali|lane|cross)|मकान|फ्लैट|வீட்டு)\s*#?\s*$",
    re.IGNORECASE,
)

_WEEKDAY_MAP: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"\b(?:monday|mon|somvar|somwar|thingal\w*)\b|सोमवार|திங்கட்கிழமை|திங்கள்", re.IGNORECASE), 0),
    (re.compile(r"\b(?:tuesday|tue|tues|mangalvar|mangalwar|sevvai\w*)\b|मंगलवार|செவ்வாய்க்கிழமை|செவ்வாய்", re.IGNORECASE), 1),
    (re.compile(r"\b(?:wednesday|wed|budhvar|budhwar|budhan\w*|buthan\w*)\b|बुधवार|புதன்கிழமை|புதன்", re.IGNORECASE), 2),
    (re.compile(r"\b(?:thursday|thu|thur|thurs|guruvar|guruwar|veervar|viyazhan\w*)\b|गुरुवार|बृहस्पतिवार|வியாழக்கிழமை|வியாழன்", re.IGNORECASE), 3),
    (re.compile(r"\b(?:friday|fri|shukravar|shukrawar|velli\w*)\b|शुक्रवार|வெள்ளிக்கிழமை|வெள்ளி", re.IGNORECASE), 4),
    (re.compile(r"\b(?:saturday|sat|shanivar|shanivaar|sani\w*)\b|शनिवार|சனிக்கிழமை|சனி", re.IGNORECASE), 5),
    (re.compile(r"\b(?:sunday|sun|ravivar|raviwar|itvar|itwaar|nyayiru|gnayiru)\b|रविवार|इतवार|ஞாயிற்றுக்கிழமை|ஞாயிறு", re.IGNORECASE), 6),
]

_ISO_DATE_RE = re.compile(r"\b(20\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})\b")
_DMY_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?(?!\d)")
_DAY_MONTH_RE = re.compile(
    rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({_MONTH_ALT})(?:\s*,?\s*(20\d{{2}}))?",
    re.IGNORECASE,
)
_MONTH_DAY_RE = re.compile(
    rf"({_MONTH_ALT})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,?\s*(20\d{{2}}))?",
    re.IGNORECASE,
)
_TARIKH_RE = re.compile(r"(?<!\d)(\d{1,2})\s*(?:tarikh|tarik|तारीख|தேதி)", re.IGNORECASE)
_IN_N_DAYS_RE = re.compile(
    r"(?:\b(?:in|after|within)\s+(\d{1,2})\s+days?\b"
    r"|(?<!\d)(\d{1,2})\s*(?:days?|din|दिन|நாட்கள்|நாள்)\s*(?:baad|bad|बाद|later|after|கழித்து|பிறகு))",
    re.IGNORECASE,
)
_NEXT_WEEK_RE = re.compile(
    r"(?:\b(?:next\s+week|agle\s+hafte|agla\s+hafta|next\s+month|agle\s+mahine)\b"
    r"|अगले\s*(?:हफ्ते|हफ़्ते|सप्ताह|महीने)|அடுத்த\s*(?:வாரம்|மாதம்))",
    re.IGNORECASE,
)
_PAST_RE = re.compile(
    r"(?:\b(?:yesterday|last\s+week|pichhle|beeta\s+kal)\b|बीता\s+कल|पिछले|நேற்று)",
    re.IGNORECASE,
)
_DAY_AFTER_RE = re.compile(
    r"(?:\b(?:day\s+after\s+(?:tomorrow|tmrw|tomorow)|overmorrow|parso|parson|parsoo|marunaal\w*|naalai\w*\s+marunaal|nalai\s+marunaal)\b"
    r"|परसों|परसो|நாளை\s*மறு\s*நாள்|நாளைக்கு\s*மறு\s*நாள்|மறுநாள்)",
    re.IGNORECASE,
)
_TOMORROW_RE = re.compile(
    r"(?:\b(?:tomorrow|tomorow|tommorow|tmrw|tmr|kal|kl|naalai|naalaiku|naalaikku|nalai)\b|कल|நாளைக்கு|நாளை)",
    re.IGNORECASE,
)
_TODAY_RE = re.compile(
    r"(?:\b(?:today|tonight|aaj|aj|indru|innaiki|innaiku|innikku)\b|आज|இன்று|இன்றைக்கு|இன்னைக்கு)",
    re.IGNORECASE,
)
_NEXT_MARKER_RE = re.compile(r"\b(?:next|agle|agla|agli)\b|अगले|अगला|அடுத்த", re.IGNORECASE)


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _roll_year_if_needed(d: date | None, today: date, month: int, day: int, has_year: bool) -> date | None:
    if d and not has_year and d < today - timedelta(days=1) and today.month == 12 and month <= 2:
        return _safe_date(today.year + 1, month, day)
    return d


def _parse_explicit_date(clean: str, today: date) -> date | None:
    iso_m = _ISO_DATE_RE.search(clean)
    if iso_m:
        return _safe_date(int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3)))

    for m in _DMY_DATE_RE.finditer(clean):
        prefix = clean[max(0, m.start() - 18):m.start()]
        if _HOUSE_NUM_PREFIX_RE.search(prefix):
            continue
        day, month = int(m.group(1)), int(m.group(2))
        if not (1 <= month <= 12 and 1 <= day <= 31):
            continue
        year_raw = m.group(3)
        year = int(year_raw) if year_raw else today.year
        if year < 100:
            year += 2000
        d = _roll_year_if_needed(_safe_date(year, month, day), today, month, day, bool(year_raw))
        if d:
            return d

    m_dm = _DAY_MONTH_RE.search(clean)
    if m_dm:
        day, month = int(m_dm.group(1)), _MONTH_LOOKUP.get(m_dm.group(2).casefold())
        year = int(m_dm.group(3)) if m_dm.group(3) else today.year
        if month:
            return _roll_year_if_needed(_safe_date(year, month, day), today, month, day, bool(m_dm.group(3)))

    m_md = _MONTH_DAY_RE.search(clean)
    if m_md:
        month, day = _MONTH_LOOKUP.get(m_md.group(1).casefold()), int(m_md.group(2))
        year = int(m_md.group(3)) if m_md.group(3) else today.year
        if month:
            return _roll_year_if_needed(_safe_date(year, month, day), today, month, day, bool(m_md.group(3)))

    m_t = _TARIKH_RE.search(clean)
    if m_t:
        day = int(m_t.group(1))
        d = _safe_date(today.year, today.month, day)
        if d and d < today:
            nxt_month = (today.month % 12) + 1
            nxt_year = today.year + (1 if today.month == 12 else 0)
            d = _safe_date(nxt_year, nxt_month, day) or d
        return d

    return None


def parse_and_validate_date(
    text: str,
    *,
    explicit_iso: str | None = None,
    max_days: int = 3,
    reference_date: date | None = None,
) -> DateValidationResult:
    """Parse EN/HI/Hinglish/TA/Tanglish date phrase (negation-stripped, Unicode digits)
    and validate strictly against IST window [today .. today+max_days] with no Sundays."""
    today = get_ist_today(reference_date)
    capped = max(1, min(int(max_days), 3))
    max_allowed = today + timedelta(days=capped)
    valid_isos = [d.isoformat() for d in valid_reschedule_dates(capped, reference_date=today)]

    target_date: date | None = None
    if explicit_iso:
        try:
            target_date = date.fromisoformat(to_ascii_digits(explicit_iso).strip())
        except ValueError:
            target_date = None

    clean = strip_negated_temporal(text)
    if target_date is None and clean:
        target_date = _parse_explicit_date(clean, today)

    if target_date is None and clean:
        if _PAST_RE.search(clean):
            return DateValidationResult(ok=False, error_reason="past", valid_dates=valid_isos)
        if _NEXT_WEEK_RE.search(clean):
            return DateValidationResult(ok=False, error_reason="out_of_window", valid_dates=valid_isos)

        n_days_m = _IN_N_DAYS_RE.search(clean)
        if n_days_m:
            raw_n = next(g for g in n_days_m.groups() if g is not None)
            target_date = today + timedelta(days=int(raw_n))
        elif _DAY_AFTER_RE.search(clean):
            target_date = today + timedelta(days=2)
        elif _TOMORROW_RE.search(clean):
            target_date = today + timedelta(days=1)
        elif _TODAY_RE.search(clean):
            target_date = today
        else:
            for pattern, weekday_idx in _WEEKDAY_MAP:
                if pattern.search(clean):
                    delta = (weekday_idx - today.weekday()) % 7
                    if delta == 0 and _NEXT_MARKER_RE.search(clean):
                        delta = 7
                    target_date = today + timedelta(days=delta)
                    break

    if target_date is None:
        return DateValidationResult(ok=False, error_reason="unrecognized", valid_dates=valid_isos)
    if target_date < today:
        return DateValidationResult(ok=False, error_reason="past", valid_dates=valid_isos)
    if target_date.weekday() == 6:
        return DateValidationResult(ok=False, error_reason="sunday", valid_dates=valid_isos)
    if target_date > max_allowed:
        return DateValidationResult(ok=False, error_reason="out_of_window", valid_dates=valid_isos)

    return DateValidationResult(
        ok=True,
        iso_date=target_date.isoformat(),
        error_reason=None,
        valid_dates=valid_isos,
    )


_SLOT_PATTERNS: dict[str, re.Pattern[str]] = {
    "morning": re.compile(
        r"(?:\b(?:morning|morn|mrng|mornng|subah|subha|subh|subeh|saver[ae]|sawere|kaalai\w*|before\s*12)\b"
        r"|सुबह|सवेरे|प्रातः|காலை|காலையில்|அதிகாலை)",
        re.IGNORECASE,
    ),
    "afternoon": re.compile(
        r"(?:\b(?:afternoon|after\s*noon|aftnoon|aftrnoon|noon|post[\s-]?lunch|dopahar|dopehar|dupahar|dophr|dophar|madhiyam\w*|mathiyam)\b"
        r"|दोपहर|दुपहर|மதியம்|மத்தியானம்|நண்பகல்)",
        re.IGNORECASE,
    ),
    "evening": re.compile(
        r"(?:\b(?:evening|eve|evng|evning|night|tonight|shaam|sham|shyaam|raat|maalai\w*|saayangaalam|iravu|after\s*[45678]\s*(?:pm)?)\b"
        r"|शाम|संध्या|रात|மாலை|மாலையில்|சாயங்காலம்|இரவு)",
        re.IGNORECASE,
    ),
}
_CLOCK_AMPM_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)\b", re.IGNORECASE)
_CLOCK_24H_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_CLOCK_INDIAN_RE = re.compile(r"\b(\d{1,2})\s*(?:baje|o'?clock|बजे|மணிக்கு|மணி)", re.IGNORECASE)


def _hour24_to_slot(hour24: int) -> str | None:
    if 4 <= hour24 < 12:
        return "morning"
    if 12 <= hour24 < 16:
        return "afternoon"
    if 16 <= hour24 <= 23:
        return "evening"
    return None


def parse_slot(text: str) -> str | None:
    """Extract canonical slot (morning | afternoon | evening) after stripping negated phrases.
    Supports AM/PM, 24h clocks (17:00), multilingual keywords, and Indian clocks (10 baje, 6 மணிக்கு)."""
    clean = strip_negated_temporal(text)
    if not clean:
        return None
    lowered = clean.casefold()

    m_ampm = _CLOCK_AMPM_RE.search(lowered)
    if m_ampm:
        raw_hr = int(m_ampm.group(1))
        is_pm = m_ampm.group(3).startswith("p")
        hr24 = (12 if is_pm else 0) if raw_hr == 12 else (raw_hr % 12) + (12 if is_pm else 0)
        slot = _hour24_to_slot(hr24)
        if slot:
            return slot

    m_24 = _CLOCK_24H_RE.search(lowered)
    if m_24:
        slot = _hour24_to_slot(int(m_24.group(1)))
        if slot:
            return slot

    candidates: list[tuple[int, int, str]] = []
    for slot_name, pat in _SLOT_PATTERNS.items():
        m = pat.search(lowered)
        if m:
            candidates.append((m.start(), -len(m.group(0)), slot_name))
    if candidates:
        candidates.sort()
        return candidates[0][2]

    m_ind = _CLOCK_INDIAN_RE.search(lowered)
    if m_ind:
        hr = int(m_ind.group(1))
        if 7 <= hr <= 11:
            return "morning"
        if hr == 12 or 1 <= hr <= 3:
            return "afternoon"
        if 4 <= hr <= 10 or 16 <= hr <= 23:
            return "evening"

    return None

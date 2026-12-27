from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


@dataclass
class DateValidationResult:
    ok: bool
    iso_date: str | None = None
    error_reason: str | None = None  # "sunday" | "out_of_window" | "past" | "unrecognized"
    valid_dates: list[str] = field(default_factory=list)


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
    out: list[date] = []
    for offset in range(0, capped + 1):
        candidate = today + timedelta(days=offset)
        if candidate.weekday() != 6:
            out.append(candidate)
    return out


_WEEKDAY_MAP: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"\b(?:monday|mon|somvar|somwar)\b|सोमवार|திங்கள்", re.IGNORECASE), 0),
    (re.compile(r"\b(?:tuesday|tue|tues|mangalvar|mangalwar)\b|मंगलवार|செவ்வாய்", re.IGNORECASE), 1),
    (re.compile(r"\b(?:wednesday|wed|budhvar|budhwar)\b|बुधवार|புதன்", re.IGNORECASE), 2),
    (re.compile(r"\b(?:thursday|thu|thurs|guruvar|guruwar|brihaspativar)\b|गुरुवार|बृहस्पतिवार|வியாழன்", re.IGNORECASE), 3),
    (re.compile(r"\b(?:friday|fri|shukravar|shukrawar)\b|शुक्रवार|வெள்ளி", re.IGNORECASE), 4),
    (re.compile(r"\b(?:saturday|sat|shanivar|shaniwar)\b|शनिवार|சனி", re.IGNORECASE), 5),
    (re.compile(r"\b(?:sunday|sun|ravivar|raviwar|itwar)\b|रविवार|इतवार|ஞாயிறு|ஞாயிற்றுக்கிழமை", re.IGNORECASE), 6),
]

_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b")
_DMY_DATE_RE = re.compile(r"\b(\d{1,2})[/\-](\d{1,2})[/\-](20\d{2})\b")
_IN_N_DAYS_RE = re.compile(
    r"(?:\bin\s+(\d+)\s+days?\b|\b(\d+)\s+din\s+baad\b|(\d+)\s+दिन\s+बाद|(\d+)\s+நாட்களில்)",
    re.IGNORECASE,
)
_NEXT_WEEK_RE = re.compile(
    r"(?:\b(?:next\s+week|agle\s+hafte|next\s+month)\b|अगले\s+हफ्ते|अगले\s+सप्ताह|அடுத்த\s+வாரம்)",
    re.IGNORECASE,
)
_PAST_RE = re.compile(
    r"(?:\b(?:yesterday|last\s+week|pichhle|beeta\s+kal)\b|बीता\s+कल|पिछले|நேற்று)",
    re.IGNORECASE,
)
_DAY_AFTER_RE = re.compile(
    r"(?:\b(?:day\s+after\s+tomorrow|parso|parson|marunaal|naalai\s+marunaal)\b|परसों|நாளை\s+மறுநாள்)",
    re.IGNORECASE,
)
_TOMORROW_RE = re.compile(
    r"(?:\b(?:tomorrow|tmrw|kal|naalai|naalaiku|naalaikku|nalai)\b|कल|நாளை)",
    re.IGNORECASE,
)
_TODAY_RE = re.compile(
    r"(?:\b(?:today|aaj|indru)\b|आज|இன்று)",
    re.IGNORECASE,
)


def parse_and_validate_date(
    text: str,
    *,
    explicit_iso: str | None = None,
    max_days: int = 3,
    reference_date: date | None = None,
) -> DateValidationResult:
    """Parse EN/HI/Hinglish/TA/Tanglish date phrase and validate against IST window + no Sundays."""
    today = get_ist_today(reference_date)
    capped = max(1, min(int(max_days), 3))
    max_allowed = today + timedelta(days=capped)
    valid_isos = [d.isoformat() for d in valid_reschedule_dates(capped, reference_date=today)]

    target_date: date | None = None

    if explicit_iso:
        try:
            target_date = date.fromisoformat(explicit_iso.strip())
        except ValueError:
            target_date = None

    clean = (text or "").strip()

    if target_date is None and clean:
        iso_m = _ISO_DATE_RE.search(clean)
        if iso_m:
            try:
                target_date = date(int(iso_m.group(1)), int(iso_m.group(2)), int(iso_m.group(3)))
            except ValueError:
                target_date = None

    if target_date is None and clean:
        dmy_m = _DMY_DATE_RE.search(clean)
        if dmy_m:
            try:
                target_date = date(int(dmy_m.group(3)), int(dmy_m.group(2)), int(dmy_m.group(1)))
            except ValueError:
                target_date = None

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
                    if delta == 0 and "next" in clean.lower():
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


_MORNING_RE = re.compile(
    r"(?:\b(?:morning|subah|mrng|kaalai)\b|सुबह|सवेरे|காலை|\bbefore\s*12\b)",
    re.IGNORECASE,
)
_AFTERNOON_RE = re.compile(
    r"(?:\b(?:afternoon|dopahar|noon|madhiyam)\b|दोपहर|மதியம்)",
    re.IGNORECASE,
)
_EVENING_RE = re.compile(
    r"(?:\b(?:evening|shaam|sham|eve|night|raat|maalai)\b|शाम|रात|மாலை|\bafter\s*[45678]\s*(?:pm)?\b)",
    re.IGNORECASE,
)
_CLOCK_AMPM_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", re.IGNORECASE)
_CLOCK_BAJE_RE = re.compile(r"\b(\d{1,2})(?::\d{2})?\s*(?:baje|o'?clock)\b", re.IGNORECASE)


def parse_slot(text: str) -> str | None:
    """Extract canonical slot (morning | afternoon | evening) from multilingual text & clock times."""
    clean = (text or "").strip()
    if not clean:
        return None
    if _MORNING_RE.search(clean):
        return "morning"
    if _AFTERNOON_RE.search(clean):
        return "afternoon"
    if _EVENING_RE.search(clean):
        return "evening"

    m = _CLOCK_AMPM_RE.search(clean)
    if m:
        hr = int(m.group(1))
        mer = m.group(3).lower()
        if mer == "am" and 6 <= hr <= 11:
            return "morning"
        if mer == "pm":
            if hr == 12 or 1 <= hr <= 4:
                return "afternoon"
            if 5 <= hr <= 10:
                return "evening"

    b = _CLOCK_BAJE_RE.search(clean)
    if b:
        hr = int(b.group(1))
        if 8 <= hr <= 11:
            return "morning"
        if 12 == hr or 1 <= hr <= 4:
            return "afternoon"
        if 5 <= hr <= 9:
            return "evening"

    return None

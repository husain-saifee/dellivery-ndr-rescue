from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agent.dates import get_ist_today

_YES_EMOJIS = ("👍", "👌", "✅", "✔", "☑", "🙏")
_NO_EMOJIS = ("👎", "❌", "✖", "🚫")

_FAST_YES_RE = re.compile(
    r"^\s*(?:"
    r"yes(?:\s*,?\s*(?:correct|please|confirm|proceed|go\s+ahead|it\s+is|that's\s+right|thanks|thank\s+you|ji))?"
    r"|yeah|yep|yup|sure|ok|okay|k|correct|confirm(?:ed)?|go\s+ahead|proceed|done|agreed|looks\s+good|all\s+good"
    r"|haan(?:\s*,?\s*(?:ji|bhaiya|bhai|sahi\s+hai|theek\s+hai|thik\s+hai|kar\s+do|kar\s+dijiye|bhej\s+do|kardo))?"
    r"|han(?:\s*,?\s*(?:sahi\s+hai|theek\s+hai|kar\s+do))?"
    r"|ji\s+haan|sahi\s+hai|theek\s+hai|thik\s+hai|kar\s+do|kar\s+dijiye|kardo"
    r"|sari|aam|aamam"
    r"|हाँ(?:\s*,?\s*(?:जी|सही\s+है|ठीक\s+है|कर\s+दीजिए|कर\s+दो))?|जी\s+हाँ|सही\s+है|ठीक\s+है"
    r"|ஆம்(?:\s*,?\s*(?:சரி|செய்யுங்கள்))?|ஆமாம்(?:\s*,?\s*சரி)?|சரி"
    r")[\s.!?।,]*$",
    re.IGNORECASE,
)

_FAST_NO_RE = re.compile(
    r"^\s*(?:"
    r"no|nope|nah|wrong|incorrect|not\s+correct|nahi|nahin|galat|galat\s+hai"
    r"|illai|thavaru"
    r"|नहीं|गलत|गलत\s+है"
    r"|இல்லை|தவறு"
    r")[\s.!?।,]*$",
    re.IGNORECASE,
)


def fast_confirm_intent(text: str) -> Literal["confirm_yes", "confirm_no"] | None:
    """System 1 deterministic fast-path for 1-word/emoji confirmations in AWAITING_CONFIRMATION."""
    clean = (text or "").strip()
    if not clean:
        return None
    stripped_emoji = clean.strip(" \t\n\r.!?,")
    if stripped_emoji in _YES_EMOJIS:
        return "confirm_yes"
    if stripped_emoji in _NO_EMOJIS:
        return "confirm_no"
    if _FAST_YES_RE.match(clean):
        return "confirm_yes"
    if _FAST_NO_RE.match(clean):
        return "confirm_no"
    return None


class SlotState(BaseModel):
    """Typed multi-turn slot state. Raw address_line1/landmark NEVER enter LLM prompts."""

    intent: Literal["reattempt", "address_update", "prepaid", "rto", "none"] = "none"
    reattempt_date: str | None = None
    reattempt_slot: Literal["morning", "afternoon", "evening"] | None = None
    address_line1: str | None = None
    address_landmark: str | None = None
    address_pincode: str | None = None
    address_city: str | None = None
    pincode_verified: bool = False
    landmark_asked: bool = False
    landmark_skipped: bool = False
    switch_to_prepaid: bool = False
    rto_reason: str | None = None
    not_ordered_probed: bool = False
    awaiting_confirmation: bool = False
    follow_up_reattempt: dict[str, str] | None = Field(default=None)

    def to_llm_summary(self) -> dict[str, Any]:
        """PII-free summary safe to pass into Turn N+1 LLM prompts."""
        return {
            "intent": self.intent,
            "reattempt_date": self.reattempt_date,
            "reattempt_slot": self.reattempt_slot,
            "has_address_line1": bool(self.address_line1),
            "has_landmark": bool(self.address_landmark),
            "landmark_asked": self.landmark_asked,
            "landmark_skipped": self.landmark_skipped,
            "address_pincode": self.address_pincode,
            "pincode_verified": self.pincode_verified,
            "address_city": self.address_city,
            "switch_to_prepaid": self.switch_to_prepaid,
            "not_ordered_probed": self.not_ordered_probed,
            "awaiting_confirmation": self.awaiting_confirmation,
            "follow_up_reattempt": self.follow_up_reattempt,
        }


def build_ist_calendar_table(
    max_days: int = 3,
    *,
    reference_date: date | None = None,
) -> str:
    """Pre-compute IST calendar relative to request time so the LLM never does date math."""
    today = get_ist_today(reference_date)
    capped = max(1, min(int(max_days), 3))
    lines: list[str] = [f"CURRENT_IST_DATE: {today.isoformat()} ({today.strftime('%A')})"]
    for offset in range(0, capped + 2):
        d = today + timedelta(days=offset)
        weekday = d.strftime("%A")
        hint = ""
        if offset == 0:
            hint = " [today / aaj / indru]"
        elif offset == 1:
            hint = " [tomorrow / kal / naalai]"
        elif offset == 2:
            hint = " [day after tomorrow / parso / naalai marunaal]"
        elif offset == 3:
            hint = " [+3 days]"
        else:
            hint = f" [+{offset} days]"

        if d.weekday() == 6:
            status = "BLOCKED (Sunday)"
        elif offset > capped:
            status = f"BLOCKED (>{capped} days ahead)"
        else:
            status = "ALLOWED"
        lines.append(f"- {d.isoformat()} ({weekday}){hint} -> {status}")
    return "\n".join(lines)

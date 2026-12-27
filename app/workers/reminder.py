from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.orchestrator import send_reminder_or_escalate
from app.config import get_settings
from app.db.models import Conversation, utcnow

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

_ACTIVE_REMINDER_STATES: tuple[str, ...] = ("COLLECTING", "AWAITING_CONFIRMATION")


def _as_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return utcnow()
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_ist_quiet_hours(dt_utc: datetime) -> bool:
    """Return True during Indian DND quiet hours (21:00–09:00 IST)."""
    ist_hour = _as_utc(dt_utc).astimezone(IST).hour
    return ist_hour >= 21 or ist_hour < 9


async def run_reminder_sweep(
    db: Session,
    *,
    now: datetime | None = None,
    enforce_quiet_hours: bool | None = None,
) -> dict[str, int]:
    """Sweep eligible live conversations for 1 reminder or voice escalation.
    Strictly filters source='live' so eval conversations/keys are never touched."""
    settings = get_settings()
    current = _as_utc(now) if now is not None else utcnow()
    check_quiet = settings.respect_quiet_hours if enforce_quiet_hours is None else enforce_quiet_hours
    if check_quiet and is_ist_quiet_hours(current):
        return {"checked": 0, "reminded": 0, "escalated": 0, "deferred_quiet_hours": 1}

    reminder_delay = int(settings.reminder_delay_seconds)
    escalation_delay = int(settings.reminder_escalation_delay_seconds)

    stmt = select(Conversation).where(
        Conversation.source == "live",
        Conversation.opted_out.is_(False),
        Conversation.human_takeover.is_(False),
        Conversation.state.in_(_ACTIVE_REMINDER_STATES),
    )
    candidates = list(db.scalars(stmt).all())

    reminded = 0
    escalated = 0

    for conv in candidates:
        last_at = _as_utc(conv.last_message_at)
        age_seconds = (current - last_at).total_seconds()
        count = int(conv.reminder_count or 0)

        if count == 0 and age_seconds >= reminder_delay:
            res = await send_reminder_or_escalate(db, conv)
            if res.get("action") == "reminded":
                reminded += 1
        elif count == 1 and age_seconds >= escalation_delay:
            res = await send_reminder_or_escalate(db, conv, force_escalate=True)
            if res.get("action") == "escalated":
                escalated += 1

    return {"checked": len(candidates), "reminded": reminded, "escalated": escalated}


async def reminder_worker_loop(
    session_factory: sessionmaker[Session] | Callable[[], Session],
    *,
    interval_seconds: float = 30.0,
) -> None:
    """Periodic background sweep loop (only started when ENABLE_BACKGROUND_WORKERS=true)."""
    logger.info("Reminder worker started (interval=%.1fs)", interval_seconds)
    try:
        while True:
            try:
                with session_factory() as db:
                    await run_reminder_sweep(db)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover
                logger.warning("Reminder sweep error: %s", type(exc).__name__)
            await asyncio.sleep(interval_seconds)
    except asyncio.CancelledError:
        logger.info("Reminder worker stopped")
        raise

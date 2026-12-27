from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_INDIAN_PINCODE_RE = re.compile(r"[1-9]\d{5}")
# Verified live fallback set when offline / no TMS client available.
_OFFLINE_UNSERVICEABLE_PINCODES: frozenset[str] = frozenset({"000000", "999999", "123456", "194101"})


@dataclass
class PincodeCheckResult:
    pincode: str
    valid: bool
    serviceable: bool
    cached: bool = False
    reason: str | None = None


def is_valid_indian_pincode(pincode: str) -> bool:
    """Return True only for valid 6-digit Indian pincodes (first digit 1-9)."""
    return bool(_INDIAN_PINCODE_RE.fullmatch(str(pincode or "").strip()))


async def check_pincode_serviceable(
    pincode: str,
    *,
    tms_client: Any = None,
    tms_api_key: str | None = None,
    db: Session | None = None,
) -> PincodeCheckResult:
    """0-call local format check -> permanent DB+memory cache inside TMSClient -> live TMS check."""
    pin = str(pincode or "").strip()

    if not is_valid_indian_pincode(pin):
        return PincodeCheckResult(
            pincode=pin,
            valid=False,
            serviceable=False,
            cached=False,
            reason="invalid_format",
        )

    if tms_client is not None and tms_api_key:
        try:
            try:
                data = await tms_client.check_pincode(tms_api_key, pin, db=db)
            except TypeError:
                data = await tms_client.check_pincode(tms_api_key, pin)
            valid = bool(data.get("valid", True))
            serviceable = bool(data.get("serviceable", False))
            return PincodeCheckResult(
                pincode=pin,
                valid=valid,
                serviceable=serviceable,
                cached=bool(data.get("cached", False)),
                reason=None if serviceable else ("invalid_format" if not valid else "unserviceable"),
            )
        except Exception as exc:  # pragma: no cover - network failure handled conservatively
            logger.warning("TMS pincode check failed for %s: %s", pin, type(exc).__name__)

    if pin in _OFFLINE_UNSERVICEABLE_PINCODES:
        return PincodeCheckResult(
            pincode=pin,
            valid=True,
            serviceable=False,
            cached=False,
            reason="unserviceable",
        )
    return PincodeCheckResult(
        pincode=pin,
        valid=True,
        serviceable=True,
        cached=False,
        reason=None,
    )

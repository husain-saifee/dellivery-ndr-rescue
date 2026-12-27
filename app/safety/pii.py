from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict
from typing import Any

_LOCK = threading.RLock()
_MAX_REGISTRY_ENTRIES = 10_000
_SENSITIVE_SECRETS: OrderedDict[str, str] = OrderedDict()
_SECRETS_RE: re.Pattern[str] | None = None

_UNICODE_DIGIT_MAP = str.maketrans(
    "०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯",
    "01234567890123456789",
)


def to_ascii_digits(text: str) -> str:
    """Convert Devanagari (०-९) and Tamil (௦-௯) digits to ASCII 0-9."""
    return str(text or "").translate(_UNICODE_DIGIT_MAP)


# UPI IDs (checked before phone/email so 9876543210@ybl masks cleanly as [UPI_ID]).
_UPI_ID_RE = re.compile(
    r"\b[A-Za-z0-9._\-]{2,}@(?:ok(?:axis|hdfcbank|icici|sbi)|ybl|ibl|axl|paytm|upi|apl|fbl|waicici|wahdfcbank|kotak|pingpay|indus|barodampay|hsbc|idfcbank|unionbank|jupiteraxis|freecharge)\b",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"
)
_API_KEY_RE = re.compile(
    r"\b(?:tms_[A-Za-z0-9_\-]+|sk-[A-Za-z0-9\-_]{8,}|AIza[A-Za-z0-9\-_]{10,})\b"
)
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_CARD_RE = re.compile(r"(?<!\d)(?:\d{4}[\s\-]){3}\d{1,4}(?!\d)|(?<!\d)\d{13,19}(?!\d)")
_AADHAAR_RE = re.compile(r"(?<!\d)[2-9]\d{3}[\s\-]\d{4}[\s\-]\d{4}(?!\d)|(?<!\d)[2-9]\d{11}(?!\d)")
# Indian phone numbers: bare 10-digit, 0-prefix, +91-prefix, and 91-prefix without '+'.
_PHONE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:\+?91[\-\s]?|0)?[6-9](?:[\-\s]?\d){9}(?!\d)"
)

_VAULT_TAG_MAP: dict[str, str] = {
    "customer_name": "[NAME]",
    "name": "[NAME]",
    "customer_phone": "[PHONE]",
    "phone": "[PHONE]",
    "customer_email": "[EMAIL]",
    "email": "[EMAIL]",
    "line1": "[ADDRESS_REDACTED]",
    "address": "[ADDRESS_REDACTED]",
    "landmark": "[ADDRESS_REDACTED]",
}

_FILTER_INSTANCE: PIIRedactingFilter | None = None


def _rebuild_secrets_regex_locked() -> None:
    global _SECRETS_RE
    if not _SENSITIVE_SECRETS:
        _SECRETS_RE = None
        return
    ordered = sorted(_SENSITIVE_SECRETS.keys(), key=len, reverse=True)
    _SECRETS_RE = re.compile("|".join(re.escape(s) for s in ordered))


def _bounded_set(store: OrderedDict[str, str], key: str, tag: str) -> bool:
    if not key:
        return False
    is_new_or_changed = store.get(key) != tag
    if key in store:
        store.move_to_end(key)
    store[key] = tag
    while len(store) > _MAX_REGISTRY_ENTRIES:
        store.popitem(last=False)
        is_new_or_changed = True
    return is_new_or_changed


def register_sensitive_secret(secret: str | None) -> None:
    """Thread-safely register a sensitive literal (e.g., API key/token) and rebuild the cached regex."""
    if not secret:
        return
    clean = str(secret).strip()
    if len(clean) < 4:
        return
    tag = (
        "[API_KEY]"
        if _API_KEY_RE.fullmatch(clean) or clean.startswith(("tms_", "sk-", "AIza"))
        else "[REDACTED]"
    )
    with _LOCK:
        if _bounded_set(_SENSITIVE_SECRETS, clean, tag):
            _rebuild_secrets_regex_locked()


def register_pii_vault(pii_vault: dict[str, Any] | None) -> None:
    """Deprecated no-op retained for import compatibility.
    Per-shipment PII is scrubbed strictly via mask_text(..., pii_vault=...) to avoid O(N) log overhead."""
    _ = pii_vault


def _replace_literal_ci(text: str, literal: str, replacement: str, *, min_len: int = 4) -> str:
    clean = to_ascii_digits(literal).strip()
    if len(clean) < min_len:
        return text
    escaped = re.escape(clean)
    prefix = r"\b" if re.match(r"^\w", clean) else r"(?<!\w)"
    suffix = r"\b" if re.search(r"\w$", clean) else r"(?!\w)"
    pattern = re.compile(f"{prefix}{escaped}{suffix}", re.IGNORECASE)
    return pattern.sub(replacement, text)


def _mask_patterns(text: str) -> str:
    masked = _UPI_ID_RE.sub("[UPI_ID]", text)
    masked = _EMAIL_RE.sub("[EMAIL]", masked)
    masked = _API_KEY_RE.sub("[API_KEY]", masked)
    masked = _PAN_RE.sub("[PAN_REDACTED]", masked)
    masked = _CARD_RE.sub("[CARD_REDACTED]", masked)
    masked = _AADHAAR_RE.sub("[AADHAAR_REDACTED]", masked)
    masked = _PHONE_RE.sub("[PHONE]", masked)
    return masked


def _mask_secrets(text: str) -> str:
    with _LOCK:
        pattern = _SECRETS_RE
        if pattern is None:
            return text
        snapshot = dict(_SENSITIVE_SECRETS)
    return pattern.sub(lambda m: snapshot.get(m.group(0), "[REDACTED]"), text)


def _mask_for_log(text: str) -> str:
    """O(1) log redaction: Unicode digits -> 7 static regexes -> 1 cached secrets alternation regex."""
    if not text:
        return text
    return _mask_secrets(_mask_patterns(to_ascii_digits(text)))


def mask_text(
    text: str,
    pii_vault: dict[str, Any] | None = None,
    extra_redactions: list[str] | None = None,
    *,
    include_registered: bool = False,
    address_tag: str = "[ADDRESS_REDACTED]",
) -> str:
    """Mask Unicode digits, phones (incl. 91-prefix), UPI IDs, emails, PAN, Aadhaar, cards,
    API keys, per-shipment pii_vault literals (word-boundary, len >= 4), and extra_redactions."""
    if not text:
        return text

    masked = _mask_patterns(to_ascii_digits(text))

    # Pass 1: per-shipment pii_vault literals (longest first, word boundary, len >= 4)
    if pii_vault:
        vault_pairs: list[tuple[str, str]] = []
        for key, tag in _VAULT_TAG_MAP.items():
            val = pii_vault.get(key)
            if isinstance(val, str) and len(val.strip()) >= 4:
                vault_pairs.append((val.strip(), tag))
            if isinstance(val, str) and tag == "[PHONE]":
                digits = re.sub(r"\D", "", to_ascii_digits(val))
                if len(digits) >= 10:
                    vault_pairs.append((digits[-10:], "[PHONE]"))
        vault_pairs.sort(key=lambda pair: len(pair[0]), reverse=True)
        for literal, tag in vault_pairs:
            masked = _replace_literal_ci(masked, literal, tag, min_len=4)

    # Pass 2: extra_redactions (newly extracted street address / landmark -> [NEW_ADDRESS_CAPTURED])
    if extra_redactions:
        extras = sorted(
            {
                to_ascii_digits(item).strip()
                for item in extra_redactions
                if isinstance(item, str) and len(item.strip()) >= 4
            },
            key=len,
            reverse=True,
        )
        for literal in extras:
            masked = _replace_literal_ci(masked, literal, address_tag, min_len=4)

    # Pass 3: cached sensitive secrets alternation regex (API keys/tokens only; O(1))
    if include_registered:
        masked = _mask_secrets(masked)

    return masked


def mask_ops_display_text(text: str, pii_vault: dict[str, Any] | None = None) -> str:
    """Scrub Unicode-digit phones, emails, UPI IDs, PAN, Aadhaar, cards, API keys, and vault phones
    from Ops API display payloads even when masked-view toggle is off."""
    if not text:
        return text
    masked = _mask_patterns(to_ascii_digits(text))
    if pii_vault:
        phone = pii_vault.get("customer_phone")
        if isinstance(phone, str):
            digits = re.sub(r"\D", "", to_ascii_digits(phone))
            if len(digits) >= 10:
                masked = _replace_literal_ci(masked, digits[-10:], "[PHONE]", min_len=10)
    return masked


def mask_address_for_logs(pincode: str | None) -> str:
    """Return a PII-safe representation of a newly captured address with optional pincode."""
    clean_pin = to_ascii_digits(str(pincode)).strip() if pincode else ""
    if clean_pin:
        return f"[NEW_ADDRESS_CAPTURED], PIN {clean_pin}"
    return "[NEW_ADDRESS_CAPTURED]"


class PIIRedactingFilter(logging.Filter):
    """O(1) logging filter scrubbing static PII regexes + cached API-key secrets.
    Preserves uvicorn.access arg tuples so AccessFormatter never crashes unpacking None."""

    _EXC_FORMATTER = logging.Formatter()

    def filter(self, record: logging.LogRecord) -> bool:
        if (
            record.name == "uvicorn.access"
            and isinstance(record.args, tuple)
            and len(record.args) >= 5
        ):
            record.args = tuple(
                _mask_for_log(arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
            if isinstance(record.msg, str):
                record.msg = _mask_for_log(record.msg)
        else:
            try:
                rendered = record.getMessage()
            except Exception:
                rendered = str(record.msg)
            record.msg = _mask_for_log(rendered)
            record.args = None

        if record.exc_info and not record.exc_text:
            try:
                record.exc_text = self._EXC_FORMATTER.formatException(record.exc_info)
            except Exception:
                record.exc_text = None
            record.exc_info = None
        if record.exc_text:
            record.exc_text = _mask_for_log(record.exc_text)
        return True


def install_global_log_filter() -> PIIRedactingFilter:
    """Attach a singleton PIIRedactingFilter to root and third-party loggers."""
    global _FILTER_INSTANCE
    with _LOCK:
        if _FILTER_INSTANCE is None:
            _FILTER_INSTANCE = PIIRedactingFilter()
        filt = _FILTER_INSTANCE

        target_logger_names = (
            "",
            "uvicorn",
            "uvicorn.error",
            "uvicorn.access",
            "httpx",
            "httpcore",
            "sqlalchemy",
            "sqlalchemy.engine",
        )
        for name in target_logger_names:
            logger = logging.getLogger(name)
            if filt not in logger.filters:
                logger.addFilter(filt)
            for handler in logger.handlers:
                if filt not in handler.filters:
                    handler.addFilter(filt)
        return filt

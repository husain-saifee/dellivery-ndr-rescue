from __future__ import annotations

import logging
import re
import threading
from collections import OrderedDict
from typing import Any

_LOCK = threading.RLock()
_MAX_REGISTRY_ENTRIES = 10_000
_SENSITIVE_SECRETS: OrderedDict[str, str] = OrderedDict()
_VAULT_LITERALS: OrderedDict[str, str] = OrderedDict()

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


def _bounded_set(store: OrderedDict[str, str], key: str, tag: str) -> None:
    if not key:
        return
    if key in store:
        store.move_to_end(key)
    store[key] = tag
    while len(store) > _MAX_REGISTRY_ENTRIES:
        store.popitem(last=False)


def register_sensitive_secret(secret: str | None) -> None:
    """Thread-safely register a sensitive literal (e.g., API key/token) for log redaction."""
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
        _bounded_set(_SENSITIVE_SECRETS, clean, tag)


def register_pii_vault(pii_vault: dict[str, Any] | None) -> None:
    """Register high-entropy PII vault literals for global log redaction.
    Enforces len >= 4 for names and len >= 10 for street addresses to prevent
    cross-tenant log corruption on short/common words (e.g. Ram, Dev, Sai)."""
    if not pii_vault:
        return
    with _LOCK:
        for key, tag in _VAULT_TAG_MAP.items():
            val = pii_vault.get(key)
            if not isinstance(val, str):
                continue
            clean = val.strip()
            if tag == "[PHONE]":
                digits = re.sub(r"\D", "", clean)
                if len(digits) >= 10:
                    _bounded_set(_VAULT_LITERALS, digits, "[PHONE]")
                    _bounded_set(_VAULT_LITERALS, digits[-10:], "[PHONE]")
                if len(clean) >= 10:
                    _bounded_set(_VAULT_LITERALS, clean, "[PHONE]")
            elif tag == "[ADDRESS_REDACTED]":
                if len(clean) >= 10:
                    _bounded_set(_VAULT_LITERALS, clean, tag)
            else:
                if len(clean) >= 4:
                    _bounded_set(_VAULT_LITERALS, clean, tag)


def _replace_literal_ci(text: str, literal: str, replacement: str, *, min_len: int = 4) -> str:
    clean = literal.strip()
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


def mask_text(
    text: str,
    pii_vault: dict[str, Any] | None = None,
    extra_redactions: list[str] | None = None,
    *,
    include_registered: bool = False,
    address_tag: str = "[ADDRESS_REDACTED]",
) -> str:
    """Mask phones (incl. 91-prefix), UPI IDs, emails, PAN, Aadhaar, cards, API keys,
    per-shipment pii_vault literals (word-boundary, len >= 4), and extra_redactions."""
    if not text:
        return text

    masked = _mask_patterns(text)

    # Pass 1: per-shipment pii_vault literals (longest first, word boundary, len >= 4)
    if pii_vault:
        vault_pairs: list[tuple[str, str]] = []
        for key, tag in _VAULT_TAG_MAP.items():
            val = pii_vault.get(key)
            if isinstance(val, str) and len(val.strip()) >= 4:
                vault_pairs.append((val.strip(), tag))
            if isinstance(val, str) and tag == "[PHONE]":
                digits = re.sub(r"\D", "", val)
                if len(digits) >= 10:
                    vault_pairs.append((digits[-10:], "[PHONE]"))
        vault_pairs.sort(key=lambda pair: len(pair[0]), reverse=True)
        for literal, tag in vault_pairs:
            masked = _replace_literal_ci(masked, literal, tag, min_len=4)

    # Pass 2: extra_redactions (newly extracted street address / landmark -> [NEW_ADDRESS_CAPTURED])
    if extra_redactions:
        extras = sorted(
            {
                item.strip()
                for item in extra_redactions
                if isinstance(item, str) and len(item.strip()) >= 4
            },
            key=len,
            reverse=True,
        )
        for literal in extras:
            masked = _replace_literal_ci(masked, literal, address_tag, min_len=4)

    # Pass 3: globally registered secrets/vault literals (for logging filter)
    if include_registered:
        reg_pairs: list[tuple[str, str]] = []
        with _LOCK:
            for secret, tag in _SENSITIVE_SECRETS.items():
                reg_pairs.append((secret, tag))
            for literal, tag in _VAULT_LITERALS.items():
                reg_pairs.append((literal, tag))
        reg_pairs.sort(key=lambda pair: len(pair[0]), reverse=True)
        for literal, tag in reg_pairs:
            masked = _replace_literal_ci(masked, literal, tag, min_len=4)

    return masked


def mask_ops_display_text(text: str, pii_vault: dict[str, Any] | None = None) -> str:
    """Scrub phones, emails, UPI IDs, PAN, Aadhaar, cards, API keys, and vault phones
    from Ops API display payloads even when masked-view toggle is off."""
    if not text:
        return text
    masked = _mask_patterns(text)
    if pii_vault:
        phone = pii_vault.get("customer_phone")
        if isinstance(phone, str):
            digits = re.sub(r"\D", "", phone)
            if len(digits) >= 10:
                masked = _replace_literal_ci(masked, digits[-10:], "[PHONE]", min_len=10)
    return masked


def mask_address_for_logs(pincode: str | None) -> str:
    """Return a PII-safe representation of a newly captured address with optional pincode."""
    clean_pin = str(pincode).strip() if pincode else ""
    if clean_pin:
        return f"[NEW_ADDRESS_CAPTURED], PIN {clean_pin}"
    return "[NEW_ADDRESS_CAPTURED]"


class PIIRedactingFilter(logging.Filter):
    """Global logging filter scrubbing phones, UPI IDs, emails, PAN, Aadhaar, cards, API keys, and vault PII."""

    _EXC_FORMATTER = logging.Formatter()

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        masked = mask_text(rendered, include_registered=True)
        record.msg = masked
        record.args = None
        if record.exc_info and not record.exc_text:
            try:
                record.exc_text = self._EXC_FORMATTER.formatException(record.exc_info)
            except Exception:
                record.exc_text = None
            record.exc_info = None
        if record.exc_text:
            record.exc_text = mask_text(record.exc_text, include_registered=True)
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

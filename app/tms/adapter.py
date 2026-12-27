from __future__ import annotations

import re
from typing import Any

NDR_LIST_PATH = "/v1/ndr"

KNOWN_REASON_CODES = (
    "CUSTOMER_NOT_REACHABLE",
    "ADDRESS_ISSUE",
    "FUTURE_DELIVERY_REQUESTED",
    "CUSTOMER_REFUSED",
    "COD_NOT_READY",
)

_WS_RE = re.compile(r"\s+")


def _norm(val: Any) -> str:
    return _WS_RE.sub(" ", str(val or "").strip()).lower()


def _timeline_event_count(snapshot: dict[str, Any] | None, event_name: str) -> int:
    if not isinstance(snapshot, dict):
        return 0
    tl = snapshot.get("timeline")
    if not isinstance(tl, list):
        return 0
    return sum(
        1
        for entry in tl
        if isinstance(entry, dict) and str(entry.get("event") or "").upper() == event_name
    )


def shipment_path(awb: str) -> str:
    return f"/v1/shipments/{awb}"


def pincode_path(pincode: str) -> str:
    return f"/v1/pincodes/{pincode}"


def build_headers(api_key: str, idempotency_key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {api_key}"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def is_opted_out_conflict(status_code: int, body: dict[str, Any] | None) -> bool:
    """Verified live TMS 409 body: {"error": {"code": "OPTED_OUT", ...}}."""
    if status_code != 409 or not isinstance(body, dict):
        return False
    err = body.get("error")
    if isinstance(err, dict):
        return str(err.get("code") or "").upper() == "OPTED_OUT"
    return "opted out" in str(body).lower()


def build_write_request(
    action_type: str,
    awb: str,
    payload: dict[str, Any],
    default_city: str | None = None,
) -> tuple[str, dict[str, Any]]:
    if action_type == "reattempt":
        return (
            f"/v1/shipments/{awb}/reattempt",
            {
                "date": str(payload["date"]).strip(),
                "slot": str(payload["slot"]).strip().lower(),
                "note": payload.get("note") or "Customer confirmed re-attempt",
            },
        )
    if action_type == "address":
        city_val = (payload.get("city") or "").strip() or (default_city or "").strip() or "Unknown"
        return (
            f"/v1/shipments/{awb}/address",
            {
                "line1": str(payload["line1"]).strip(),
                "landmark": str(payload.get("landmark") or "").strip(),
                "city": city_val,
                "pincode": str(payload["pincode"]).strip(),
            },
        )
    if action_type == "payment_mode":
        return (
            f"/v1/shipments/{awb}/payment-mode",
            {"mode": "prepaid"},
        )
    if action_type == "rto":
        return (
            f"/v1/shipments/{awb}/rto",
            {"reason": payload.get("reason") or "Customer confirmed RTO"},
        )
    if action_type == "opt_out":
        return (
            f"/v1/shipments/{awb}/opt-out",
            {},
        )
    raise ValueError(f"Unsupported TMS action_type: {action_type}")


def is_state_applied(
    shipment_json: dict[str, Any],
    action_type: str,
    payload: dict[str, Any],
    *,
    baseline_snapshot: dict[str, Any] | None = None,
) -> bool:
    """Delta-aware verification against live TMS schema + optional baseline_snapshot."""
    if not shipment_json or not isinstance(shipment_json, dict):
        return False

    has_baseline_tl = isinstance(baseline_snapshot, dict) and isinstance(
        baseline_snapshot.get("timeline"), list
    )
    has_fresh_tl = isinstance(shipment_json.get("timeline"), list)

    if action_type == "reattempt":
        nxt = shipment_json.get("next_attempt") or {}
        if not isinstance(nxt, dict):
            return False
        target_match = (
            shipment_json.get("status") == "REATTEMPT_SCHEDULED"
            and str(nxt.get("date") or "").strip() == str(payload["date"]).strip()
            and _norm(nxt.get("slot")) == _norm(payload["slot"])
        )
        if not target_match:
            return False
        if baseline_snapshot is not None:
            base_nxt = baseline_snapshot.get("next_attempt") or {}
            base_already_same = (
                baseline_snapshot.get("status") == "REATTEMPT_SCHEDULED"
                and isinstance(base_nxt, dict)
                and str(base_nxt.get("date") or "").strip() == str(payload["date"]).strip()
                and _norm(base_nxt.get("slot")) == _norm(payload["slot"])
            )
            if base_already_same and has_baseline_tl and has_fresh_tl:
                return _timeline_event_count(shipment_json, "REATTEMPT_SCHEDULED") > _timeline_event_count(
                    baseline_snapshot, "REATTEMPT_SCHEDULED"
                )
        return True

    if action_type == "address":
        addr = shipment_json.get("address") or {}
        if not isinstance(addr, dict):
            return False
        target_match = (
            str(addr.get("pincode") or "").strip() == str(payload["pincode"]).strip()
            and _norm(addr.get("line1")) == _norm(payload["line1"])
            and _norm(addr.get("landmark")) == _norm(payload.get("landmark"))
        )
        if not target_match:
            return False
        if baseline_snapshot is not None:
            base_addr = baseline_snapshot.get("address") or {}
            base_already_same = (
                isinstance(base_addr, dict)
                and str(base_addr.get("pincode") or "").strip() == str(payload["pincode"]).strip()
                and _norm(base_addr.get("line1")) == _norm(payload["line1"])
                and _norm(base_addr.get("landmark")) == _norm(payload.get("landmark"))
            )
            if base_already_same and has_baseline_tl and has_fresh_tl:
                return _timeline_event_count(shipment_json, "ADDRESS_UPDATED") > _timeline_event_count(
                    baseline_snapshot, "ADDRESS_UPDATED"
                )
        return True

    if action_type == "payment_mode":
        mode = str(shipment_json.get("payment_mode") or "").upper()
        return mode in {"PREPAID_PENDING", "PREPAID"}

    if action_type == "rto":
        return shipment_json.get("status") == "RTO_CONFIRMED"

    if action_type == "opt_out":
        return shipment_json.get("opted_out") is True

    return False


def _derive_reason_from_detail(detail: str | None) -> str:
    if not detail:
        return "CUSTOMER_NOT_REACHABLE"
    upper = detail.upper()
    for code in KNOWN_REASON_CODES:
        if code in upper:
            return code

    lower = detail.lower()
    if any(tok in lower for tok in ("pincode", "address", "house", "landmark", "locate")):
        return "ADDRESS_ISSUE"
    if any(tok in lower for tok in ("later", "future", "reschedule", "tomorrow", "out of station")):
        return "FUTURE_DELIVERY_REQUESTED"
    if any(tok in lower for tok in ("refused", "not ordered", "cancel", "reject")):
        return "CUSTOMER_REFUSED"
    if any(tok in lower for tok in ("cash", "cod", "change", "payment")):
        return "COD_NOT_READY"
    return "CUSTOMER_NOT_REACHABLE"


def extract_shipment_from_ndr(ndr_item: dict[str, Any]) -> dict[str, Any]:
    customer = ndr_item.get("customer") or {}
    address = ndr_item.get("address") or {}
    raw_status = ndr_item.get("status")
    status = "NDR" if raw_status in (None, "", "open", "NDR") else str(raw_status)

    return {
        "awb": str(ndr_item["awb"]),
        "ndr_id": ndr_item.get("ndr_id"),
        "brand_name": ndr_item.get("brand") or "Dellivery Partner",
        "reason_code": ndr_item.get("reason_code") or "CUSTOMER_NOT_REACHABLE",
        "courier_remark": ndr_item.get("courier_remark"),
        "attempt_no": int(ndr_item.get("attempt_no") or 1),
        "cod_amount": float(ndr_item.get("cod_amount") or 0.0),
        "payment_mode": ndr_item.get("payment_mode") or "COD",
        "city": address.get("city"),
        "original_pincode": address.get("pincode"),
        "preferred_language": customer.get("preferred_language"),
        "pii_vault": {
            "customer_name": customer.get("name") or "",
            "customer_phone": customer.get("phone") or "",
            "line1": address.get("line1") or "",
        },
        "status": status,
        "opted_out": bool(ndr_item.get("opted_out", False)),
        "tms_snapshot": dict(ndr_item),
    }


def extract_shipment_fallback(shipment_json: dict[str, Any]) -> dict[str, Any]:
    customer = shipment_json.get("customer") or {}
    address = shipment_json.get("address") or {}
    timeline = shipment_json.get("timeline") or []

    reason_code = shipment_json.get("reason_code")
    courier_remark = shipment_json.get("courier_remark")

    if not reason_code:
        for entry in reversed(timeline):
            if not isinstance(entry, dict):
                continue
            event_name = str(entry.get("event") or "").upper()
            if event_name == "DELIVERY_FAILED":
                detail = entry.get("detail")
                if not courier_remark and detail:
                    courier_remark = str(detail)
                reason_code = entry.get("reason_code") or _derive_reason_from_detail(
                    str(detail) if detail else None
                )
                break

    if not reason_code:
        reason_code = "CUSTOMER_NOT_REACHABLE"

    return {
        "awb": str(shipment_json["awb"]),
        "ndr_id": shipment_json.get("ndr_id"),
        "brand_name": shipment_json.get("brand") or "Dellivery Partner",
        "reason_code": reason_code,
        "courier_remark": courier_remark,
        "attempt_no": int(shipment_json.get("attempt_no") or 1),
        "cod_amount": float(shipment_json.get("cod_amount") or 0.0),
        "payment_mode": shipment_json.get("payment_mode") or "COD",
        "city": address.get("city"),
        "original_pincode": address.get("pincode"),
        "preferred_language": customer.get("preferred_language"),
        "pii_vault": {
            "customer_name": customer.get("name") or "",
            "customer_phone": customer.get("phone") or "",
            "line1": address.get("line1") or "",
        },
        "status": shipment_json.get("status") or "NDR",
        "opted_out": bool(shipment_json.get("opted_out", False)),
        "tms_snapshot": dict(shipment_json),
    }

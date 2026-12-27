"""Phase 0 live TMS sandbox probe.

Creates a fresh throwaway tenant on the hosted mock TMS sandbox, exercises every
documented endpoint (reads, writes, idempotency replay, pincodes, date/Sunday
IST vs UTC validation, quota headers, webhook endpoint), and prints ONLY
sanitized schema/behavior facts (zero PII, zero raw API keys).
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"
IST = timezone(timedelta(hours=5, minutes=30))
PII_KEYS = {"name", "phone", "email", "line1", "landmark", "customer_name", "customer_phone", "api_key"}


def sanitize(obj: Any) -> Any:
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if k in PII_KEYS:
                out[k] = f"<redacted:{type(v).__name__}:len={len(str(v)) if v is not None else 0}>"
            else:
                out[k] = sanitize(v)
        return out
    if isinstance(obj, list):
        return [sanitize(x) for x in obj[:3]]
    return obj


def show(label: str, resp: httpx.Response, *, show_headers: bool = False) -> Any:
    try:
        body = resp.json()
    except Exception:
        body = resp.text[:400]
    info: dict[str, Any] = {"status": resp.status_code, "body": sanitize(body)}
    if show_headers:
        interesting = {
            k: v
            for k, v in resp.headers.items()
            if any(tok in k.lower() for tok in ("rate", "limit", "retry", "remaining", "idemp", "quota"))
        }
        if interesting:
            info["headers"] = interesting
    print(f"\n[{label}]")
    print(json.dumps(info, indent=2, ensure_ascii=False))
    return body


def main() -> int:
    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(IST)
    print(f"Probe time UTC: {now_utc.isoformat()} ({now_utc.strftime('%A')})")
    print(f"Probe time IST: {now_ist.isoformat()} ({now_ist.strftime('%A')})")

    with httpx.Client(base_url=BASE_URL, timeout=15.0) as client:
        # 0. Root docs
        docs = client.get("/")
        print("\n[GET / docs]")
        print(docs.text.strip())

        # 1. Create throwaway tenant
        t_resp = client.post("/v1/sandbox/tenants", json={"name": "phase0-smoke-audit"})
        t_body = show("POST /v1/sandbox/tenants", t_resp, show_headers=True)
        api_key = t_body.get("api_key") if isinstance(t_body, dict) else None
        if not api_key:
            print("ERROR: no api_key returned", file=sys.stderr)
            return 1
        auth = {"Authorization": f"Bearer {api_key}"}

        def req(method: str, path: str, *, retries: int = 3, **kwargs: Any) -> httpx.Response:
            for i in range(retries):
                r = client.request(method, path, headers={**auth, **kwargs.pop("extra_headers", {})}, **kwargs)
                if r.status_code in (500, 502, 503, 504) and i < retries - 1:
                    time.sleep(0.6 * (i + 1))
                    continue
                if r.status_code == 429 and i < retries - 1:
                    wait = float(r.headers.get("Retry-After", "2"))
                    time.sleep(min(wait, 5.0))
                    continue
                return r
            return r  # type: ignore[possibly-undefined]

        # 2. Paginated list & single AWB lookup
        ndr_page = req("GET", "/v1/ndr", params={"status": "open", "page": 1, "per_page": 50})
        ndr_body = show("GET /v1/ndr?status=open&page=1&per_page=50", ndr_page, show_headers=True)
        first_items = ndr_body.get("data", []) if isinstance(ndr_body, dict) else []
        print(f"NDR page 1 keys={list(ndr_body.keys()) if isinstance(ndr_body, dict) else type(ndr_body)} count={len(first_items)} next_page={ndr_body.get('next_page') if isinstance(ndr_body, dict) else 'n/a'}")

        if first_items:
            sample_awb = first_items[0]["awb"]
            ndr_single = req("GET", "/v1/ndr", params={"awb": sample_awb})
            show("GET /v1/ndr?awb=<sample>", ndr_single, show_headers=True)
            ship_single = req("GET", f"/v1/shipments/{sample_awb}")
            show("GET /v1/shipments/<sample>", ship_single, show_headers=True)

        # 3. Create 5 fresh NDRs for isolated write tests
        fresh_awbs: list[str] = []
        specs = [
            ("CUSTOMER_NOT_REACHABLE", "en", "Smoke Test A"),
            ("ADDRESS_ISSUE", "hi", "Smoke Test B"),
            ("COD_NOT_READY", "en", "Smoke Test C"),
            ("CUSTOMER_REFUSED", "ta", "Smoke Test D"),
            ("CUSTOMER_NOT_REACHABLE", "en", "Smoke Test E"),
        ]
        for reason, lang, cname in specs:
            r = req("POST", "/v1/sandbox/ndr", json={"reason_code": reason, "language": lang, "customer_name": cname})
            b = show(f"POST /v1/sandbox/ndr ({reason})", r, show_headers=True)
            if isinstance(b, dict) and b.get("awb"):
                fresh_awbs.append(str(b["awb"]))

        if len(fresh_awbs) < 5:
            print(f"WARNING: only created {len(fresh_awbs)} fresh AWBs", file=sys.stderr)

        # 4. Pincode checks + quota header check
        for pin in ("560038", "41102", "000000", "999999", "123456", "194101"):
            rp = req("GET", f"/v1/pincodes/{pin}")
            show(f"GET /v1/pincodes/{pin}", rp, show_headers=True)

        # 5. Date / Sunday / UTC-vs-IST checks on fresh_awbs[0]
        if len(fresh_awbs) >= 1:
            awb0 = fresh_awbs[0]
            today_ist = now_ist.date()
            today_utc = now_utc.date()
            # Test Sunday (today_ist if Sunday, else next Sunday)
            days_to_sun = (6 - today_ist.weekday()) % 7
            sunday_date = (today_ist + timedelta(days=days_to_sun)).isoformat()
            show(f"REATTEMPT Sunday ({sunday_date})", req("POST", f"/v1/shipments/{awb0}/reattempt", json={"date": sunday_date, "slot": "morning", "note": "sunday test"}, extra_headers={"Idempotency-Key": "p0-sun-1"}))
            # Test +4 days (out of window)
            plus4 = (today_ist + timedelta(days=4)).isoformat()
            show(f"REATTEMPT +4d ({plus4})", req("POST", f"/v1/shipments/{awb0}/reattempt", json={"date": plus4, "slot": "morning", "note": "plus4 test"}, extra_headers={"Idempotency-Key": "p0-plus4-1"}))
            # Test yesterday (UTC vs IST check if dates differ)
            if today_utc != today_ist:
                show(f"REATTEMPT UTC-today ({today_utc.isoformat()}) vs IST-today ({today_ist.isoformat()})", req("POST", f"/v1/shipments/{awb0}/reattempt", json={"date": today_utc.isoformat(), "slot": "morning", "note": "utc vs ist"}, extra_headers={"Idempotency-Key": "p0-utc-1"}))
            # Valid next non-Sunday day
            valid_d = today_ist + timedelta(days=1)
            if valid_d.weekday() == 6:
                valid_d += timedelta(days=1)
            valid_iso = valid_d.isoformat()
            r_ok = req("POST", f"/v1/shipments/{awb0}/reattempt", json={"date": valid_iso, "slot": "morning", "note": "valid first"}, extra_headers={"Idempotency-Key": "p0-reatt-same"})
            show(f"REATTEMPT valid ({valid_iso}) [1st]", r_ok, show_headers=True)
            # Replay identical Idempotency-Key
            r_dup = req("POST", f"/v1/shipments/{awb0}/reattempt", json={"date": valid_iso, "slot": "morning", "note": "valid first"}, extra_headers={"Idempotency-Key": "p0-reatt-same"})
            show("REATTEMPT replay SAME Idempotency-Key", r_dup, show_headers=True)
            # Replay DIFFERENT Idempotency-Key & slot
            r_diff = req("POST", f"/v1/shipments/{awb0}/reattempt", json={"date": valid_iso, "slot": "evening", "note": "different key"}, extra_headers={"Idempotency-Key": "p0-reatt-diff"})
            show("REATTEMPT DIFFERENT Idempotency-Key & slot", r_diff, show_headers=True)
            # Check GET shipment after reattempt
            show("GET shipment after reattempt", req("GET", f"/v1/shipments/{awb0}"))

        # 6. Address update (check if it auto-schedules reattempt!)
        if len(fresh_awbs) >= 2:
            awb1 = fresh_awbs[1]
            show("GET shipment BEFORE address update", req("GET", f"/v1/shipments/{awb1}"))
            show("POST address valid", req("POST", f"/v1/shipments/{awb1}/address", json={"line1": "Flat 101 Smoke Apt", "landmark": "Near Metro", "city": "Bengaluru", "pincode": "560038"}, extra_headers={"Idempotency-Key": "p0-addr-1"}))
            show("GET shipment AFTER address update", req("GET", f"/v1/shipments/{awb1}"))
            show("POST address bad 5-digit pin", req("POST", f"/v1/shipments/{awb1}/address", json={"line1": "Flat 101 Smoke Apt", "landmark": "Near Metro", "city": "Pune", "pincode": "41102"}, extra_headers={"Idempotency-Key": "p0-addr-bad"}))

        # 7. Payment mode (prepaid)
        if len(fresh_awbs) >= 3:
            awb2 = fresh_awbs[2]
            show("POST payment-mode prepaid", req("POST", f"/v1/shipments/{awb2}/payment-mode", json={"mode": "prepaid"}, extra_headers={"Idempotency-Key": "p0-pay-1"}))
            show("GET shipment AFTER payment-mode", req("GET", f"/v1/shipments/{awb2}"))

        # 8. RTO + post-RTO conflict check (409?)
        if len(fresh_awbs) >= 4:
            awb3 = fresh_awbs[3]
            show("POST rto", req("POST", f"/v1/shipments/{awb3}/rto", json={"reason": "Customer insisted RTO"}, extra_headers={"Idempotency-Key": "p0-rto-1"}))
            show("GET shipment AFTER rto", req("GET", f"/v1/shipments/{awb3}"))
            show("POST reattempt AFTER rto (check 409/422)", req("POST", f"/v1/shipments/{awb3}/reattempt", json={"date": valid_iso, "slot": "evening", "note": "after rto"}, extra_headers={"Idempotency-Key": "p0-after-rto"}))

        # 9. Opt-out endpoint + post-opt-out check
        if len(fresh_awbs) >= 5:
            awb4 = fresh_awbs[4]
            show("POST opt-out", req("POST", f"/v1/shipments/{awb4}/opt-out", json={}, extra_headers={"Idempotency-Key": "p0-opt-1"}))
            show("GET shipment AFTER opt-out", req("GET", f"/v1/shipments/{awb4}"))
            show("POST reattempt AFTER opt-out", req("POST", f"/v1/shipments/{awb4}/reattempt", json={"date": valid_iso, "slot": "afternoon", "note": "after optout"}, extra_headers={"Idempotency-Key": "p0-after-opt"}))

        # 10. Check if POST /v1/ndr or GET /v1/webhooks exists (read-only/check)
        show("GET /v1/webhooks (discovery)", req("GET", "/v1/webhooks"))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

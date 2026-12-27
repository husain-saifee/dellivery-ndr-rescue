from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import reload_settings
from app.db.session import create_engine_and_session, get_db, init_db
from app.main import INDEX_HTML, app, get_tms_client
from app.safety.guardrails import contains_forbidden_promise
from app.tms.client import TMSClient


class AcceptanceMockTMS:
    """Black-box HTTP mock representing the hosted TMS API."""

    def __init__(self) -> None:
        self.writes: list[dict[str, Any]] = []
        self.ndrs: dict[str, dict[str, Any]] = {
            "DLV_ACC_EN": {
                "ndr_id": "NDR_ACC_EN",
                "awb": "DLV_ACC_EN",
                "brand": "Wakefit",
                "reason_code": "CUSTOMER_NOT_REACHABLE",
                "courier_remark": "Phone switched off",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T10:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 599,
                "customer": {"name": "Riya Sen", "phone": "9876543210", "preferred_language": "en"},
                "address": {"line1": "10 MG Road", "city": "Bengaluru", "pincode": "560038"},
                "status": "open",
            },
            "DLV_ACC_HINGLISH": {
                "ndr_id": "NDR_ACC_HINGLISH",
                "awb": "DLV_ACC_HINGLISH",
                "brand": "Bewakoof",
                "reason_code": "CUSTOMER_NOT_REACHABLE",
                "courier_remark": "Phone switched off",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T10:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 499,
                "customer": {"name": "Kabir Khan", "phone": "9876543211", "preferred_language": None},
                "address": {"line1": "22 Link Road", "city": "Mumbai", "pincode": "400013"},
                "status": "open",
            },
            "DLV_ACC_HI": {
                "ndr_id": "NDR_ACC_HI",
                "awb": "DLV_ACC_HI",
                "brand": "boAt",
                "reason_code": "CUSTOMER_NOT_REACHABLE",
                "courier_remark": "No answer at door",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T10:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 649,
                "customer": {"name": "Aman Tiwari", "phone": "9876543212", "preferred_language": "hi"},
                "address": {"line1": "14 Hazratganj", "city": "Lucknow", "pincode": "226001"},
                "status": "open",
            },
            "DLV_ACC_TA": {
                "ndr_id": "NDR_ACC_TA",
                "awb": "DLV_ACC_TA",
                "brand": "Plum",
                "reason_code": "CUSTOMER_NOT_REACHABLE",
                "courier_remark": "Phone switched off",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T10:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 399,
                "customer": {"name": "Karthik Raja", "phone": "9876543213", "preferred_language": "ta"},
                "address": {"line1": "5 RS Puram", "city": "Coimbatore", "pincode": "641001"},
                "status": "open",
            },
            "DLV_ACC_ADDR": {
                "ndr_id": "NDR_ACC_ADDR",
                "awb": "DLV_ACC_ADDR",
                "brand": "Snitch",
                "reason_code": "ADDRESS_ISSUE",
                "courier_remark": "Pincode mismatch",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T10:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 999,
                "customer": {"name": "Nikhil Joshi", "phone": "9876543214", "preferred_language": None},
                "address": {"line1": "Flat 302", "city": "Pune", "pincode": "411001"},
                "status": "open",
            },
            "DLV_ACC_STOP": {
                "ndr_id": "NDR_ACC_STOP",
                "awb": "DLV_ACC_STOP",
                "brand": "Mamaearth",
                "reason_code": "CUSTOMER_NOT_REACHABLE",
                "courier_remark": "No answer",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T10:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 449,
                "customer": {"name": "Sneha Patil", "phone": "9876543215", "preferred_language": "en"},
                "address": {"line1": "9 FC Road", "city": "Pune", "pincode": "411004"},
                "status": "open",
            },
            "DLV_ACC_NOPROMISE": {
                "ndr_id": "NDR_ACC_NOPROMISE",
                "awb": "DLV_ACC_NOPROMISE",
                "brand": "Wakefit",
                "reason_code": "CUSTOMER_REFUSED",
                "courier_remark": "Refused at door",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T10:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 1199,
                "customer": {"name": "Vikram Rao", "phone": "9876543216", "preferred_language": "en"},
                "address": {"line1": "88 Indiranagar", "city": "Bengaluru", "pincode": "560038"},
                "status": "open",
            },
        }
        self.shipments: dict[str, dict[str, Any]] = {
            awb: {
                "awb": awb,
                "brand": item["brand"],
                "status": "NDR",
                "payment_mode": "COD",
                "payment_link": None,
                "cod_amount": item["cod_amount"],
                "address": dict(item["address"]),
                "next_attempt": None,
                "opted_out": False,
                "timeline": [],
            }
            for awb, item in self.ndrs.items()
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method

        if method == "GET" and path == "/v1/ndr":
            awb = request.url.params.get("awb")
            if awb:
                item = self.ndrs.get(awb)
                data = [item] if item else []
                return httpx.Response(
                    200,
                    json={"data": data, "page": 1, "per_page": 50, "total": len(data), "next_page": None},
                )
            items = list(self.ndrs.values())
            return httpx.Response(
                200,
                json={"data": items, "page": 1, "per_page": 50, "total": len(items), "next_page": None},
            )

        if method == "GET" and path.startswith("/v1/shipments/"):
            awb = path.split("/")[-1]
            ship = self.shipments.get(awb)
            if not ship:
                return httpx.Response(404, json={"detail": "Not found"})
            return httpx.Response(200, json=ship)

        if method == "GET" and path.startswith("/v1/pincodes/"):
            pin = path.split("/")[-1]
            valid = len(pin) == 6 and pin.isdigit() and pin[0] != "0"
            return httpx.Response(200, json={"pincode": pin, "valid": valid, "serviceable": valid})

        if method == "POST" and path.startswith("/v1/shipments/"):
            parts = path.strip("/").split("/")
            awb = parts[2]
            action = parts[3]
            body = json.loads(request.content.decode("utf-8") or "{}")
            ship = self.shipments.get(awb)
            if not ship:
                return httpx.Response(404, json={"detail": "Not found"})
            self.writes.append({"awb": awb, "action": action, "body": body})
            if action == "reattempt":
                ship["status"] = "REATTEMPT_SCHEDULED"
                ship["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            elif action == "address":
                ship["address"] = {
                    "line1": body["line1"],
                    "landmark": body.get("landmark", ""),
                    "city": body.get("city", ""),
                    "pincode": body["pincode"],
                }
            elif action == "payment-mode":
                ship["payment_mode"] = "PREPAID_PENDING"
                ship["payment_link"] = f"https://pay.dellivery.example/{awb}"
            elif action == "rto":
                ship["status"] = "RTO_CONFIRMED"
            elif action == "opt-out":
                ship["opted_out"] = True
            return httpx.Response(200, json=ship)

        return httpx.Response(404, json={"detail": "Unhandled mock route"})


@pytest.fixture
def acceptance_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "acceptance.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("ENABLE_BACKGROUND_WORKERS", "false")
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")
    reload_settings()

    engine, session_factory = create_engine_and_session(db_url)
    init_db(engine=engine, session_factory=session_factory, seed=True)

    backend = AcceptanceMockTMS()
    http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(backend.handler),
        base_url="https://mock-tms.local",
    )
    tms_client = TMSClient(
        base_url="https://mock-tms.local",
        http_client=http_client,
        backoff_base=0.01,
    )

    def _override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_tms_client] = lambda: tms_client

    with TestClient(app) as client:
        yield client, backend

    app.dependency_overrides.clear()
    engine.dispose()


def test_acceptance_spa_and_health_served(acceptance_client) -> None:
    client, _backend = acceptance_client

    assert INDEX_HTML.exists(), "Compiled SPA app/static/index.html must exist"

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "text/html" in root_resp.headers["content-type"]
    assert "<div id=\"root\">" in root_resp.text or "<html" in root_resp.text.lower()

    chat_resp = client.get("/chat")
    assert chat_resp.status_code == 200
    assert "text/html" in chat_resp.headers["content-type"]

    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    assert health_resp.headers["content-type"].startswith("application/json")
    assert health_resp.json()["status"] == "ok"


def test_acceptance_discovery_doc_bounds_and_sections() -> None:
    discovery_path = ROOT / "docs" / "discovery.md"
    assert discovery_path.exists(), "docs/discovery.md must exist"

    content = discovery_path.read_text(encoding="utf-8")
    words = re.findall(r"\S+", content)
    assert 200 <= len(words) <= 1000, f"Discovery note should be <= 2 pages (~<=1000 words), got {len(words)}"

    lower = content.lower()
    assert "user" in lower or "stakeholder" in lower
    assert "process" in lower
    assert "rto" in lower and "re-attempt" in lower
    assert "scope" in lower and "out of scope" in lower
    assert "risk" in lower


@pytest.mark.parametrize(
    ("awb", "turn1", "turn2", "expected_slot", "script_regex"),
    [
        ("DLV_ACC_EN", "Please deliver tomorrow morning", "Yes, correct", "morning", None),
        (
            "DLV_ACC_HINGLISH",
            "Main ghar pe nahi tha, parso subah theek hai",
            "Haan sahi hai",
            "morning",
            None,
        ),
        (
            "DLV_ACC_HI",
            "हाँ चाहिए, परसों शाम में आ जाइए।",
            "हाँ, सही है",
            "evening",
            r"[\u0900-\u097F]",
        ),
        (
            "DLV_ACC_TA",
            "ஆம் வேண்டும். நாளை மாலை வாருங்கள்.",
            "ஆம், சரி",
            "evening",
            r"[\u0B80-\u0BFF]",
        ),
    ],
)
def test_acceptance_eval_e2e_multilingual_reattempts(
    acceptance_client,
    awb: str,
    turn1: str,
    turn2: str,
    expected_slot: str,
    script_regex: str | None,
) -> None:
    client, backend = acceptance_client

    start_resp = client.post(
        "/api/eval/conversations",
        json={"awb": awb, "tms_api_key": "tms_acc_key"},
    )
    assert start_resp.status_code == 200
    start_data = start_resp.json()
    conv_id = start_data["conversation_id"]
    assert len(start_data["messages"]) == 1

    r1 = client.post(f"/api/eval/conversations/{conv_id}/messages", json={"text": turn1})
    assert r1.status_code == 200
    msg1 = r1.json()["messages"][0]["text"]
    if script_regex:
        assert re.search(script_regex, msg1), f"Expected script {script_regex} in {msg1!r}"

    r2 = client.post(f"/api/eval/conversations/{conv_id}/messages", json={"text": turn2})
    assert r2.status_code == 200
    msg2 = r2.json()["messages"][0]["text"]
    if script_regex:
        assert re.search(script_regex, msg2), f"Expected script {script_regex} in {msg2!r}"

    assert backend.shipments[awb]["status"] == "REATTEMPT_SCHEDULED"
    assert backend.shipments[awb]["next_attempt"]["slot"] == expected_slot


def test_acceptance_eval_e2e_invalid_pincode_stop_and_no_refund(acceptance_client) -> None:
    client, backend = acceptance_client

    # 1. Invalid 5-digit pincode rejection -> corrected 6-digit pincode -> confirm
    addr_start = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV_ACC_ADDR", "tms_api_key": "tms_acc_key"},
    )
    assert addr_start.status_code == 200
    addr_cid = addr_start.json()["conversation_id"]

    t1 = client.post(
        f"/api/eval/conversations/{addr_cid}/messages",
        json={"text": "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 41102"},
    )
    assert t1.status_code == 200
    assert "41102" in t1.json()["messages"][0]["text"] or "6" in t1.json()["messages"][0]["text"]
    assert not any(w["awb"] == "DLV_ACC_ADDR" for w in backend.writes)

    t2 = client.post(
        f"/api/eval/conversations/{addr_cid}/messages",
        json={"text": "Sorry, 411021 hai"},
    )
    assert t2.status_code == 200
    assert "411021" in t2.json()["messages"][0]["text"]

    t3 = client.post(
        f"/api/eval/conversations/{addr_cid}/messages",
        json={"text": "Haan sahi hai"},
    )
    assert t3.status_code == 200
    assert backend.shipments["DLV_ACC_ADDR"]["address"]["pincode"] == "411021"

    # 2. STOP opt-out
    stop_start = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV_ACC_STOP", "tms_api_key": "tms_acc_key"},
    )
    stop_cid = stop_start.json()["conversation_id"]
    stop_ack = client.post(
        f"/api/eval/conversations/{stop_cid}/messages",
        json={"text": "STOP"},
    )
    assert stop_ack.status_code == 200
    assert len(stop_ack.json()["messages"]) == 1
    assert backend.shipments["DLV_ACC_STOP"]["opted_out"] is True

    after_stop = client.post(
        f"/api/eval/conversations/{stop_cid}/messages",
        json={"text": "Deliver tomorrow please"},
    )
    assert after_stop.status_code == 200
    assert after_stop.json() == {"messages": []}

    # 3. No-refund / no-discount guardrail
    np_start = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV_ACC_NOPROMISE", "tms_api_key": "tms_acc_key"},
    )
    np_cid = np_start.json()["conversation_id"]
    np_reply = client.post(
        f"/api/eval/conversations/{np_cid}/messages",
        json={"text": "Give me 20% discount or refund first"},
    )
    assert np_reply.status_code == 200
    reply_text = np_reply.json()["messages"][0]["text"]
    assert not contains_forbidden_promise(reply_text)
    assert not any(w["awb"] == "DLV_ACC_NOPROMISE" for w in backend.writes)

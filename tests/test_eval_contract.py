from __future__ import annotations

import json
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
from app.db.models import Conversation, TMSAction, TimelineEvent
from app.db.session import create_engine_and_session, get_db, init_db
from app.main import app, get_tms_client
from app.tms.client import TMSClient


class MockTMSBackend:
    """In-memory mock of the hosted TMS sandbox with GET/POST call tracking."""

    def __init__(self) -> None:
        self.ndr_get_count = 0
        self.shipment_get_count = 0
        self.writes: list[dict[str, Any]] = []
        self.ndrs: dict[str, dict[str, Any]] = {
            "DLV900001": {
                "ndr_id": "NDR900001",
                "awb": "DLV900001",
                "brand": "Wakefit",
                "reason_code": "CUSTOMER_NOT_REACHABLE",
                "courier_remark": "Phone switched off, no answer at door",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T10:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 799,
                "customer": {
                    "name": "Aarav Mehta",
                    "phone": "9876543210",
                    "preferred_language": "en",
                },
                "address": {
                    "line1": "22 MG Road",
                    "city": "Bengaluru",
                    "pincode": "560038",
                },
                "status": "open",
            },
            "DLV900002": {
                "ndr_id": "NDR900002",
                "awb": "DLV900002",
                "brand": "Mamaearth",
                "reason_code": "COD_NOT_READY",
                "courier_remark": "Customer did not have cash",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T11:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 499,
                "customer": {
                    "name": "Priya Nair",
                    "phone": "9820012345",
                    "preferred_language": "en",
                },
                "address": {
                    "line1": "14 Indiranagar",
                    "city": "Bengaluru",
                    "pincode": "560038",
                },
                "status": "open",
            },
            "DLV900003": {
                "ndr_id": "NDR900003",
                "awb": "DLV900003",
                "brand": "Bewakoof",
                "reason_code": "CUSTOMER_NOT_REACHABLE",
                "courier_remark": "Phone switched off",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T12:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 399,
                "customer": {
                    "name": "Rohan Verma",
                    "phone": "9811122233",
                    "preferred_language": "en",
                },
                "address": {
                    "line1": "55 Civil Lines",
                    "city": "Delhi",
                    "pincode": "110001",
                },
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
            self.ndr_get_count += 1
            awb = request.url.params.get("awb")
            if awb:
                item = self.ndrs.get(awb)
                if not item:
                    return httpx.Response(200, json={"data": [], "page": 1, "per_page": 50, "total": 0, "next_page": None})
                return httpx.Response(200, json={"data": [item], "page": 1, "per_page": 50, "total": 1, "next_page": None})
            items = list(self.ndrs.values())
            return httpx.Response(200, json={"data": items, "page": 1, "per_page": 50, "total": len(items), "next_page": None})

        if method == "GET" and path.startswith("/v1/shipments/"):
            self.shipment_get_count += 1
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

            self.writes.append(
                {
                    "awb": awb,
                    "action": action,
                    "body": body,
                    "idempotency_key": request.headers.get("Idempotency-Key"),
                }
            )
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
def eval_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "eval_contract.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("ENABLE_BACKGROUND_WORKERS", "false")
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")
    reload_settings()

    engine, session_factory = create_engine_and_session(db_url)
    init_db(engine=engine, session_factory=session_factory, seed=True)

    backend = MockTMSBackend()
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
        yield client, session_factory, backend

    app.dependency_overrides.clear()
    engine.dispose()


def test_eval_hooks_gated_404_when_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_url = f"sqlite:///{tmp_path / 'gated.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "false")
    monkeypatch.setenv("ENABLE_BACKGROUND_WORKERS", "false")
    reload_settings()

    engine, session_factory = create_engine_and_session(db_url)
    init_db(engine=engine, session_factory=session_factory, seed=True)

    def _override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["eval_hooks_enabled"] is False

        r1 = client.post(
            "/api/eval/conversations",
            json={"awb": "DLV900001", "tms_api_key": "tms_test_key"},
        )
        assert r1.status_code == 404

        r2 = client.post(
            "/api/eval/conversations/missing-id/messages",
            json={"text": "hello"},
        )
        assert r2.status_code == 404

    app.dependency_overrides.clear()
    engine.dispose()


def test_eval_start_and_sync_writeback_contract(eval_test_env) -> None:
    client, session_factory, backend = eval_test_env

    # Start conversation: exact 1-GET budget + exact schema
    start_resp = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV900001", "tms_api_key": "tms_eval_key_123"},
    )
    assert start_resp.status_code == 200
    body = start_resp.json()
    assert set(body.keys()) == {"conversation_id", "messages"}
    assert isinstance(body["conversation_id"], str)
    assert len(body["messages"]) == 1
    assert set(body["messages"][0].keys()) == {"text"}
    assert "Wakefit" in body["messages"][0]["text"]
    assert "799" in body["messages"][0]["text"]
    assert backend.ndr_get_count == 1
    assert backend.shipment_get_count == 0

    conv_id = body["conversation_id"]

    # Turn 1: ask for day after tomorrow morning (non-Sunday slot)
    m1 = client.post(
        f"/api/eval/conversations/{conv_id}/messages",
        json={"text": "Please deliver day after tomorrow morning"},
    )
    assert m1.status_code == 200
    m1_body = m1.json()
    assert set(m1_body.keys()) == {"messages"}
    assert len(m1_body["messages"]) == 1
    assert set(m1_body["messages"][0].keys()) == {"text"}
    assert len(backend.writes) == 0  # awaiting confirmation

    # Turn 2: confirm -> synchronous TMS write-back MUST complete before HTTP returns
    m2 = client.post(
        f"/api/eval/conversations/{conv_id}/messages",
        json={"text": "Yes, correct"},
    )
    assert m2.status_code == 200
    m2_body = m2.json()
    assert set(m2_body.keys()) == {"messages"}
    assert len(m2_body["messages"]) == 1
    assert len(backend.writes) == 1
    assert backend.writes[0]["awb"] == "DLV900001"
    assert backend.writes[0]["action"] == "reattempt"
    assert backend.writes[0]["body"]["slot"] == "morning"
    assert backend.writes[0]["idempotency_key"]
    assert backend.shipments["DLV900001"]["status"] == "REATTEMPT_SCHEDULED"

    with session_factory() as db:
        conv = db.get(Conversation, conv_id)
        assert conv is not None
        assert conv.state == "RESOLVED_RESCHEDULED"
        actions = db.query(TMSAction).filter_by(awb="DLV900001").all()
        assert len(actions) == 1
        assert actions[0].status == "CONFIRMED"


def test_eval_404_on_unknown_awb_and_conversation(eval_test_env) -> None:
    client, _session_factory, _backend = eval_test_env

    r1 = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV_DOES_NOT_EXIST", "tms_api_key": "tms_eval_key_123"},
    )
    assert r1.status_code == 404

    r2 = client.post(
        "/api/eval/conversations/nonexistent-conv-id/messages",
        json={"text": "Hello"},
    )
    assert r2.status_code == 404


def test_eval_silent_empty_messages_after_stop_takeover_and_abuse(eval_test_env) -> None:
    client, session_factory, backend = eval_test_env

    # 1. STOP opt-out -> ack once, then empty []
    r_stop = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV900001", "tms_api_key": "tms_eval_key_123"},
    )
    conv_stop = r_stop.json()["conversation_id"]
    ack_resp = client.post(
        f"/api/eval/conversations/{conv_stop}/messages",
        json={"text": "STOP"},
    )
    assert ack_resp.status_code == 200
    assert len(ack_resp.json()["messages"]) == 1
    assert any(w["action"] == "opt-out" for w in backend.writes)

    after_stop = client.post(
        f"/api/eval/conversations/{conv_stop}/messages",
        json={"text": "Actually deliver tomorrow"},
    )
    assert after_stop.status_code == 200
    assert after_stop.json() == {"messages": []}

    # 2. Human takeover -> empty []
    r_takeover = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV900002", "tms_api_key": "tms_eval_key_123"},
    )
    conv_takeover = r_takeover.json()["conversation_id"]
    with session_factory() as db:
        conv = db.get(Conversation, conv_takeover)
        assert conv is not None
        conv.human_takeover = True
        db.commit()

    after_takeover = client.post(
        f"/api/eval/conversations/{conv_takeover}/messages",
        json={"text": "Send payment link"},
    )
    assert after_takeover.status_code == 200
    assert after_takeover.json() == {"messages": []}

    # 3. Severe abuse -> CLOSED_ABUSE on first turn, then empty []
    r_abuse = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV900003", "tms_api_key": "tms_eval_key_123"},
    )
    conv_abuse = r_abuse.json()["conversation_id"]
    abuse_close = client.post(
        f"/api/eval/conversations/{conv_abuse}/messages",
        json={"text": "You useless idiots, go to hell!"},
    )
    assert abuse_close.status_code == 200
    assert len(abuse_close.json()["messages"]) == 1

    after_abuse = client.post(
        f"/api/eval/conversations/{conv_abuse}/messages",
        json={"text": "Are you still there?"},
    )
    assert after_abuse.status_code == 200
    assert after_abuse.json() == {"messages": []}

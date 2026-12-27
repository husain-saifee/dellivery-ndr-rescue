from __future__ import annotations

import asyncio
import json
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api import SSEBroadcaster
from app.config import reload_settings
from app.db.models import Conversation, Shipment, TimelineEvent, utcnow
from app.db.session import create_engine_and_session, get_db, init_db
from app.main import INDEX_HTML, app, get_tms_client
from app.tms.client import TMSClient
from app.workers.reminder import run_reminder_sweep


class OpsMockTMSBackend:
    def __init__(self) -> None:
        self.tenant_counter = 0
        self.writes: list[dict[str, Any]] = []
        self.ndrs: list[dict[str, Any]] = [
            {
                "ndr_id": "NDR_OPS_1",
                "awb": "DLV500001",
                "brand": "Wakefit",
                "reason_code": "CUSTOMER_NOT_REACHABLE",
                "courier_remark": "Phone switched off",
                "attempt_no": 1,
                "attempted_at": "2026-12-23T10:00:00Z",
                "payment_mode": "COD",
                "cod_amount": 899,
                "customer": {
                    "name": "Secret Customer Name",
                    "phone": "9876501234",
                    "preferred_language": "en",
                },
                "address": {
                    "line1": "77 Secret Street Apt 4B",
                    "city": "Mumbai",
                    "pincode": "400013",
                },
                "status": "open",
            },
            {
                "ndr_id": "NDR_OPS_2",
                "awb": "DLV500002",
                "brand": "Snitch",
                "reason_code": "ADDRESS_ISSUE",
                "courier_remark": "Landmark needed",
                "attempt_no": 2,
                "attempted_at": "2026-12-23T11:30:00Z",
                "payment_mode": "COD",
                "cod_amount": 1299,
                "customer": {
                    "name": "Hidden Buyer",
                    "phone": "9811199988",
                    "preferred_language": "hinglish",
                },
                "address": {
                    "line1": "19 Hidden Lane",
                    "city": "Delhi",
                    "pincode": "110001",
                },
                "status": "open",
            },
        ]
        self.shipments: dict[str, dict[str, Any]] = {
            item["awb"]: {
                "awb": item["awb"],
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
            for item in self.ndrs
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method

        if method == "POST" and path == "/v1/sandbox/tenants":
            self.tenant_counter += 1
            return httpx.Response(
                201,
                json={
                    "tenant_id": f"tenant_{self.tenant_counter}",
                    "api_key": "tms_sandbox_secret_key_999",
                    "ndr_events": len(self.ndrs),
                },
            )

        if method == "GET" and path == "/v1/ndr":
            awb = request.url.params.get("awb")
            if awb:
                matched = [n for n in self.ndrs if n["awb"] == awb]
                return httpx.Response(
                    200,
                    json={
                        "data": matched,
                        "page": 1,
                        "per_page": 50,
                        "total": len(matched),
                        "next_page": None,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "data": self.ndrs,
                    "page": 1,
                    "per_page": 50,
                    "total": len(self.ndrs),
                    "next_page": None,
                },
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
            return httpx.Response(
                200, json={"pincode": pin, "valid": valid, "serviceable": valid}
            )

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

        return httpx.Response(404, json={"detail": "Unhandled"})


@pytest.fixture
def ops_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "ops_api.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("ENABLE_BACKGROUND_WORKERS", "false")
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")
    monkeypatch.setenv("REMINDER_DELAY_SECONDS", "900")
    monkeypatch.setenv("REMINDER_ESCALATION_DELAY_SECONDS", "1800")
    reload_settings()

    engine, session_factory = create_engine_and_session(db_url)
    init_db(engine=engine, session_factory=session_factory, seed=True)

    backend = OpsMockTMSBackend()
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


def _assert_no_secrets_leaked(payload: Any) -> None:
    dumped = json.dumps(payload)
    assert "tms_api_key" not in dumped
    assert "tms_sandbox_secret_key_999" not in dumped
    assert "pii_vault" not in dumped
    assert "9876501234" not in dumped
    assert "77 Secret Street Apt 4B" not in dumped
    assert "9811199988" not in dumped
    assert "19 Hidden Lane" not in dumped

    if isinstance(payload, list):
        for item in payload:
            assert "Secret Customer Name" not in json.dumps(item)
            assert "Hidden Buyer" not in json.dumps(item)
    elif isinstance(payload, dict):
        for key in ("shipment", "timeline_events", "tms_actions", "voice_calls", "conversation"):
            if key in payload:
                sub = json.dumps(payload[key])
                assert "Secret Customer Name" not in sub
                assert "Hidden Buyer" not in sub
        for msg in payload.get("messages", []):
            assert "Secret Customer Name" not in msg.get("text_masked", "")
            assert "Hidden Buyer" not in msg.get("text_masked", "")


def test_ops_zero_denominator_metrics_and_health(ops_test_env) -> None:
    client, _sf, _backend = ops_test_env

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["eval_hooks_enabled"] is True

    metrics = client.get("/api/ops/metrics")
    assert metrics.status_code == 200
    m = metrics.json()
    assert m["contacted"] == 0
    assert m["resolved"] == 0
    assert m["rescued_count"] == 0
    assert m["rescued_pct"] == 0.0
    assert m["median_ttr_seconds"] == 0.0
    assert m["avg_cost_per_rescue_inr"] == 0.0
    assert m["total_cost_inr"] == 0.0


def test_chat_session_lifecycle_and_no_pii_leak(ops_test_env) -> None:
    client, _sf, backend = ops_test_env

    # Start chat session using explicit tms_api_key
    s_resp = client.post(
        "/api/chat/sessions",
        json={"awb": "DLV500001", "tms_api_key": "tms_sandbox_secret_key_999"},
    )
    assert s_resp.status_code == 200
    s_data = s_resp.json()
    conv_id = s_data["conversation"]["id"]
    assert s_data["shipment"]["awb"] == "DLV500001"
    assert len(s_data["messages"]) == 1
    _assert_no_secrets_leaked(s_data)

    # Resuming same AWB returns the existing active live conversation
    resume_resp = client.post("/api/chat/sessions", json={"awb": "DLV500001"})
    assert resume_resp.status_code == 200
    assert resume_resp.json()["conversation"]["id"] == conv_id

    # Customer schedules day after tomorrow evening & confirms
    m1 = client.post(
        f"/api/chat/sessions/{conv_id}/messages",
        json={"text": "Day after tomorrow evening please"},
    )
    assert m1.status_code == 200
    assert m1.json()["conversation"]["state"] == "AWAITING_CONFIRMATION"
    _assert_no_secrets_leaked(m1.json())

    m2 = client.post(
        f"/api/chat/sessions/{conv_id}/messages",
        json={"text": "Confirm"},
    )
    assert m2.status_code == 200
    assert m2.json()["conversation"]["state"] == "RESOLVED_RESCHEDULED"
    assert len(backend.writes) == 1
    _assert_no_secrets_leaked(m2.json())

    get_resp = client.get(f"/api/chat/sessions/{conv_id}")
    assert get_resp.status_code == 200
    assert len(get_resp.json()["messages"]) >= 5
    _assert_no_secrets_leaked(get_resp.json())

    # Metrics reflect 1 contacted, 1 rescued (100%)
    metrics = client.get("/api/ops/metrics").json()
    assert metrics["contacted"] == 1
    assert metrics["resolved"] == 1
    assert metrics["rescued_count"] == 1
    assert metrics["rescued_pct"] == 100.0


def test_ops_sandbox_seed_filters_takeover_remind_and_voice(ops_test_env) -> None:
    client, _sf, backend = ops_test_env

    # Seed sandbox (creates tenant, syncs NDRs, starts initial live conversations)
    seed_resp = client.post("/api/ops/sandbox/seed", json={"tenant_name": "Demo", "count": 2})
    assert seed_resp.status_code == 200
    seed_data = seed_resp.json()
    assert seed_data["ok"] is True
    assert seed_data["shipments_synced"] == 2
    _assert_no_secrets_leaked(seed_data)

    # Filter conversations by brand and search q
    all_convs = client.get("/api/ops/conversations").json()
    assert len(all_convs) == 2
    _assert_no_secrets_leaked(all_convs)

    filtered_brand = client.get("/api/ops/conversations?brand=Snitch").json()
    assert len(filtered_brand) == 1
    assert filtered_brand[0]["awb"] == "DLV500002"

    filtered_q = client.get("/api/ops/conversations?q=DLV500001").json()
    assert len(filtered_q) == 1
    conv_id = filtered_q[0]["id"]

    # Detail check: no PII/secrets, includes timeline_events
    detail = client.get(f"/api/ops/conversations/{conv_id}").json()
    assert detail["conversation"]["id"] == conv_id
    assert len(detail["timeline_events"]) >= 1
    _assert_no_secrets_leaked(detail)

    # Send 1 reminder -> succeeds; second call escalates + triggers voice fallback
    rem1 = client.post(f"/api/ops/conversations/{conv_id}/remind")
    assert rem1.status_code == 200
    assert rem1.json()["action"] == "reminded"

    # Toggle human takeover -> AI silenced, human ops reply works, remind returns 409
    tk_on = client.post(
        f"/api/ops/conversations/{conv_id}/takeover",
        json={"takeover": True},
    )
    assert tk_on.status_code == 200
    assert tk_on.json()["human_takeover"] is True

    rem_blocked = client.post(f"/api/ops/conversations/{conv_id}/remind")
    assert rem_blocked.status_code == 409

    # Customer sends message while takeover active -> AI replies nothing
    cust_msg = client.post(
        f"/api/chat/sessions/{conv_id}/messages",
        json={"text": "Hello anyone there?"},
    )
    assert cust_msg.status_code == 200
    assert cust_msg.json().get("replies", []) == []

    # Human ops sends reply
    ops_msg = client.post(
        f"/api/ops/conversations/{conv_id}/messages",
        json={"text": "Hi, Ops specialist here. Calling you shortly."},
    )
    assert ops_msg.status_code == 200
    assert ops_msg.json()["message"]["sender"] == "human_ops"

    # Manual voice fallback
    vf_resp = client.post(f"/api/ops/conversations/{conv_id}/voice-fallback")
    assert vf_resp.status_code == 200
    vf_data = vf_resp.json()
    assert vf_data["voice_call"]["awb"] == "DLV500001"
    _assert_no_secrets_leaked(vf_data)


def test_ops_address_redaction_in_tms_actions_and_brands_crud(ops_test_env) -> None:
    client, _sf, _backend = ops_test_env

    # Start chat for DLV500002 (ADDRESS_ISSUE)
    s_resp = client.post(
        "/api/chat/sessions",
        json={"awb": "DLV500002", "tms_api_key": "tms_sandbox_secret_key_999"},
    )
    conv_id = s_resp.json()["conversation"]["id"]

    # Provide updated address + confirm
    client.post(
        f"/api/chat/sessions/{conv_id}/messages",
        json={"text": "Flat 909 Rosewood Tower near Metro Station 560038"},
    )
    client.post(
        f"/api/chat/sessions/{conv_id}/messages",
        json={"text": "Yes, correct"},
    )

    detail = client.get(f"/api/ops/conversations/{conv_id}").json()
    _assert_no_secrets_leaked(detail)
    assert len(detail["tms_actions"]) == 1
    payload = detail["tms_actions"][0]["payload"]
    assert payload["pincode"] == "560038"
    assert payload["line1"] == "[ADDRESS_REDACTED]"
    for msg in detail["messages"]:
        assert "Flat 909 Rosewood Tower" not in msg["text_masked"]

    # G2 Brand Config CRUD
    brands = client.get("/api/ops/brands").json()
    assert len(brands) == 10

    bad_put = client.put(
        "/api/ops/brands/wakefit",
        json={"max_reschedule_days": 5, "tone": "formal"},
    )
    assert bad_put.status_code == 422

    bad_tone = client.put(
        "/api/ops/brands/wakefit",
        json={"max_reschedule_days": 2, "tone": "snarky"},
    )
    assert bad_tone.status_code == 422

    good_put = client.put(
        "/api/ops/brands/wakefit",
        json={
            "tone": "concise",
            "allowed_actions": ["reattempt", "prepaid"],
            "languages": ["en", "hinglish"],
            "max_reschedule_days": 2,
            "allow_prepaid_switch": True,
            "voice_fallback_enabled": False,
        },
    )
    assert good_put.status_code == 200
    updated = good_put.json()
    assert updated["tone"] == "concise"
    assert updated["max_reschedule_days"] == 2
    assert updated["voice_fallback_enabled"] is False


def test_reminder_sweep_ignores_eval_and_reminds_then_escalates_live(
    ops_test_env,
) -> None:
    client, session_factory, _backend = ops_test_env

    # Create 1 eval conversation and 1 live conversation via API
    eval_conv_id = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV500001", "tms_api_key": "tms_sandbox_secret_key_999"},
    ).json()["conversation_id"]

    live_conv_id = client.post(
        "/api/chat/sessions",
        json={"awb": "DLV500002", "tms_api_key": "tms_sandbox_secret_key_999"},
    ).json()["conversation"]["id"]

    # Backdate both conversations past REMINDER_DELAY_SECONDS (900s)
    now = utcnow()
    with session_factory() as db:
        for cid in (eval_conv_id, live_conv_id):
            c = db.get(Conversation, cid)
            assert c is not None
            c.last_message_at = now - timedelta(seconds=1000)
        db.commit()

        summary1 = asyncio.run(run_reminder_sweep(db, now=now, enforce_quiet_hours=False))
        assert summary1["reminded"] == 1
        assert summary1["escalated"] == 0

        eval_conv = db.get(Conversation, eval_conv_id)
        live_conv = db.get(Conversation, live_conv_id)
        assert eval_conv is not None and eval_conv.reminder_count == 0
        assert live_conv is not None and live_conv.reminder_count == 1

        # Backdate live conversation past REMINDER_ESCALATION_DELAY_SECONDS (1800s)
        live_conv.last_message_at = now - timedelta(seconds=1900)
        db.commit()

        summary2 = asyncio.run(run_reminder_sweep(db, now=now, enforce_quiet_hours=False))
        assert summary2["reminded"] == 0
        assert summary2["escalated"] == 1

        db.refresh(live_conv)
        assert live_conv.state == "ESCALATED_HUMAN"
        assert live_conv.needs_human is True
        assert live_conv.voice_fallback_status in {"QUEUED", "COMPLETED"}


def test_spa_routes_and_sse_broadcaster_sanitization(ops_test_env) -> None:
    client, _sf, _backend = ops_test_env

    # Unknown API routes still return 404 even when SPA is mounted
    api_missing = client.get("/api/nonexistent-endpoint")
    assert api_missing.status_code == 404

    if INDEX_HTML.exists():
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "text/html" in root_resp.headers["content-type"]

        chat_resp = client.get("/chat")
        assert chat_resp.status_code == 200
        assert "text/html" in chat_resp.headers["content-type"]

    # SSEBroadcaster strips forbidden secrets/PII before queuing events
    broadcaster = SSEBroadcaster()
    q = broadcaster.subscribe()
    broadcaster.publish(
        "conversation_updated",
        {
            "conversation_id": "c1",
            "tms_api_key": "tms_secret",
            "pii_vault": {"customer_phone": "9876543210"},
            "line1": "22 Secret Road",
        },
    )
    ev_type, payload_str = q.get_nowait()
    assert ev_type == "conversation_updated"
    assert "tms_secret" not in payload_str
    assert "9876543210" not in payload_str
    assert "22 Secret Road" not in payload_str
    assert "[ADDRESS_REDACTED]" in payload_str
    broadcaster.unsubscribe(q)


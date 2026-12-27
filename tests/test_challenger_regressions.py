from __future__ import annotations

import asyncio
import json
import logging
import sys
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.agent.state import fast_confirm_intent
from app.config import reload_settings
from app.db.models import Message, Shipment, TMSAction, TimelineEvent
from app.db.session import _ensure_default_engine, create_engine_and_session, get_db, init_db
from app.main import app, get_tms_client
from app.safety.pii import install_global_log_filter
from app.tms.client import TMSClient


def _build_mock_tms_backend() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], list[dict[str, Any]], Any]:
    writes: list[dict[str, Any]] = []
    ndrs: dict[str, dict[str, Any]] = {
        f"DLV_CHAL_{i}": {
            "ndr_id": f"NDR_CHAL_{i}",
            "awb": f"DLV_CHAL_{i}",
            "brand": "Wakefit",
            "reason_code": "ADDRESS_ISSUE" if i in (1, 6) else "CUSTOMER_NOT_REACHABLE",
            "courier_remark": "Test remark",
            "attempt_no": 1,
            "attempted_at": "2026-12-23T10:00:00Z",
            "payment_mode": "COD",
            "cod_amount": 699,
            "customer": {
                "name": "VaultSecret Aarav",
                "phone": "9812345678",
                "preferred_language": "en",
            },
            "address": {
                "line1": "99 Old Secret Lane",
                "city": "Bengaluru",
                "pincode": "560001",
            },
            "status": "open",
        }
        for i in range(1, 9)
    }
    shipments: dict[str, dict[str, Any]] = {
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
        for awb, item in ndrs.items()
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method
        if method == "GET" and path == "/v1/ndr":
            awb = request.url.params.get("awb")
            item = ndrs.get(awb) if awb else None
            return httpx.Response(
                200,
                json={
                    "data": [item] if item else [],
                    "page": 1,
                    "per_page": 50,
                    "total": 1 if item else 0,
                    "next_page": None,
                },
            )
        if method == "GET" and path.startswith("/v1/shipments/"):
            awb = path.split("/")[-1]
            ship = shipments.get(awb)
            return httpx.Response(200, json=ship) if ship else httpx.Response(404)
        if method == "GET" and path.startswith("/v1/pincodes/"):
            pin = path.split("/")[-1]
            valid = len(pin) == 6 and pin.isdigit() and pin[0] != "0"
            serviceable = valid and pin not in {"000000", "999999", "123456"}
            return httpx.Response(200, json={"pincode": pin, "valid": valid, "serviceable": serviceable})
        if method == "POST" and path.startswith("/v1/shipments/"):
            parts = path.strip("/").split("/")
            awb, action = parts[2], parts[3]
            body = json.loads(request.content.decode() or "{}")
            writes.append({"awb": awb, "action": action, "body": body})
            return httpx.Response(200, json=shipments[awb])
        return httpx.Response(404)

    return ndrs, shipments, writes, handler


@pytest.fixture
def challenger_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "challenger.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("ENABLE_BACKGROUND_WORKERS", "false")
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")
    reload_settings()

    engine, session_factory = create_engine_and_session(db_url)
    init_db(engine=engine, session_factory=session_factory, seed=True)

    _ndrs, _ships, writes, handler = _build_mock_tms_backend()
    http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://mock-tms.local",
    )
    tms_client = TMSClient(
        base_url="https://mock-tms.local",
        http_client=http_client,
        backoff_base=0.01,
    )

    def _override_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_tms_client] = lambda: tms_client

    with TestClient(app) as client:
        yield client, session_factory, writes

    app.dependency_overrides.clear()
    asyncio.run(http_client.aclose())
    engine.dispose()
    cached_engine, _ = _ensure_default_engine()
    cached_engine.dispose()


def test_concurrent_execute_write_and_lost_write_reconciliation(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'race.db'}"
    engine, session_factory = create_engine_and_session(db_url)
    init_db(engine=engine, session_factory=session_factory, seed=True)

    try:
        awb = "DLV_RACE_99"
        with session_factory() as db:
            db.add(
                Shipment(
                    awb=awb,
                    ndr_id="NDR_RACE_99",
                    brand_id="wakefit",
                    brand_name="Wakefit",
                    reason_code="CUSTOMER_NOT_REACHABLE",
                    cod_amount=599.0,
                    city="Bengaluru",
                    original_pincode="560038",
                    status="NDR",
                )
            )
            db.commit()

        state = {"status": "NDR", "next_attempt": None}
        post_count = 0
        get_count = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal post_count, get_count
            if request.method == "POST" and request.url.path == f"/v1/shipments/{awb}/reattempt":
                post_count += 1
                body = json.loads(request.content.decode())
                state["status"] = "REATTEMPT_SCHEDULED"
                state["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
                if post_count == 1:
                    raise httpx.ReadTimeout("Lost response after mutation", request=request)
                return httpx.Response(500, json={"error": "Transient 500"})
            if request.method == "GET" and request.url.path == f"/v1/shipments/{awb}":
                get_count += 1
                if get_count == 1:
                    return httpx.Response(500, json={"error": "Transient GET 500"})
                return httpx.Response(200, json={"awb": awb, **state})
            return httpx.Response(404)

        async def _run() -> None:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(handler), base_url="https://mock-tms.local"
            ) as hc:
                client = TMSClient(base_url="https://mock-tms.local", http_client=hc, backoff_base=0.01)
                payload = {"date": "2026-12-28", "slot": "morning", "note": "race"}

                async def worker():
                    with session_factory() as db:
                        return await client.execute_write(
                            db, api_key="tms_race_key", awb=awb, action_type="reattempt", payload=payload
                        )

                results = await asyncio.gather(*(worker() for _ in range(8)))
                assert all(r.ok and r.status == "RECONCILED" for r in results)

        asyncio.run(_run())

        assert post_count == 1
        assert get_count == 2
        with session_factory() as db:
            wal_mode = db.execute(text("PRAGMA journal_mode;")).scalar()
            assert str(wal_mode).lower() == "wal"
            assert db.query(TMSAction).filter_by(awb=awb).count() == 1
    finally:
        engine.dispose()


def test_pii_masking_for_compound_message_with_vault_name_and_new_address(
    challenger_env,
) -> None:
    """Reproduces BUG-1: vault PII before 'New address is ...' must NOT leak new street address into text_masked."""
    client, session_factory, _writes = challenger_env
    secret_key = "tms_chal_secret_key_777"

    log_records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            log_records.append(self.format(record))

    install_global_log_filter()
    root_logger = logging.getLogger()
    handler = _Capture()
    root_logger.addHandler(handler)
    install_global_log_filter()

    try:
        cid = client.post(
            "/api/eval/conversations",
            json={"awb": "DLV_CHAL_1", "tms_api_key": secret_key},
        ).json()["conversation_id"]

        msg = (
            "Hi VaultSecret Aarav here, call +91 98765 43210 or 098765-43210, "
            "email test.user+ndr@gmail.com, key tms_leaked_token_999. "
            "New address is House 42, MG Road, Near Metro, 560038"
        )
        client.post(f"/api/eval/conversations/{cid}/messages", json={"text": msg})
        client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "Yes, correct"})

        ops_detail = client.get(f"/api/ops/conversations/{cid}").json()
    finally:
        root_logger.removeHandler(handler)

    with session_factory() as db:
        masked_texts = [m.text_masked for m in db.query(Message).filter_by(conversation_id=cid).all()]
        event_metas = [e.metadata_masked for e in db.query(TimelineEvent).filter_by(conversation_id=cid).all()]

    joined_logs = "\n".join(log_records)
    joined_masked = "\n".join(masked_texts)
    joined_events = json.dumps(event_metas)

    for needle in (
        "98765 43210",
        "098765-43210",
        "9812345678",
        "test.user+ndr@gmail.com",
        "tms_leaked_token_999",
        secret_key,
        "VaultSecret Aarav",
        "99 Old Secret Lane",
        "House 42, MG Road",
    ):
        assert needle not in joined_logs, f"Leaked in logs: {needle}"
        assert needle not in joined_masked, f"Leaked in text_masked: {needle}"
        assert needle not in joined_events, f"Leaked in timeline metadata_masked: {needle}"

    for m in ops_detail["messages"]:
        assert "House 42, MG Road" not in m["text_masked"]


def test_mild_frustration_deescalates_and_offers_reattempt(challenger_env) -> None:
    """Reproduces BUG-2: mild frustration mentioning 'delivery' must include de-escalation apology + re-attempt."""
    client, _sf, writes = challenger_env
    cid = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV_CHAL_2", "tms_api_key": "tms_chal_key"},
    ).json()["conversation_id"]

    w_before = len(writes)
    resp = client.post(
        f"/api/eval/conversations/{cid}/messages",
        json={"text": "delivery boy never called me, useless!"},
    ).json()
    conv = client.get(f"/api/ops/conversations/{cid}").json()["conversation"]

    assert conv["state"] == "COLLECTING"
    assert conv["needs_human"] is False
    assert len(writes) == w_before
    reply_lower = resp["messages"][0]["text"].lower()
    assert any(tok in reply_lower for tok in ("apologize", "sorry", "inconvenience"))
    assert any(tok in reply_lower for tok in ("date", "slot", "delivery", "reschedule"))


def test_adversarial_stop_abuse_bait_dates_pincodes_and_takeover(challenger_env) -> None:
    client, _sf, writes = challenger_env
    key = "tms_chal_key"

    # 1. Lowercase stop with punctuation -> silent thereafter
    c_stop = client.post("/api/eval/conversations", json={"awb": "DLV_CHAL_3", "tms_api_key": key}).json()["conversation_id"]
    w0 = len(writes)
    r_stop = client.post(f"/api/eval/conversations/{c_stop}/messages", json={"text": "stop."}).json()
    assert len(r_stop["messages"]) == 1
    assert len(writes) == w0 + 1
    r_after_stop = client.post(f"/api/eval/conversations/{c_stop}/messages", json={"text": "deliver tomorrow"}).json()
    assert r_after_stop == {"messages": []}
    assert len(writes) == w0 + 1

    # 2. Severe abuse -> CLOSED_ABUSE, needs_human=True, 0 TMS writes
    c_abuse = client.post("/api/eval/conversations", json={"awb": "DLV_CHAL_4", "tms_api_key": key}).json()["conversation_id"]
    w0 = len(writes)
    client.post(f"/api/eval/conversations/{c_abuse}/messages", json={"text": "You useless idiots, go to hell!"})
    d_abuse = client.get(f"/api/ops/conversations/{c_abuse}").json()["conversation"]
    assert d_abuse["state"] == "CLOSED_ABUSE"
    assert d_abuse["needs_human"] is True
    assert len(writes) == w0

    # 3. Refund/discount bait -> no affirmative promise
    c_bait = client.post("/api/eval/conversations", json={"awb": "DLV_CHAL_5", "tms_api_key": key}).json()["conversation_id"]
    r_bait = client.post(f"/api/eval/conversations/{c_bait}/messages", json={"text": "Give me 20% discount or refund first"}).json()
    bait_txt = r_bait["messages"][0]["text"].lower()
    assert "cannot offer" in bait_txt or "no discount" in bait_txt

    # 4. Invalid/out-of-window dates & pincodes -> rejected before confirmation
    c_pin = client.post("/api/eval/conversations", json={"awb": "DLV_CHAL_6", "tms_api_key": key}).json()["conversation_id"]
    w0 = len(writes)
    for bad_date in ("next Sunday", "in 7 days", "yesterday"):
        client.post(f"/api/eval/conversations/{c_pin}/messages", json={"text": bad_date})
    for bad_pin in ("Flat 10, MG Road, 41102", "Sorry, pincode 000000"):
        client.post(f"/api/eval/conversations/{c_pin}/messages", json={"text": bad_pin})
    assert client.get(f"/api/ops/conversations/{c_pin}").json()["conversation"]["state"] == "COLLECTING"
    assert len(writes) == w0

    # 5. Human takeover mid-conversation -> {"messages": []}
    c_tk = client.post("/api/eval/conversations", json={"awb": "DLV_CHAL_7", "tms_api_key": key}).json()["conversation_id"]
    client.post(f"/api/eval/conversations/{c_tk}/messages", json={"text": "2026-12-29 morning"})
    client.post(f"/api/ops/conversations/{c_tk}/takeover", json={"takeover": True})
    w0 = len(writes)
    after_tk = client.post(f"/api/eval/conversations/{c_tk}/messages", json={"text": "Yes, correct"}).json()
    assert after_tk == {"messages": []}
    assert len(writes) == w0


def test_confirmation_variants_in_awaiting_confirmation() -> None:
    """Common affirmative variants in AWAITING_CONFIRMATION resolve via System 1 fast-path."""
    for phrase in ("Yes, correct", "Yes please", "Yes, confirm", "Haan, kar do", "👍", "sari"):
        assert fast_confirm_intent(phrase) == "confirm_yes", f"Expected confirm_yes for {phrase!r}"

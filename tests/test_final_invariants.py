from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.llm import (
    LLMAgentOutput,
    LLMClient,
    LLMExtractionResult,
    LLMUnavailableError,
    build_masked_prompt,
)
from app.agent.orchestrator import process_customer_message, start_conversation
from app.agent.pincode import check_pincode_serviceable
from app.agent.state import SlotState, build_ist_calendar_table, fast_confirm_intent
from app.config import reload_settings
from app.db.models import (
    Base,
    Conversation,
    Message,
    PincodeCache,
    Shipment,
    TMSAction,
    TimelineEvent,
    VoiceCall,
    hash_api_key,
    seed_brands,
)
from app.db.session import create_engine_and_session, get_db, init_db
from app.main import app, get_tms_client
from app.safety.guardrails import is_opt_out
from app.safety.pii import mask_ops_display_text, mask_text
from app.tms.adapter import is_state_applied
from app.tms.client import TMSAmbiguousError, TMSClient, TMSOptedOutError
from app.tms.rate_limiter import PerKeyRateLimiter
from app.voice.fallback import handle_voice_dtmf, trigger_voice_fallback
from app.workers.reminder import is_ist_quiet_hours, run_reminder_sweep


def _make_db(tmp_path: Path, name: str = "inv.db"):
    engine, sf = create_engine_and_session(f"sqlite:///{tmp_path / name}")
    init_db(engine=engine, session_factory=sf, seed=True)
    return engine, sf


def test_multitenant_composite_key_isolation_same_awb(tmp_path: Path) -> None:
    engine, sf = _make_db(tmp_path, "tenant.db")
    try:
        key_a, key_b = "tms_tenant_alpha", "tms_tenant_beta"
        ha, hb = hash_api_key(key_a), hash_api_key(key_b)
        assert ha != hb
        posts: list[tuple[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            auth = request.headers.get("Authorization", "")
            idem = request.headers.get("Idempotency-Key", "")
            if request.method == "POST" and request.url.path.endswith("/reattempt"):
                posts.append((auth, idem))
                body = json.loads(request.content.decode())
                return httpx.Response(200, json={"awb": "DLV_SHARED", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": body["date"], "slot": body["slot"]}})
            return httpx.Response(404)

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.tms") as hc:
                client = TMSClient(base_url="https://mock.tms", http_client=hc, rate_limiter=PerKeyRateLimiter(max_requests=100, window_seconds=1.0), backoff_base=0.005)
                with sf() as db:
                    for h, brand in ((ha, "Wakefit"), (hb, "Snitch")):
                        db.add(Shipment(tms_api_key_hash=h, awb="DLV_SHARED", brand_id=brand.lower(), brand_name=brand, reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=499.0, status="NDR"))
                    db.commit()
                    r1 = await client.execute_write(db, api_key=key_a, awb="DLV_SHARED", action_type="reattempt", payload={"date": "2026-12-28", "slot": "morning"})
                    r2 = await client.execute_write(db, api_key=key_b, awb="DLV_SHARED", action_type="reattempt", payload={"date": "2026-12-28", "slot": "morning"})
                    assert r1.idempotency_key != r2.idempotency_key
                    assert len(posts) == 2

        asyncio.run(run())
    finally:
        engine.dispose()


def test_delta_reconciliation_and_unreachable_get_aborts_blind_retry(tmp_path: Path) -> None:
    # Delta check: when baseline already matches date/slot, require timeline growth
    base = {"status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-28", "slot": "morning"}, "timeline": [{"event": "REATTEMPT_SCHEDULED"}]}
    same_tl = dict(base)
    grown_tl = {**base, "timeline": [{"event": "REATTEMPT_SCHEDULED"}, {"event": "REATTEMPT_SCHEDULED"}]}
    assert is_state_applied(same_tl, "reattempt", {"date": "2026-12-28", "slot": "morning"}, baseline_snapshot=base) is False
    assert is_state_applied(grown_tl, "reattempt", {"date": "2026-12-28", "slot": "morning"}, baseline_snapshot=base) is True

    # Unreachable reconcile GET -> raises TMSAmbiguousError with STRICTLY 1 POST (0 blind retries!)
    engine, sf = _make_db(tmp_path, "ambig.db")
    try:
        post_count = 0
        get_count = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal post_count, get_count
            if request.method == "POST":
                post_count += 1
                raise httpx.ReadTimeout("dropped", request=request)
            get_count += 1
            return httpx.Response(500, json={"error": "down"})

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.tms") as hc:
                client = TMSClient(base_url="https://mock.tms", http_client=hc, rate_limiter=PerKeyRateLimiter(max_requests=100, window_seconds=1.0), backoff_base=0.005)
                with sf() as db:
                    db.add(Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_AMBIG", brand_id="wakefit", brand_name="Wakefit", reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=500.0, status="NDR"))
                    db.commit()
                    with pytest.raises(TMSAmbiguousError):
                        await client.execute_write(db, api_key="k", awb="DLV_AMBIG", action_type="reattempt", payload={"date": "2026-12-28", "slot": "morning"})
                    act = db.query(TMSAction).filter_by(awb="DLV_AMBIG").one()
                    assert act.status == "AMBIGUOUS_UNRESOLVED"

        asyncio.run(run())
        assert post_count == 1
        assert get_count == 4  # Retried GET exhaustively, NEVER blind-retried POST!
    finally:
        engine.dispose()


def test_409_opted_out_and_permanent_db_pincode_cache(tmp_path: Path) -> None:
    engine, sf = _make_db(tmp_path, "optpin.db")
    try:
        pin_hits = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal pin_hits
            if request.method == "GET" and request.url.path.startswith("/v1/pincodes/"):
                pin_hits += 1
                pin = request.url.path.split("/")[-1]
                return httpx.Response(200, json={"pincode": pin, "valid": True, "serviceable": pin != "194101"})
            if request.method == "POST":
                return httpx.Response(409, json={"error": {"code": "OPTED_OUT", "message": "Customer opted out of messages"}})
            return httpx.Response(404)

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.tms") as hc:
                c1 = TMSClient(base_url="https://mock.tms", http_client=hc, rate_limiter=PerKeyRateLimiter(max_requests=100, window_seconds=1.0), backoff_base=0.005)
                c2 = TMSClient(base_url="https://mock.tms", http_client=hc, rate_limiter=PerKeyRateLimiter(max_requests=100, window_seconds=1.0), backoff_base=0.005)
                with sf() as db:
                    # 1st client hits network & persists permanently in pincode_cache
                    r1 = await check_pincode_serviceable("194101", tms_client=c1, tms_api_key="k", db=db)
                    assert r1.valid is True and r1.serviceable is False
                    assert db.get(PincodeCache, "194101") is not None
                    # Brand-new client (empty RAM cache) reads from DB with 0 TMS calls!
                    r2 = await check_pincode_serviceable("194101", tms_client=c2, tms_api_key="k", db=db)
                    assert r2.serviceable is False and r2.cached is True
                    assert pin_hits == 1

                    # 409 OPTED_OUT raises TMSOptedOutError & marks shipment opted_out=True
                    db.add(Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_OPT409", brand_id="wakefit", brand_name="Wakefit", reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=500.0, status="NDR"))
                    db.commit()
                    with pytest.raises(TMSOptedOutError):
                        await c1.execute_write(db, api_key="k", awb="DLV_OPT409", action_type="reattempt", payload={"date": "2026-12-28", "slot": "morning"})
                    sh = db.get(Shipment, (hash_api_key("k"), "DLV_OPT409"))
                    assert sh is not None and sh.opted_out is True

        asyncio.run(run())
    finally:
        engine.dispose()


def test_pii_upi_91phone_pan_aadhaar_card_and_short_name_word_boundary() -> None:
    vault = {"customer_name": "Dev", "customer_phone": "919876543210", "line1": "Main Road"}
    raw = (
        "Use my device for program! Pay via arjun@okicici or 9876543210@ybl, "
        "call 919876543210 or 91 9876543210, PAN ABCDE1234F, "
        "Aadhaar 2345 6789 0123, card 4111 2222 3333 4444."
    )
    masked = mask_text(raw, pii_vault=vault)
    for leak in ("arjun@okicici", "9876543210@ybl", "919876543210", "9876543210", "ABCDE1234F", "2345 6789 0123", "4111 2222 3333 4444"):
        assert leak not in masked, f"Leaked {leak} in {masked}"
    # Word-boundary + len >= 4 protects normal words ("device", "program")!
    assert "device" in masked
    assert "program" in masked
    assert "560038" in mask_text("pin 560038", pii_vault=vault)

    # Ops API display scrubber strips sensitive patterns even outside masked-mode toggle
    ops_clean = mask_ops_display_text("Call 919876543210 or pay arjun@okicici", vault)
    assert "919876543210" not in ops_clean
    assert "arjun@okicici" not in ops_clean

    # Indirect STOP opt-out phrases
    for p in ("stop all messages", "no more texts", "msg mat karo", "band karo msg", "number remove karo", "मुझे मैसेज मत करो"):
        assert is_opt_out(p) is True, p


def test_turn_n_plus_1_excludes_raw_address_and_emoji_fast_confirm(tmp_path: Path) -> None:
    assert fast_confirm_intent("👍") == "confirm_yes"
    assert fast_confirm_intent("👌") == "confirm_yes"
    assert fast_confirm_intent("sari") == "confirm_yes"
    assert fast_confirm_intent("👎") == "confirm_no"
    assert fast_confirm_intent("yes but evening") is None

    engine, sf = _make_db(tmp_path, "nplus1.db")
    try:
        captured_prompts: list[str] = []

        class _SpyLLM(LLMClient):
            def __init__(self) -> None:
                super().__init__(api_key="spy")

            async def classify_and_extract(self, **kwargs):
                prompt = build_masked_prompt(
                    text_masked=kwargs["text_masked"],
                    shipment_context=kwargs["shipment_context"],
                    slot_summary=kwargs["slot_summary"],
                    history_masked=kwargs["history_masked"],
                    current_state=kwargs["current_state"],
                    required_language=kwargs["required_language"],
                    required_script=kwargs["required_script"],
                    max_reschedule_days=kwargs["max_reschedule_days"],
                    reference_date=kwargs["reference_date"],
                )
                captured_prompts.append(prompt)
                if len(captured_prompts) == 1:
                    return LLMExtractionResult(intent="address_update", detected_language="en", address_line="Flat 909 Secret Palms", landmark="Near Hidden Gate", pincode="41102")
                return LLMExtractionResult(intent="address_update", detected_language="en", pincode="411021")

        async def run() -> None:
            with sf() as db:
                sh = Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_N1", brand_id="wakefit", brand_name="Wakefit", reason_code="ADDRESS_ISSUE", cod_amount=499.0, city="Pune", original_pincode="411001", preferred_language="en", pii_vault={"customer_name": "SecretName", "customer_phone": "9876543210", "line1": "Old Vault Street"})
                db.add(sh)
                db.commit()
                conv, opener = await start_conversation(db, sh, tms_api_key="k", source="eval")
                assert "SecretName" not in opener[0]
                await process_customer_message(db, conv, "My address is Flat 909 Secret Palms, Near Hidden Gate, 41102", llm_client=_SpyLLM())
                r2 = await process_customer_message(db, conv, "Sorry, 411021", llm_client=_SpyLLM())
                assert r2.state == "AWAITING_CONFIRMATION"
                # Turn 2 prompt MUST NOT contain raw Turn 1 address or Zone A vault PII!
                turn2_prompt = captured_prompts[1]
                assert "Flat 909 Secret Palms" not in turn2_prompt
                assert "Near Hidden Gate" not in turn2_prompt
                assert "SecretName" not in turn2_prompt
                assert "9876543210" not in turn2_prompt
                assert "Old Vault Street" not in turn2_prompt
                assert "[NEW_ADDRESS_CAPTURED]" in turn2_prompt or '"has_address_line1": true' in turn2_prompt

        asyncio.run(run())
    finally:
        engine.dispose()


def test_sunday_calendar_already_opted_out_and_two_turn_rto(tmp_path: Path) -> None:
    cal = build_ist_calendar_table(max_days=3, reference_date=date(2026, 12, 27))
    assert "2026-12-27 (Sunday)" in cal and "BLOCKED (Sunday)" in cal
    assert "2026-12-28 (Monday)" in cal and "ALLOWED" in cal

    engine, sf = _make_db(tmp_path, "rto_opt.db")
    try:
        async def run() -> None:
            with sf() as db:
                sh_opt = Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_PREOPT", brand_id="wakefit", brand_name="Wakefit", reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=499.0, status="NDR", opted_out=True)
                sh_ref = Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_REF", brand_id="snitch", brand_name="Snitch", reason_code="CUSTOMER_REFUSED", cod_amount=799.0, status="NDR", preferred_language="en")
                db.add_all([sh_opt, sh_ref])
                db.commit()
                c_opt, m_opt = await start_conversation(db, sh_opt, tms_api_key="k", source="eval")
                assert m_opt == [] and c_opt.state == "CLOSED_OPT_OUT"

                c_ref, m_ref = await start_conversation(db, sh_ref, tms_api_key="k", source="eval")
                assert "family member" in m_ref[0].lower()
                assert "Snitch" in m_ref[0] and "₹799" in m_ref[0]

        asyncio.run(run())
    finally:
        engine.dispose()


def test_quiet_hours_and_voice_dtmf_writes_real_tms(tmp_path: Path) -> None:
    assert is_ist_quiet_hours(datetime(2026, 12, 26, 21, 0, tzinfo=timezone.utc)) is True   # 02:30 IST
    assert is_ist_quiet_hours(datetime(2026, 12, 27, 6, 0, tzinfo=timezone.utc)) is False   # 11:30 IST

    engine, sf = _make_db(tmp_path, "dtmf.db")
    try:
        writes: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path.endswith("/reattempt"):
                body = json.loads(request.content.decode())
                writes.append(body)
                return httpx.Response(200, json={"awb": "DLV_IVR", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": body["date"], "slot": body["slot"]}})
            return httpx.Response(404)

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.tms") as hc:
                tms = TMSClient(base_url="https://mock.tms", http_client=hc, rate_limiter=PerKeyRateLimiter(max_requests=100, window_seconds=1.0), backoff_base=0.005)
                with sf() as db:
                    sh = Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_IVR", brand_id="wakefit", brand_name="Wakefit", reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=699.0, status="NDR", preferred_language="en")
                    db.add(sh)
                    db.commit()
                    conv, _ = await start_conversation(db, sh, tms_api_key="k", source="live")
                    vc = await trigger_voice_fallback(db, conv, sh)
                    res = await handle_voice_dtmf(db, vc, "1", tms_client=tms, reference_date=date(2026, 12, 27))
                    assert res["digit"] == "1"
                    assert len(writes) == 1
                    assert writes[0]["date"] == "2026-12-28" and writes[0]["slot"] == "morning"
                    db.refresh(conv)
                    assert conv.state == "RESOLVED_RESCHEDULED"

        asyncio.run(run())
    finally:
        engine.dispose()


@pytest.mark.real_llm_class
def test_real_gemini_client_escalates_when_unconfigured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    reload_settings()

    client = LLMClient()
    assert client.resolve_provider() == "unconfigured"
    with pytest.raises(LLMUnavailableError):
        asyncio.run(
            client.classify_and_extract(
                text_masked="tomorrow morning",
                shipment_context={"brand_name": "Wakefit"},
                history_masked=[],
            )
        )

    engine, sf = _make_db(tmp_path, "nollm.db")
    try:
        async def run() -> None:
            with sf() as db:
                sh = Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_NOLLM", brand_id="wakefit", brand_name="Wakefit", reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=500.0, status="NDR")
                db.add(sh)
                db.commit()
                conv, _ = await start_conversation(db, sh, tms_api_key="k", source="eval")
                res = await process_customer_message(db, conv, "tomorrow morning", llm_client=client)
                assert res.state == "ESCALATED_HUMAN"
                db.refresh(conv)
                assert conv.needs_human is True

        asyncio.run(run())
    finally:
        engine.dispose()


def test_ops_cost_parity_and_auto_takeover_on_human_reply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_url = f"sqlite:///{tmp_path / 'parity.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")
    monkeypatch.setenv("ENABLE_BACKGROUND_WORKERS", "false")
    reload_settings()

    engine, sf = create_engine_and_session(db_url)
    init_db(engine=engine, session_factory=sf, seed=True)

    def _override_db():
        db = sf()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as client:
        with sf() as db:
            sh = Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_PAR", brand_id="wakefit", brand_name="Wakefit", reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=999.0, status="NDR")
            db.add(sh)
            db.commit()
            conv, _ = asyncio.run(start_conversation(db, sh, tms_api_key="k", source="live"))
            cid = conv.id
            # Add 3 extra agent messages -> WA fee must STILL bill ONCE (₹0.15 per session)!
            for i in range(3):
                db.add(Message(conversation_id=cid, sender="agent", text_masked=f"m{i}", text_display=f"m{i}"))
            conv.state = "RESOLVED_RESCHEDULED"
            conv.outcome = "reattempt"
            db.commit()

        m_live = client.get("/api/ops/metrics?source=live").json()
        assert m_live["contacted"] == 1
        assert m_live["rescued_count"] == 1
        assert m_live["total_cost_inr"] == pytest.approx(0.15, abs=1e-4)
        assert m_live["avg_cost_per_rescue_inr"] == pytest.approx(0.15, abs=1e-4)
        assert m_live["rto_freight_saved_low_inr"] == 150.0
        assert client.get("/api/ops/metrics?source=eval").json()["contacted"] == 0

        # Sending a human ops message auto-pauses AI!
        rep = client.post(f"/api/ops/conversations/{cid}/messages", json={"text": "Ops checking in"})
        assert rep.status_code == 200
        assert rep.json()["conversation"]["human_takeover"] is True

    app.dependency_overrides.clear()
    engine.dispose()

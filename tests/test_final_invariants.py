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
                await process_customer_message(db, conv, "Delivery boy never called! Address is Flat 909 Secret Palms, Near Hidden Gate, 41102", llm_client=_SpyLLM())
                r2 = await process_customer_message(db, conv, "Sorry, nobody called again, 411021", llm_client=_SpyLLM())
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
def test_real_gemini_client_tier1_rescue_and_safe_escalation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GOOGLE_API_KEY", "")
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
                sh1 = Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_TIER1", brand_id="wakefit", brand_name="Wakefit", reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=500.0, status="NDR")
                sh2 = Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_NOLLM", brand_id="wakefit", brand_name="Wakefit", reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=500.0, status="NDR")
                db.add_all([sh1, sh2])
                db.commit()
                c1, _ = await start_conversation(db, sh1, tms_api_key="k", source="eval")
                r1 = await process_customer_message(db, c1, "tomorrow morning", llm_client=client)
                assert r1.state == "AWAITING_CONFIRMATION"
                assert r1.model_used == "tier1_fast_nlu"

                c2, _ = await start_conversation(db, sh2, tms_api_key="k", source="eval")
                r2 = await process_customer_message(db, c2, "Watchman might take it if I am stuck in a meeting later", llm_client=client)
                assert r2.state == "ESCALATED_HUMAN"
                db.refresh(c2)
                assert c2.needs_human is True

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


def test_uvicorn_access_tuple_o1_log_perf_and_unicode_digit_pii() -> None:
    import logging
    import time
    from app.safety.pii import PIIRedactingFilter, register_pii_vault

    flt = PIIRedactingFilter()
    rec = logging.LogRecord(
        name="uvicorn.access", level=logging.INFO, pathname=__file__, lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:5000", "GET", "/v1/shipments?phone=9876543210&key=tms_secret1234", "1.1", 200),
        exc_info=None,
    )
    assert flt.filter(rec) is True
    assert isinstance(rec.args, tuple) and len(rec.args) == 5
    assert isinstance(rec.args[4], int) and rec.args[4] == 200
    assert "9876543210" not in rec.args[2] and "tms_secret1234" not in rec.args[2]
    assert rec.getMessage().endswith("200")

    # O(1) log perf even after registering 500 vaults
    for i in range(500):
        register_pii_vault({"customer_name": f"LongName{i}", "customer_phone": f"98765{i:05d}", "line1": f"Street Address Number {i}"})
    t0 = time.perf_counter()
    for _ in range(1000):
        r = logging.LogRecord("httpx", logging.INFO, __file__, 1, "GET /v1/ndr ok %s", ("200",), None)
        flt.filter(r)
    assert (time.perf_counter() - t0) < 0.5

    # Devanagari & Tamil digit PII masking
    hi_masked = mask_text("मेरा नंबर ९८७६५४३२१० और पिन ५६००३८", pii_vault=None)
    ta_masked = mask_ops_display_text("அழைக்க ௯௮௭௬௫௪௩௨௧௦ பின்கோடு ௬௦௦௦௨௦")
    assert "9876543210" not in hi_masked and "[PHONE]" in hi_masked and "560038" in hi_masked
    assert "9876543210" not in ta_masked and "[PHONE]" in ta_masked and "600020" in ta_masked


def test_dates_negation_explicit_clocks_and_house_num_guard() -> None:
    from app.agent.dates import parse_and_validate_date, parse_slot

    sat = date(2026, 12, 26)
    assert parse_and_validate_date("Aaj nahi, kal shaam bhej do", reference_date=sat).iso_date == "2026-12-27" or parse_and_validate_date("Aaj nahi, kal shaam bhej do", reference_date=sat).error_reason == "sunday"
    mon = date(2026, 12, 28)
    assert parse_and_validate_date("Aaj nahi, kal shaam bhej do", reference_date=mon).iso_date == "2026-12-29"
    assert parse_and_validate_date("Not today, tomorrow morning", reference_date=mon).iso_date == "2026-12-29"
    assert parse_and_validate_date("இன்று வேண்டாம், நாளை காலை", reference_date=mon).iso_date == "2026-12-29"
    assert parse_and_validate_date("29 Dec", reference_date=mon).iso_date == "2026-12-29"
    assert parse_and_validate_date("29/12", reference_date=mon).iso_date == "2026-12-29"
    assert parse_and_validate_date("29 tarikh", reference_date=mon).iso_date == "2026-12-29"
    assert parse_and_validate_date("29 तारीख", reference_date=mon).iso_date == "2026-12-29"
    # House number "12/3" must NOT parse as March 12!
    assert parse_and_validate_date("Flat 12/3, MG Road, 560038", reference_date=mon).error_reason == "unrecognized"

    assert parse_slot("Not morning, evening works") == "evening"
    assert parse_slot("17:00") == "evening"
    assert parse_slot("09:30") == "morning"
    assert parse_slot("10 baje") == "morning"
    assert parse_slot("6 baje") == "evening"
    assert parse_slot("காலை 10 மணிக்கு") == "morning"


def test_already_paid_retracted_rto_compound_bait_no_landmark_chain_and_aba_reopen(tmp_path: Path) -> None:
    engine, sf = _make_db(tmp_path, "edges.db")
    try:
        tms_writes: list[tuple[str, str, str, dict[str, Any]]] = []
        ship_state: dict[str, dict[str, Any]] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if request.method == "GET" and path.startswith("/v1/pincodes/"):
                pin = path.split("/")[-1]
                return httpx.Response(200, json={"pincode": pin, "valid": len(pin) == 6, "serviceable": pin != "999999"})
            if request.method == "GET" and path.startswith("/v1/shipments/"):
                awb = path.split("/")[-1]
                return httpx.Response(200, json=ship_state[awb])
            if request.method == "POST" and path.startswith("/v1/shipments/"):
                parts = path.strip("/").split("/")
                awb, act = parts[2], parts[3]
                body = json.loads(request.content.decode() or "{}")
                idem = request.headers.get("Idempotency-Key", "")
                tms_writes.append((awb, act, idem, body))
                st = ship_state[awb]
                if act == "reattempt":
                    st["status"] = "REATTEMPT_SCHEDULED"
                    st["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
                elif act == "address":
                    st["address"] = {"line1": body["line1"], "landmark": body.get("landmark", ""), "pincode": body["pincode"]}
                elif act == "rto":
                    st["status"] = "RTO_CONFIRMED"
                return httpx.Response(200, json=st)
            return httpx.Response(404)

        async def run() -> None:
            ref = date(2026, 12, 27)  # Sunday -> tomorrow is 2026-12-28 Monday
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://mock.tms") as hc:
                tms = TMSClient(base_url="https://mock.tms", http_client=hc, rate_limiter=PerKeyRateLimiter(max_requests=100, window_seconds=1.0), backoff_base=0.005)
                no_llm = LLMClient(api_key="")
                with sf() as db:
                    for awb, rc, city in (
                        ("DLV_PAID", "COD_NOT_READY", "Bengaluru"),
                        ("DLV_RET", "CUSTOMER_REFUSED", "Delhi"),
                        ("DLV_BAIT1", "COD_NOT_READY", "Mumbai"),
                        ("DLV_BAIT2", "ADDRESS_ISSUE", "Pune"),
                        ("DLV_NOLM", "ADDRESS_ISSUE", "Pune"),
                        ("DLV_CHAIN", "ADDRESS_ISSUE", "Bengaluru"),
                        ("DLV_ABA", "CUSTOMER_NOT_REACHABLE", "Chennai"),
                        ("DLV_RTO_LOCK", "CUSTOMER_REFUSED", "Mumbai"),
                    ):
                        db.add(Shipment(tms_api_key_hash=hash_api_key("k"), awb=awb, brand_id="wakefit", brand_name="Wakefit", reason_code=rc, cod_amount=799.0, city=city, original_pincode="560001", preferred_language=None, status="NDR"))
                        ship_state[awb] = {"awb": awb, "status": "NDR", "payment_mode": "COD", "address": {"city": city, "pincode": "560001"}, "next_attempt": None, "timeline": []}
                    db.commit()

                    # 0. infer_lang_from_city=False default -> Chennai with null lang opens in EN, switches to TA on Turn 1
                    c_aba, opener_aba = await start_conversation(db, db.get(Shipment, (hash_api_key("k"), "DLV_ABA")), tms_api_key="k", source="eval")
                    assert c_aba.language == "en" and "Wakefit" in opener_aba[0]

                    # 1. already_paid -> ESCALATED_HUMAN, zero /payment-mode writes
                    c_paid, _ = await start_conversation(db, db.get(Shipment, (hash_api_key("k"), "DLV_PAID")), tms_api_key="k", source="eval")
                    r_paid = await process_customer_message(db, c_paid, "I already paid via UPI yesterday", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert r_paid.state == "ESCALATED_HUMAN" and c_paid.needs_human is True
                    assert not any(w[0] == "DLV_PAID" for w in tms_writes)

                    # 2. Retracted RTO -> reattempt (NOT rto) via best_effort_fallback
                    c_ret, _ = await start_conversation(db, db.get(Shipment, (hash_api_key("k"), "DLV_RET")), tms_api_key="k", source="eval")
                    r_ret = await process_customer_message(db, c_ret, "I did not order this, wait my brother ordered it! Deliver tomorrow evening", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert r_ret.intent == "reattempt" and r_ret.state == "AWAITING_CONFIRMATION"

                    # 3. Compound "10% discount doge toh kal subah" -> refusal + slot confirm
                    c_b1, _ = await start_conversation(db, db.get(Shipment, (hash_api_key("k"), "DLV_BAIT1")), tms_api_key="k", source="eval")
                    r_b1 = await process_customer_message(db, c_b1, "10% discount doge toh kal subah deliver kar do", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert r_b1.intent == "no_promise" and r_b1.state == "AWAITING_CONFIRMATION" and "2026-12-28" in r_b1.messages[0]
                    await process_customer_message(db, c_b1, "👍", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert ship_state["DLV_BAIT1"]["next_attempt"] == {"date": "2026-12-28", "slot": "morning"}

                    # 4. Compound no_promise + address -> refusal + address confirm
                    c_b2, _ = await start_conversation(db, db.get(Shipment, (hash_api_key("k"), "DLV_BAIT2")), tms_api_key="k", source="eval")
                    r_b2 = await process_customer_message(db, c_b2, "Give 10% off and deliver Flat 7, Green Park, near Park Gate, 411021", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert r_b2.intent == "no_promise" and r_b2.state == "AWAITING_CONFIRMATION" and "411021" in r_b2.messages[0]

                    # 5. "no landmark" -> asks once, never blocks address_update
                    c_nl, _ = await start_conversation(db, db.get(Shipment, (hash_api_key("k"), "DLV_NOLM")), tms_api_key="k", source="eval")
                    rn1 = await process_customer_message(db, c_nl, "Flat 7, Green Park, 411021", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert rn1.state == "COLLECTING" and "landmark" in rn1.messages[0].lower()
                    rn2 = await process_customer_message(db, c_nl, "no landmark", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert rn2.state == "AWAITING_CONFIRMATION"
                    await process_customer_message(db, c_nl, "Yes", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert ship_state["DLV_NOLM"]["address"]["pincode"] == "411021"

                    # 6. One-shot address + slot chaining -> address then reattempt sequentially
                    c_ch, _ = await start_conversation(db, db.get(Shipment, (hash_api_key("k"), "DLV_CHAIN")), tms_api_key="k", source="eval")
                    rc1 = await process_customer_message(db, c_ch, "Flat 21, Oak Residency, near City Mall, 560038, deliver tomorrow morning", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert rc1.state == "AWAITING_CONFIRMATION"
                    await process_customer_message(db, c_ch, "Yes", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    chain_actions = [w[1] for w in tms_writes if w[0] == "DLV_CHAIN"]
                    assert chain_actions == ["address", "reattempt"]

                    # 7. A -> B -> A reopen of RESOLVED_RESCHEDULED bumps seq=2; duplicate stays idempotent
                    ra1 = await process_customer_message(db, c_aba, "நாளை மாலை டெலிவரி செய்யுங்கள்", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert c_aba.language == "ta" and ra1.state == "AWAITING_CONFIRMATION"
                    await process_customer_message(db, c_aba, "ஆம்", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert ship_state["DLV_ABA"]["next_attempt"] == {"date": "2026-12-28", "slot": "evening"}
                    # Change A -> B
                    await process_customer_message(db, c_aba, "2026-12-29 morning", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    await process_customer_message(db, c_aba, "Yes", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert ship_state["DLV_ABA"]["next_attempt"] == {"date": "2026-12-29", "slot": "morning"}
                    # Revert B -> A (must bump seq=2!)
                    await process_customer_message(db, c_aba, "2026-12-28 evening", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    await process_customer_message(db, c_aba, "Yes", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    aba_keys = [w[2] for w in tms_writes if w[0] == "DLV_ABA"]
                    assert len(aba_keys) == 3 and aba_keys[0] != aba_keys[2]
                    assert ship_state["DLV_ABA"]["next_attempt"] == {"date": "2026-12-28", "slot": "evening"}

                    # 8. RESOLVED_RTO_CONFIRMED stays permanently locked
                    c_rto, _ = await start_conversation(db, db.get(Shipment, (hash_api_key("k"), "DLV_RTO_LOCK")), tms_api_key="k", source="eval")
                    await process_customer_message(db, c_rto, "Cancel my order", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    await process_customer_message(db, c_rto, "Yes", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    rr = await process_customer_message(db, c_rto, "Actually deliver tomorrow morning", tms_client=tms, llm_client=no_llm, reference_date=ref)
                    assert rr.state == "RESOLVED_RTO_CONFIRMED"
                    assert [w[1] for w in tms_writes if w[0] == "DLV_RTO_LOCK"] == ["rto"]

        asyncio.run(run())
    finally:
        engine.dispose()


def test_tms_wall_clock_deadlines_webhook_tick_and_enhanced_metrics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    # 1. Wall-clock deadline caps slow 429 Retry-After immediately (0 hangs)
    engine_d, sf_d = _make_db(tmp_path, "dead.db")
    try:
        def slow_429(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, headers={"Retry-After": "60"}, json={"error": "rate_limited"})

        async def run_dl() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(slow_429), base_url="https://mock.tms") as hc:
                c = TMSClient(base_url="https://mock.tms", http_client=hc, get_deadline_seconds=0.3, write_deadline_seconds=0.3, backoff_base=0.01)
                with sf_d() as db:
                    db.add(Shipment(tms_api_key_hash=hash_api_key("k"), awb="DLV_429", brand_id="wakefit", brand_name="Wakefit", reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=500.0, status="NDR"))
                    db.commit()
                    t0 = time.monotonic()
                    with pytest.raises(Exception):
                        await c.execute_write(db, api_key="k", awb="DLV_429", action_type="reattempt", payload={"date": "2026-12-28", "slot": "morning"})
                    assert (time.monotonic() - t0) < 1.5

        asyncio.run(run_dl())
    finally:
        engine_d.dispose()

    # 2. Webhook secret/dedup + eval tick + enhanced metrics (cod_at_risk_inr, cod_rescued_inr, duplicate_writes_prevented, by_reason)
    db_url = f"sqlite:///{tmp_path / 'wh.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")
    monkeypatch.setenv("ENABLE_BACKGROUND_WORKERS", "false")
    monkeypatch.setenv("TMS_WEBHOOK_SECRET", "s3cr3t")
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
        app.state.default_tms_api_key = "tms_wh_key"
        body = {"data": {"awb": "DLV_WH1", "ndr_id": "NDR_WH_1", "brand": "Wakefit", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "cod_amount": 1200, "address": {"city": "Pune", "pincode": "411001"}}}
        assert client.post("/api/webhooks/tms", json=body).status_code == 401
        r1 = client.post("/api/webhooks/tms", json=body, headers={"X-Webhook-Secret": "s3cr3t"})
        assert r1.status_code == 200 and r1.json()["status"] == "started"
        cid = r1.json()["conversation_id"]
        r2 = client.post("/api/webhooks/tms", json=body, headers={"X-Webhook-Secret": "s3cr3t"})
        assert r2.status_code == 200 and r2.json()["status"] == "duplicate"

        t1 = client.post(f"/api/eval/conversations/{cid}/tick", json={"advance_seconds": 900})
        assert t1.status_code == 200 and t1.json()["action"] == "reminded"
        t2 = client.post(f"/api/eval/conversations/{cid}/tick", json={})
        assert t2.status_code == 200 and t2.json()["action"] == "escalated"

        m = client.get("/api/ops/metrics").json()
        assert m["cod_at_risk_inr"] == 1200.0
        assert "cod_rescued_inr" in m and "duplicate_writes_prevented" in m
        assert m["by_reason"]["ADDRESS_ISSUE"]["total"] == 1

    app.dependency_overrides.clear()
    engine.dispose()


def test_red_team_regressions_dophr_link_optout_fake_claim_and_det_date() -> None:
    from app.agent.dates import parse_slot
    from app.agent.fast_nlu import is_already_paid
    from app.agent.policy import PolicyContext, evaluate_turn

    # 1. 'dophr' abbreviation maps to afternoon
    assert parse_slot("abhi ni le skta, parso dophr chalega") == "afternoon"

    # 2. 'link mat bhejo' / 'लिंक मत भेजो' must NOT trigger opt-out; 'msg mat bhejo' MUST
    assert is_opt_out("मैंने पहले ही ऑनलाइन भुगतान कर दिया है, दोबारा लिंक मत भेजो") is False
    assert is_opt_out("Payment done, link mat bhejo") is False
    assert is_opt_out("bas karo yaar, baar baar msg mat bhejo") is True

    # 3. Indirect already_paid phrasing
    assert is_already_paid("bhai paise pehle hi gpay se de diye hain") is True
    assert is_already_paid("मैंने पहले ही ऑनलाइन भुगतान कर दिया है, दोबारा लिंक मत भेजो") is True

    # 4. Deterministic 'naalai' overrides off-by-1 LLM slot_date (2026-12-31 -> 2026-12-30 on REF 2026-12-29)
    ctx = PolicyContext(
        current_state="COLLECTING", language="ta", script="tamil", brand_name="Wakefit",
        brand_actions=["reattempt", "address_update", "prepaid", "rto"], brand_max_days=3,
        brand_allow_prepaid=True, cod_amount=899.0, city="Chennai", off_topic_count=0,
        slots=SlotState(), reference_date=date(2026, 12, 29),
    )
    ext_off = LLMExtractionResult(intent="no_promise", detected_language="ta", slot_date="2026-12-31", slot_window="evening")
    dec_date = evaluate_turn(ctx, ext_off, "10% discount kedaikuma? illana paravalla naalai maalai anupunga")
    assert dec_date.slots.reattempt_date == "2026-12-30"
    assert dec_date.next_state == "AWAITING_CONFIRMATION"

    # 5. Fake booking claim in LLM draft_reply on clarify is stripped in favor of safe template
    ctx_hi = PolicyContext(
        current_state="COLLECTING", language="hinglish", script="latin", brand_name="Wakefit",
        brand_actions=["reattempt", "address_update", "prepaid", "rto"], brand_max_days=3,
        brand_allow_prepaid=True, cod_amount=899.0, city="Delhi", off_topic_count=0,
        slots=SlotState(), reference_date=date(2026, 12, 29),
    )
    ext_fake = LLMExtractionResult(
        intent="clarify", detected_language="hinglish",
        draft_reply="Shukriya! Aapke order ko parso dopahar ke slot ke liye schedule kiya ja raha hai.",
    )
    dec_fake = evaluate_turn(ctx_hi, ext_fake, "haan")
    assert "schedule kiya ja raha hai" not in dec_fake.reply_display.lower()

    # 6. LLM saying 'prepaid' when customer actually said already_paid is overridden deterministically
    ext_pre = LLMExtractionResult(intent="prepaid", detected_language="hinglish", switch_to_prepaid=True)
    dec_paid = evaluate_turn(ctx_hi, ext_pre, "bhai paise pehle hi gpay se de diye hain")
    assert dec_paid.intent == "already_paid" and dec_paid.next_state == "ESCALATED_HUMAN" and dec_paid.tms_write is None


@pytest.mark.real_llm_class
def test_byok_gemini_header_isolated_and_never_persisted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.safety.pii import _mask_for_log

    engine, sf = _make_db(tmp_path, "byok.db")
    captured_keys: list[str | None] = []
    fake_byok = "test-session-key-never-persist-9988"

    async def fake_classify(self: LLMClient, **kwargs: Any) -> LLMExtractionResult:
        captured_keys.append(self._explicit_api_key)
        return LLMExtractionResult(
            intent="clarify",
            detected_language="en",
            draft_reply="Happy to help — what day works best?",
            model_used="gemini-3.5-flash-lite",
        )

    def override_get_db():
        with sf() as db:
            yield db

    monkeypatch.setattr(LLMClient, "classify_and_extract", fake_classify)
    app.dependency_overrides[get_db] = override_get_db
    try:
        with sf() as db:
            ship = Shipment(
                tms_api_key_hash="default",
                awb="DLV_BYOK_1",
                brand_id="wakefit",
                brand_name="Wakefit",
                reason_code="CUSTOMER_NOT_REACHABLE",
                cod_amount=799.0,
                status="NDR",
                pii_vault={"customer_name": "Asha"},
            )
            db.add(ship)
            db.commit()

        with TestClient(app) as client:
            sess = client.post("/api/chat/sessions", json={"awb": "DLV_BYOK_1"})
            assert sess.status_code == 200
            conv_id = sess.json()["conversation"]["id"]

            # Ambiguous compound turn bypasses Tier-1 fast_nlu and hits LLMClient
            r_hdr = client.post(
                f"/api/chat/sessions/{conv_id}/messages",
                json={"text": "hmm maybe later after checking with my office friend"},
                headers={"X-Gemini-Api-Key": fake_byok},
            )
            assert r_hdr.status_code == 200
            body = r_hdr.json()
            assert body["model_used"] == "gemini-3.5-flash-lite"
            assert fake_byok not in json.dumps(body)
            assert captured_keys == [fake_byok]
            assert fake_byok not in _mask_for_log(f"leaky {fake_byok} line")

            r_none = client.post(
                f"/api/chat/sessions/{conv_id}/messages",
                json={"text": "give me 10% discount or explain your policy please"},
            )
            assert r_none.status_code == 200
            assert len(captured_keys) == 2, f"unexpected model_used={r_none.json().get('model_used')}"
            assert captured_keys[-1] is None

        with sf() as db:
            conv = db.get(Conversation, conv_id)
            assert conv is not None
            assert fake_byok not in (conv.tms_api_key or "")
            assert all(fake_byok not in (m.text_display or "") and fake_byok not in (m.text_masked or "") for m in db.query(Message).all())
            assert all(fake_byok not in json.dumps(ev.metadata_masked or {}) for ev in db.query(TimelineEvent).all())
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_normalize_database_url_for_neon_psycopg() -> None:
    from app.db.session import normalize_database_url

    assert normalize_database_url("postgres://u:p@ep-abc-pooler.aws.neon.tech/neondb?sslmode=require") == (
        "postgresql+psycopg://u:p@ep-abc-pooler.aws.neon.tech/neondb?sslmode=require"
    )
    assert normalize_database_url("postgresql://u:p@ep-abc-pooler.aws.neon.tech/neondb?sslmode=require") == (
        "postgresql+psycopg://u:p@ep-abc-pooler.aws.neon.tech/neondb?sslmode=require"
    )
    assert normalize_database_url("postgresql+psycopg://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    assert normalize_database_url("sqlite:///./ndr_rescue.db") == "sqlite:///./ndr_rescue.db"

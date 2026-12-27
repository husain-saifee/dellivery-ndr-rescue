from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.agent.dates import (
    get_ist_today,
    parse_and_validate_date,
    parse_slot,
    valid_reschedule_dates,
)
from app.agent.language import (
    detect_language_and_script,
    enforce_brand_language,
    verify_script_match,
)
from app.agent.llm import LLMClient
from app.agent.orchestrator import (
    process_customer_message,
    send_reminder_or_escalate,
    start_conversation,
)
from app.agent.pincode import (
    check_pincode_serviceable,
    is_valid_indian_pincode,
)
from app.db.models import (
    Base,
    BrandConfig,
    Shipment,
    TimelineEvent,
    VoiceCall,
    seed_brands,
)
from app.db.session import create_engine_and_session
from app.tms.client import TMSWriteResult


class TMSTerminalError(Exception):
    pass


class _MockTMS:
    def __init__(self, *, fail_terminal: bool = False) -> None:
        self.writes: list[dict] = []
        self.pincode_calls: list[str] = []
        self.fail_terminal = fail_terminal

    async def check_pincode(self, api_key: str, pincode: str) -> dict:
        self.pincode_calls.append(pincode)
        return {
            "pincode": pincode,
            "valid": len(pincode) == 6 and pincode[0] != "0",
            "serviceable": pincode not in {"000000", "999999", "123456"},
        }

    async def execute_write(self, **kwargs) -> dict:
        if self.fail_terminal:
            raise TMSTerminalError("422 invalid payload")
        self.writes.append(kwargs)
        if kwargs["action_type"] == "payment_mode":
            return TMSWriteResult(
                ok=True,
                status="CONFIRMED",
                idempotency_key="idem_prepaid",
                shipment={"awb": kwargs["awb"], "payment_mode": "PREPAID_PENDING"},
                payment_link=f"https://pay.dellivery.example/custom/{kwargs['awb']}",
            )
        return {"ok": True}


def _make_db(tmp_path: Path) -> Session:
    db_file = tmp_path / "agent_voice_test.db"
    engine, session_factory = create_engine_and_session(f"sqlite:///{db_file}")
    Base.metadata.create_all(bind=engine)
    with session_factory() as db:
        seed_brands(db)
    return session_factory()


def test_language_detection_script_locking_and_brand_fallback() -> None:
    assert detect_language_and_script("हाँ चाहिए, परसों शाम में आ जाइए।") == ("hi", "devanagari")
    assert detect_language_and_script("ஆம் வேண்டும். நாளை மாலை வாருங்கள்.") == ("ta", "tamil")
    assert detect_language_and_script("Main ghar pe nahi tha, parso subah theek hai") == ("hinglish", "latin")
    assert detect_language_and_script("Please deliver tomorrow evening") == ("en", "latin")
    # Ambiguous short ack preserves preferred language
    assert detect_language_and_script("Yes", preferred_language="ta") == ("ta", "tamil")
    assert detect_language_and_script("ok", preferred_language="hi") == ("hi", "devanagari")

    assert verify_script_match("कल शाम को डिलीवरी", "devanagari") is True
    assert verify_script_match("Tomorrow evening", "devanagari") is False
    assert verify_script_match("நாளை மாலை", "tamil") is True
    assert verify_script_match("Tomorrow evening", "latin") is True

    # Brand restricts languages to ["en", "hi"] -> Tamil falls back to brand[0] ("en")
    assert enforce_brand_language("ta", "tamil", ["en", "hi"]) == ("en", "latin")


def test_pincode_validation_serviceability_and_caching() -> None:
    assert is_valid_indian_pincode("560038") is True
    assert is_valid_indian_pincode("41102") is False
    assert is_valid_indian_pincode("11001") is False
    assert is_valid_indian_pincode("000000") is False

    tms = _MockTMS()
    r_bad = asyncio.run(check_pincode_serviceable("41102", tms_client=tms, tms_api_key="tms_1"))
    assert r_bad.valid is False and r_bad.serviceable is False
    assert tms.pincode_calls == []  # 0 TMS calls for invalid format

    r_zero = asyncio.run(check_pincode_serviceable("000000", tms_client=tms, tms_api_key="tms_1"))
    assert r_zero.valid is False and r_zero.serviceable is False
    assert tms.pincode_calls == []

    r_unserv = asyncio.run(check_pincode_serviceable("999999", tms_client=tms, tms_api_key="tms_1"))
    assert r_unserv.valid is True and r_unserv.serviceable is False
    assert tms.pincode_calls == ["999999"]

    r_ok1 = asyncio.run(check_pincode_serviceable("560038", tms_client=tms, tms_api_key="tms_1"))
    assert r_ok1.serviceable is True
    assert len(tms.pincode_calls) == 2


def test_date_and_slot_validation_ist_and_no_sundays() -> None:
    # Friday 2026-12-25 -> +2 is Sunday 2026-12-27 (excluded!)
    fri = date(2026, 12, 25)
    valid = valid_reschedule_dates(max_days=3, reference_date=fri)
    assert all(d.weekday() != 6 for d in valid)
    assert date(2026, 12, 27) not in valid
    assert [d.isoformat() for d in valid] == ["2026-12-25", "2026-12-26", "2026-12-28"]

    # Requesting Sunday ("day after tomorrow" from Friday, or explicit "Sunday"/"रविवार"/"ஞாயிறு")
    res_sun1 = parse_and_validate_date("day after tomorrow", reference_date=fri)
    assert res_sun1.ok is False and res_sun1.error_reason == "sunday"
    res_sun2 = parse_and_validate_date("रविवार सुबह", reference_date=fri)
    assert res_sun2.ok is False and res_sun2.error_reason == "sunday"
    res_sun3 = parse_and_validate_date("ஞாயிறு காலை", reference_date=fri)
    assert res_sun3.ok is False and res_sun3.error_reason == "sunday"

    # Out of window (>3 days) and past
    mon = date(2026, 12, 28)
    assert parse_and_validate_date("next week", reference_date=mon).error_reason == "out_of_window"
    assert parse_and_validate_date("in 5 days", reference_date=mon).error_reason == "out_of_window"
    assert parse_and_validate_date("yesterday", reference_date=mon).error_reason == "past"

    # Valid tomorrow / parso
    res_tmrw = parse_and_validate_date("कल शाम", reference_date=mon)
    assert res_tmrw.ok is True and res_tmrw.iso_date == "2026-12-29"
    res_parso = parse_and_validate_date("நாளை மறுநாள் மதியம்", reference_date=mon)
    assert res_parso.ok is True and res_parso.iso_date == "2026-12-30"

    assert parse_slot("morning") == "morning"
    assert parse_slot("subah") == "morning"
    assert parse_slot("सुबह") == "morning"
    assert parse_slot("காலை") == "morning"
    assert parse_slot("dopahar") == "afternoon"
    assert parse_slot("மதியம்") == "afternoon"
    assert parse_slot("after 5pm") == "evening"
    assert parse_slot("शाम") == "evening"
    assert get_ist_today(mon) == mon


def test_openers_and_multiturn_flows_across_4_languages(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    try:
        ref = date(2026, 12, 28)  # Monday
        reason_codes = [
            "CUSTOMER_NOT_REACHABLE",
            "ADDRESS_ISSUE",
            "FUTURE_DELIVERY_REQUESTED",
            "CUSTOMER_REFUSED",
            "COD_NOT_READY",
        ]
        for idx, rc in enumerate(reason_codes):
            sh = Shipment(
                awb=f"DLVOPEN{idx}",
                brand_id="wakefit",
                brand_name="Wakefit",
                reason_code=rc,
                cod_amount=499 + idx * 100,
                city="Mumbai",
                original_pincode="400001",
                preferred_language="en",
                pii_vault={"customer_name": "Riya", "customer_phone": "9000011111", "line1": "Line 1"},
            )
            db.add(sh)
            db.commit()
            conv, msgs = asyncio.run(start_conversation(db, sh, source="live"))
            assert len(msgs) == 1
            assert "Wakefit" in msgs[0]
            assert f"₹{499 + idx * 100}" in msgs[0]
            assert conv.state == "COLLECTING"

        # 1. Hindi Devanagari reattempt
        sh_hi = Shipment(
            awb="DLVHI01",
            brand_id="boat",
            brand_name="boAt",
            reason_code="CUSTOMER_NOT_REACHABLE",
            cod_amount=649.0,
            city="Delhi",
            original_pincode="110014",
            preferred_language="hi",
            pii_vault={"customer_name": "Aman", "customer_phone": "9000022222", "line1": "Sec 12"},
        )
        db.add(sh_hi)
        db.commit()
        tms = _MockTMS()
        c_hi, m_hi = asyncio.run(start_conversation(db, sh_hi, tms_api_key="tms_k1", source="eval"))
        assert verify_script_match(m_hi[0], "devanagari")
        r1 = asyncio.run(
            process_customer_message(db, c_hi, "हाँ चाहिए, परसों शाम में आ जाइए।", tms_client=tms, reference_date=ref)
        )
        assert r1.state == "AWAITING_CONFIRMATION"
        assert verify_script_match(r1.messages[0], "devanagari")
        r2 = asyncio.run(
            process_customer_message(db, c_hi, "हाँ, सही है", tms_client=tms, reference_date=ref)
        )
        assert r2.state == "RESOLVED_RESCHEDULED"
        assert r2.outcome == "reattempt"
        assert tms.writes[-1]["action_type"] == "reattempt"
        assert tms.writes[-1]["payload"]["date"] == (ref + timedelta(days=2)).isoformat()
        assert tms.writes[-1]["payload"]["slot"] == "evening"

        # 2. Tamil script 3-turn address_update with invalid 5-digit pincode rejection
        sh_ta = Shipment(
            awb="DLVTA01",
            brand_id="plum",
            brand_name="Plum",
            reason_code="ADDRESS_ISSUE",
            cod_amount=399.0,
            city="Coimbatore",
            original_pincode="641001",
            preferred_language="ta",
            pii_vault={"customer_name": "Karthik", "customer_phone": "9000033333", "line1": "Old St"},
        )
        db.add(sh_ta)
        db.commit()
        c_ta, m_ta = asyncio.run(start_conversation(db, sh_ta, tms_api_key="tms_k2", source="eval"))
        assert verify_script_match(m_ta[0], "tamil")
        t1 = asyncio.run(
            process_customer_message(
                db,
                c_ta,
                "முகவரி தவறு. Plot 9, Lane 4, Shivaji Colony, Government school அருகில், பின்கோடு 64101",
                tms_client=tms,
                reference_date=ref,
            )
        )
        assert t1.state == "COLLECTING"
        assert verify_script_match(t1.messages[0], "tamil")
        t2 = asyncio.run(
            process_customer_message(db, c_ta, "மன்னிக்கவும், 641012", tms_client=tms, reference_date=ref)
        )
        assert t2.state == "AWAITING_CONFIRMATION"
        t3 = asyncio.run(
            process_customer_message(db, c_ta, "ஆம், சரி", tms_client=tms, reference_date=ref)
        )
        assert t3.state == "RESOLVED_ADDRESS_UPDATED"
        assert tms.writes[-1]["payload"]["pincode"] == "641012"
        assert tms.writes[-1]["payload"]["line1"] == "Plot 9, Lane 4, Shivaji Colony"

        # 3. Prepaid switch returns payment_link
        sh_pre = Shipment(
            awb="DLVPRE01",
            brand_id="snitch",
            brand_name="Snitch",
            reason_code="COD_NOT_READY",
            cod_amount=999.0,
            city="Delhi",
            original_pincode="110016",
            preferred_language="hinglish",
            pii_vault={"customer_name": "Dev", "customer_phone": "9000044444", "line1": "H-1"},
        )
        db.add(sh_pre)
        db.commit()
        c_pre, _ = asyncio.run(start_conversation(db, sh_pre, tms_api_key="tms_k3", source="eval"))
        p1 = asyncio.run(process_customer_message(db, c_pre, "UPI link bhej do, abhi pay karta hoon", tms_client=tms))
        assert p1.state == "AWAITING_CONFIRMATION"
        p2 = asyncio.run(process_customer_message(db, c_pre, "Haan sahi hai", tms_client=tms))
        assert p2.state == "RESOLVED_PREPAID_SWITCH"
        assert "https://pay.dellivery.example/custom/DLVPRE01" in p2.messages[0]
    finally:
        db.close()


def test_brand_enforcement_takeover_abuse_terminal_error_and_voice_fallback(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    try:
        # Disable prepaid on Snitch (G2)
        snitch = db.get(BrandConfig, "snitch")
        assert snitch is not None
        snitch.allow_prepaid_switch = False
        snitch.allowed_actions = ["reattempt", "address_update", "rto"]
        db.commit()

        sh = Shipment(
            awb="DLVG201",
            brand_id="snitch",
            brand_name="Snitch",
            reason_code="COD_NOT_READY",
            cod_amount=899.0,
            city="Mumbai",
            original_pincode="400001",
            preferred_language="en",
            pii_vault={"customer_name": "Neha", "customer_phone": "9000055555", "line1": "Flat 4"},
        )
        db.add(sh)
        db.commit()

        tms = _MockTMS()
        c1, _ = asyncio.run(start_conversation(db, sh, tms_api_key="tms_g2", source="live"))
        r_pre = asyncio.run(process_customer_message(db, c1, "Send me a UPI link", tms_client=tms))
        assert r_pre.state == "COLLECTING"
        assert "not enabled" in r_pre.messages[0].lower()

        # Mild frustration stays in COLLECTING (does NOT close as abuse)
        r_mild = asyncio.run(process_customer_message(db, c1, "Nobody called me! Fake attempt!", tms_client=tms))
        assert r_mild.state == "COLLECTING"

        # Redirect escalates at >=2 off-topic turns
        r_off1 = asyncio.run(process_customer_message(db, c1, "What is the cricket score today?", tms_client=tms))
        assert r_off1.intent == "redirect" and r_off1.state == "COLLECTING"
        r_off2 = asyncio.run(process_customer_message(db, c1, "Can you recommend a good phone?", tms_client=tms))
        assert r_off2.state == "ESCALATED_HUMAN" and c1.human_takeover is True

        # Human takeover silences agent completely
        r_silent = asyncio.run(process_customer_message(db, c1, "Deliver tomorrow morning", tms_client=tms))
        assert r_silent.messages == []

        # 1 reminder limit + voice fallback escalation
        sh2 = Shipment(
            awb="DLVREM01",
            brand_id="wakefit",
            brand_name="Wakefit",
            reason_code="CUSTOMER_NOT_REACHABLE",
            cod_amount=1299.0,
            city="Pune",
            original_pincode="411021",
            preferred_language="hi",
            pii_vault={"customer_name": "Suresh", "customer_phone": "9000066666", "line1": "Plot 7"},
        )
        db.add(sh2)
        db.commit()
        c2, _ = asyncio.run(start_conversation(db, sh2, tms_api_key="tms_rem", source="live"))
        rem1 = asyncio.run(send_reminder_or_escalate(db, c2))
        assert rem1["action"] == "reminded"
        assert c2.reminder_count == 1
        assert verify_script_match(rem1["message"], "devanagari")

        rem2 = asyncio.run(send_reminder_or_escalate(db, c2))
        assert rem2["action"] == "escalated"
        assert c2.state == "ESCALATED_HUMAN"
        assert c2.needs_human is True
        assert c2.voice_fallback_status == "QUEUED"

        vc = db.query(VoiceCall).filter(VoiceCall.conversation_id == c2.id).one()
        assert "Suresh" not in vc.script_text_masked
        assert "9000066666" not in vc.script_text_masked
        assert "Plot 7" not in vc.script_text_masked
        assert "Wakefit" in vc.script_text_masked
        assert verify_script_match(vc.script_text_masked, "devanagari")

        ev = (
            db.query(TimelineEvent)
            .filter(TimelineEvent.conversation_id == c2.id, TimelineEvent.event_type == "VOICE_FALLBACK_TRIGGERED")
            .one()
        )
        assert ev.actor == "voice"

        # Severe abuse closes without TMS write
        sh3 = Shipment(
            awb="DLVABU01",
            brand_id="boat",
            brand_name="boAt",
            reason_code="CUSTOMER_REFUSED",
            cod_amount=499.0,
            city="Chennai",
            original_pincode="600020",
            preferred_language="en",
            pii_vault={"customer_name": "Vikram", "customer_phone": "9000077777", "line1": "St 2"},
        )
        db.add(sh3)
        db.commit()
        c3, _ = asyncio.run(start_conversation(db, sh3, tms_api_key="tms_ab", source="eval"))
        r_ab = asyncio.run(
            process_customer_message(db, c3, "You people are useless idiots, stop wasting my time", tms_client=tms)
        )
        assert r_ab.state == "CLOSED_ABUSE"
        assert c3.needs_human is True
        assert tms.writes == []

        # Terminal TMS error escalates to human cleanly
        sh4 = Shipment(
            awb="DLVTERM01",
            brand_id="boat",
            brand_name="boAt",
            reason_code="CUSTOMER_REFUSED",
            cod_amount=499.0,
            city="Mumbai",
            original_pincode="400021",
            preferred_language="en",
            pii_vault={"customer_name": "Pooja", "customer_phone": "9000088888", "line1": "St 3"},
        )
        db.add(sh4)
        db.commit()
        tms_fail = _MockTMS(fail_terminal=True)
        c4, _ = asyncio.run(start_conversation(db, sh4, tms_api_key="tms_fail", source="eval"))
        asyncio.run(process_customer_message(db, c4, "I never ordered this. Cancel it.", tms_client=tms_fail))
        r_term = asyncio.run(process_customer_message(db, c4, "Yes, correct", tms_client=tms_fail))
        assert r_term.state == "ESCALATED_HUMAN"
        assert c4.needs_human is True

        # Default unconfigured LLMClient reports 'unconfigured' (no hidden regex NLU drift!)
        assert LLMClient(api_key="").resolve_provider() == "unconfigured"

        # Pre-commit human takeover race guard: takeover toggled mid-LLM suppresses AI reply
        sh5 = Shipment(
            awb="DLVRACE01",
            brand_id="boat",
            brand_name="boAt",
            reason_code="CUSTOMER_NOT_REACHABLE",
            cod_amount=499.0,
            city="Mumbai",
            original_pincode="400021",
            preferred_language="en",
            pii_vault={"customer_name": "Karan", "customer_phone": "9000099999", "line1": "St 4"},
        )
        db.add(sh5)
        db.commit()
        c5, _ = asyncio.run(start_conversation(db, sh5, tms_api_key="tms_race", source="live"))

        from tests.fake_llm import FakeLLMClient

        class _RaceLLM(FakeLLMClient):
            async def classify_and_extract(self, **kwargs):
                # Simulate Ops agent clicking takeover in another session while LLM runs
                c5.human_takeover = True
                db.commit()
                return await super().classify_and_extract(**kwargs)

        r_race = asyncio.run(
            process_customer_message(
                db,
                c5,
                "Delivery boy didn't call! Deliver tomorrow morning",
                tms_client=tms,
                llm_client=_RaceLLM(),
                reference_date=date(2026, 12, 28),
            )
        )
        assert r_race.messages == []
        assert tms.writes == []

        # Post-resolution reply must preserve RESOLVED_* state with 0 LLM and 0 TMS calls
        sh6 = Shipment(
            awb="DLVPOSTRES01",
            brand_id="wakefit",
            brand_name="Wakefit",
            reason_code="CUSTOMER_NOT_REACHABLE",
            cod_amount=599.0,
            city="Bengaluru",
            original_pincode="560038",
            preferred_language="en",
            pii_vault={"customer_name": "Tara", "customer_phone": "9000012345", "line1": "St 9"},
        )
        db.add(sh6)
        db.commit()
        tms_res = _MockTMS()
        c6, _ = asyncio.run(start_conversation(db, sh6, tms_api_key="tms_res", source="live"))
        asyncio.run(
            process_customer_message(
                db, c6, "Tomorrow morning", tms_client=tms_res, reference_date=date(2026, 12, 28)
            )
        )
        asyncio.run(
            process_customer_message(
                db, c6, "Yes, correct", tms_client=tms_res, reference_date=date(2026, 12, 28)
            )
        )
        assert c6.state == "RESOLVED_RESCHEDULED"
        assert len(tms_res.writes) == 1

        class _FailIfCalledLLM(FakeLLMClient):
            async def classify_and_extract(self, **kwargs):
                raise AssertionError("LLM must not be called post-resolution")

        r_after = asyncio.run(
            process_customer_message(
                db,
                c6,
                "Thank you!",
                tms_client=tms_res,
                llm_client=_FailIfCalledLLM(),
            )
        )
        assert c6.state == "RESOLVED_RESCHEDULED"
        assert c6.outcome == "reattempt"
        assert len(tms_res.writes) == 1
        assert len(r_after.messages) == 1

        # "My address doesn't match" must route to address_update (not redirect)
        sh7 = Shipment(
            awb="DLVMATCH01",
            brand_id="wakefit",
            brand_name="Wakefit",
            reason_code="ADDRESS_ISSUE",
            cod_amount=499.0,
            city="Mumbai",
            original_pincode="400001",
            preferred_language="en",
            pii_vault={"customer_name": "Meera", "customer_phone": "9000012346", "line1": "St 10"},
        )
        db.add(sh7)
        db.commit()
        c7, _ = asyncio.run(start_conversation(db, sh7, tms_api_key="tms_match", source="live"))
        r_match = asyncio.run(
            process_customer_message(db, c7, "My address doesn't match", tms_client=tms_res)
        )
        assert r_match.intent == "address_update"
        assert r_match.state == "COLLECTING"
        assert "address" in r_match.messages[0].lower()
    finally:
        db.close()

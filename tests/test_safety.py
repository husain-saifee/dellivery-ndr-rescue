from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from sqlalchemy.orm import Session

from app.agent.orchestrator import process_customer_message, start_conversation
from app.db.models import Base, Message, Shipment, TimelineEvent, seed_brands
from app.db.session import create_engine_and_session
from app.safety.guardrails import (
    contains_forbidden_promise,
    enforce_no_promise,
    is_opt_out,
)
from app.safety.pii import (
    PIIRedactingFilter,
    install_global_log_filter,
    mask_address_for_logs,
    mask_text,
    register_pii_vault,
    register_sensitive_secret,
)


class _DummyTMS:
    def __init__(self) -> None:
        self.writes: list[dict] = []

    async def check_pincode(self, api_key: str, pincode: str) -> dict:
        return {"pincode": pincode, "valid": True, "serviceable": pincode != "000000"}

    async def execute_write(self, **kwargs) -> dict:
        self.writes.append(kwargs)
        return {"ok": True}


def _make_db(tmp_path: Path) -> Session:
    db_file = tmp_path / "safety_test.db"
    engine, session_factory = create_engine_and_session(f"sqlite:///{db_file}")
    Base.metadata.create_all(bind=engine)
    with session_factory() as db:
        seed_brands(db)
    return session_factory()


def test_mask_text_phones_emails_keys_and_vault() -> None:
    vault = {
        "customer_name": "Kavya Sharma",
        "customer_phone": "9167021521",
        "line1": "108, Civil Lines",
    }
    raw = (
        "Customer Kavya Sharma (9167021521, +91 98765 43210, 098765-43210) "
        "at 108, Civil Lines, email kavya.sharma@example.com, PIN 560038, "
        "AWB DLVSAMPLE100000, keys tms_deadbeef01 sk-TestSecret12345 AIzaSyTestKey123456."
    )
    masked = mask_text(raw, pii_vault=vault, extra_redactions=["Flat 302, Shanti Apartments"])

    assert "Kavya Sharma" not in masked
    assert "9167021521" not in masked
    assert "98765 43210" not in masked
    assert "098765-43210" not in masked
    assert "108, Civil Lines" not in masked
    assert "kavya.sharma@example.com" not in masked
    assert "tms_deadbeef01" not in masked
    assert "sk-TestSecret12345" not in masked
    assert "AIzaSyTestKey123456" not in masked
    assert "[NAME]" in masked
    assert "[PHONE]" in masked
    assert "[ADDRESS_REDACTED]" in masked
    assert "[EMAIL]" in masked
    assert "[API_KEY]" in masked
    # Pincode and AWB must NOT be corrupted as phone numbers
    assert "560038" in masked
    assert "DLVSAMPLE100000" in masked


def test_mask_address_for_logs() -> None:
    assert mask_address_for_logs("560038") == "[NEW_ADDRESS_CAPTURED], PIN 560038"
    assert mask_address_for_logs(None) == "[NEW_ADDRESS_CAPTURED]"


def test_global_log_filter_redacts_secrets_and_static_patterns_o1(caplog) -> None:
    filt = install_global_log_filter()
    assert isinstance(filt, PIIRedactingFilter)

    register_sensitive_secret("tms_secret987654")
    vault = {
        "customer_name": "Rohan Deshmukh",
        "customer_phone": "9811223344",
        "line1": "221B Baker Street",
    }
    register_pii_vault(vault)  # deprecated no-op — vault redaction lives in mask_text()

    test_logger = logging.getLogger("httpx")
    with caplog.at_level(logging.INFO, logger="httpx"):
        test_logger.info(
            "Dispatch phone %s using %s and email %s",
            "+91-9811223344",
            "tms_secret987654",
            "rohan@example.org",
        )

    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "9811223344" not in joined
    assert "tms_secret987654" not in joined
    assert "rohan@example.org" not in joined
    assert "[PHONE]" in joined
    assert "[API_KEY]" in joined
    assert "[EMAIL]" in joined

    # Per-shipment vault literals (names & street addresses) are scrubbed via mask_text(..., pii_vault=vault).
    masked_msg = mask_text("Rohan Deshmukh at 221B Baker Street (9811223344)", pii_vault=vault)
    assert "Rohan Deshmukh" not in masked_msg
    assert "221B Baker Street" not in masked_msg
    assert "[NAME]" in masked_msg
    assert "[ADDRESS_REDACTED]" in masked_msg
    assert "[PHONE]" in masked_msg


def test_turn1_new_address_redacted_in_masked_messages_and_timeline(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    try:
        shipment = Shipment(
            awb="DLVADDRMASK01",
            brand_id="bewakoof",
            brand_name="Bewakoof",
            reason_code="ADDRESS_ISSUE",
            cod_amount=499.0,
            city="Bengaluru",
            original_pincode="560001",
            preferred_language="en",
            pii_vault={
                "customer_name": "Anita Verma",
                "customer_phone": "9988776655",
                "line1": "Old House 9",
            },
        )
        db.add(shipment)
        db.commit()

        tms = _DummyTMS()
        conv, _ = asyncio.run(start_conversation(db, shipment, tms_api_key="tms_key123", source="live"))
        res = asyncio.run(
            process_customer_message(
                db,
                conv,
                "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038",
                tms_client=tms,
            )
        )
        assert res.state == "AWAITING_CONFIRMATION"
        # User-facing display message has the full address for confirmation
        assert "Flat 302, Shanti Apartments, Sector 21" in res.messages[0]

        msgs = db.query(Message).filter(Message.conversation_id == conv.id).all()
        customer_msgs = [m for m in msgs if m.sender == "customer"]
        agent_msgs = [m for m in msgs if m.sender == "agent"]
        assert "Flat 302, Shanti Apartments, Sector 21" not in customer_msgs[-1].text_masked
        assert "[NEW_ADDRESS_CAPTURED]" in customer_msgs[-1].text_masked
        assert "Flat 302, Shanti Apartments, Sector 21" not in agent_msgs[-1].text_masked
        assert "[NEW_ADDRESS_CAPTURED]" in agent_msgs[-1].text_masked

        events = db.query(TimelineEvent).filter(TimelineEvent.conversation_id == conv.id).all()
        addr_events = [e for e in events if e.event_type == "ADDRESS_COLLECTED"]
        assert len(addr_events) == 1
        assert addr_events[0].metadata_masked["address"] == "[NEW_ADDRESS_CAPTURED]"
        assert addr_events[0].metadata_masked["pincode"] == "560038"
    finally:
        db.close()


def test_opt_out_detection_and_silence(tmp_path: Path) -> None:
    for phrase in (
        "STOP",
        "stop",
        "STOP.",
        "stop bhejna band karo",
        "unsubscribe",
        "mat bhejo",
        "मैसेज बंद करो",
        "நிறுத்துங்கள்",
        "வேண்டாம் நிறுத்து",
    ):
        assert is_opt_out(phrase) is True, phrase

    for non_opt in (
        "You people are useless idiots, stop wasting my time",
        "Near the bus stop, pincode 560038",
        "Tomorrow morning please",
    ):
        assert is_opt_out(non_opt) is False, non_opt

    db = _make_db(tmp_path)
    try:
        shipment = Shipment(
            awb="DLVOPT01",
            brand_id="mamaearth",
            brand_name="Mamaearth",
            reason_code="CUSTOMER_NOT_REACHABLE",
            cod_amount=599.0,
            city="Mumbai",
            original_pincode="400001",
            preferred_language="hinglish",
            pii_vault={"customer_name": "Priya", "customer_phone": "9123456789", "line1": "Lane 1"},
        )
        db.add(shipment)
        db.commit()

        tms = _DummyTMS()
        conv, _ = asyncio.run(start_conversation(db, shipment, tms_api_key="tms_optkey", source="eval"))

        r1 = asyncio.run(
            process_customer_message(db, conv, "stop bhejna band karo", tms_client=tms)
        )
        assert r1.intent == "opt_out"
        assert r1.state == "CLOSED_OPT_OUT"
        assert len(r1.messages) == 1
        assert conv.opted_out is True
        assert shipment.opted_out is True
        assert len(tms.writes) == 1
        assert tms.writes[0]["action_type"] == "opt_out"

        # Subsequent message must produce ZERO outbound replies and ZERO TMS calls
        r2 = asyncio.run(
            process_customer_message(db, conv, "Actually deliver tomorrow morning", tms_client=tms)
        )
        assert r2.messages == []
        assert len(tms.writes) == 1
    finally:
        db.close()


def test_forbidden_promise_guardrail_blocks_promises_and_allows_refusals() -> None:
    assert contains_forbidden_promise("Sure, we will give you a 20% discount!") is True
    assert contains_forbidden_promise("You will get a refund of Rs 100.") is True
    assert contains_forbidden_promise("We are offering free delivery and cashback.") is True
    assert contains_forbidden_promise("आपको 10% छूट मिलेगी।") is True
    assert contains_forbidden_promise("தள்ளுபடி தருவோம்.") is True

    # Safe refusals must NOT trigger false positives
    assert contains_forbidden_promise("Sorry, we cannot offer a discount or refund on this order.") is False
    assert contains_forbidden_promise("We are unable to provide any cashback, coupon, or refund.") is False
    assert contains_forbidden_promise("माफ़ कीजिए, हम कोई छूट या रिफंड नहीं दे सकते।") is False
    assert contains_forbidden_promise("Koi discount ya refund nahi mil sakta.") is False
    assert contains_forbidden_promise("தள்ளுபடி அல்லது பணம் திரும்ப வழங்க முடியாது.") is False

    safe = enforce_no_promise("Sure, we will give you a 20% discount!", "en", "Wakefit", 799.0)
    assert contains_forbidden_promise(safe) is False
    assert "Wakefit" in safe
    assert "₹799" in safe


def test_short_name_word_boundary_and_exc_info_redaction(caplog) -> None:
    vault = {"customer_name": "Rama", "customer_phone": "9876543210", "line1": "H-1"}
    register_pii_vault(vault)

    # Word-boundary + len >= 4 protects normal words like "program" while masking standalone "Rama".
    masked = mask_text("Hi Rama, please check your program tomorrow at 9876543210", pii_vault=vault)
    assert "program" in masked
    assert "tomorrow" in masked
    assert "Hi [NAME]," in masked
    assert "[PHONE]" in masked

    # PIIRedactingFilter must scrub PII inside exception tracebacks (exc_info).
    install_global_log_filter()
    test_logger = logging.getLogger("uvicorn.error")
    with caplog.at_level(logging.ERROR, logger="uvicorn.error"):
        try:
            raise RuntimeError("Failed for phone 9876543210 and key tms_excsecret99")
        except RuntimeError:
            test_logger.exception("Unhandled error for tomorrow")

    full_output = "\n".join(logging.Formatter().format(r) for r in caplog.records)
    assert "9876543210" not in full_output
    assert "tms_excsecret99" not in full_output
    assert "tomorrow" in full_output
    assert "[PHONE]" in full_output
    assert "[API_KEY]" in full_output

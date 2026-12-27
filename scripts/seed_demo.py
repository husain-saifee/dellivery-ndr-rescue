"""Idempotent demo seeder for live Jan 31 Ops Console showcase.

Runs only when conversations table has 0 rows (when SEED_DEMO_ON_EMPTY=true) or
when invoked explicitly via `python -m scripts.seed_demo`. Uses DEMO* AWBs and
a dedicated demo key hash so it never collides with automated grader tenants.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    Conversation,
    Message,
    Shipment,
    TMSAction,
    TimelineEvent,
    VoiceCall,
    hash_api_key,
    seed_brands,
    slugify_brand,
    utcnow,
)
from app.db.session import get_session_factory, init_db
from app.voice.fallback import build_ivr_script_masked

DEMO_KEY_HASH = hash_api_key("demo_showcase_tenant_key_only")


def seed_if_empty(db: Session) -> int:
    seed_brands(db)
    existing = int(db.scalar(select(func.count(Conversation.id))) or 0)
    if existing > 0:
        return 0
    return seed_demo_data(db)


def seed_demo_data(db: Session) -> int:
    now = utcnow()
    cases = [
        {
            "awb": "DEMO1001",
            "brand": "Wakefit",
            "reason": "CUSTOMER_NOT_REACHABLE",
            "attempt_no": 2,
            "cod": 1499.0,
            "city": "Delhi",
            "pin": "110016",
            "lang": "hinglish",
            "script": "latin",
            "state": "RESOLVED_RESCHEDULED",
            "outcome": "reattempt",
            "tms_status": "REATTEMPT_SCHEDULED",
            "reconciled": True,
            "next_attempt": {"date": "2026-12-28", "slot": "evening"},
            "msgs": [
                ("agent", "Namaste, aapke Wakefit order (COD ₹1499) ki delivery ke liye call connect nahi ho paaya. Auto-return (RTO) se pehle yeh final attempt hai.", None),
                ("customer", "Kal shaam 6 baje ghar pe rahunga", "reattempt"),
                ("agent", "Kripya confirm karein: kya hum aapki delivery 2026-12-28 ko shaam (5 PM - 9 PM) slot mein schedule kar dein?", "reattempt"),
                ("customer", "Haan sahi hai", "confirm_yes"),
                ("agent", "Dhanyawad! Aapki delivery 2026-12-28 (shaam (5 PM - 9 PM)) ke liye successfully schedule ho gayi hai.", "confirm_yes"),
            ],
            "minutes_ago": 35,
            "ttr_s": 142,
        },
        {
            "awb": "DEMO1002",
            "brand": "boAt",
            "reason": "ADDRESS_ISSUE",
            "attempt_no": 1,
            "cod": 999.0,
            "city": "Bengaluru",
            "pin": "560038",
            "lang": "en",
            "script": "latin",
            "state": "RESOLVED_ADDRESS_UPDATED",
            "outcome": "address_update",
            "tms_status": "NDR",
            "msgs": [
                ("agent", "Hello, your boAt order (COD ₹999) could not be delivered due to an address/pincode issue.", None),
                ("customer", "My address is [NEW_ADDRESS_CAPTURED], pincode 560038", "address_update"),
                ("agent", "Please confirm your updated address: [NEW_ADDRESS_CAPTURED], pincode 560038. Is this correct?", "address_update"),
                ("customer", "Yes, correct", "confirm_yes"),
                ("agent", "Thank you! Your delivery address (pincode 560038) has been updated.", "confirm_yes"),
            ],
            "minutes_ago": 48,
            "ttr_s": 195,
        },
        {
            "awb": "DEMO1003",
            "brand": "Mamaearth",
            "reason": "COD_NOT_READY",
            "attempt_no": 2,
            "cod": 649.0,
            "city": "Lucknow",
            "pin": "226010",
            "lang": "hi",
            "script": "devanagari",
            "state": "RESOLVED_PREPAID_SWITCH",
            "outcome": "prepaid",
            "tms_status": "NDR",
            "payment_mode": "PREPAID_PENDING",
            "payment_link": "https://pay.dellivery.example/DEMO1003",
            "msgs": [
                ("agent", "नमस्ते, नकद राशि तैयार न होने से आपका Mamaearth ऑर्डर (COD ₹649) डिलीवर नहीं हो सका।", None),
                ("customer", "नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?", "prepaid"),
                ("agent", "कृपया पुष्टि करें: क्या हम आपके ₹649 के COD ऑर्डर को ऑनलाइन/UPI प्रीपेड में बदलकर पेमेंट लिंक भेज दें?", "prepaid"),
                ("customer", "हाँ, सही है", "confirm_yes"),
                ("agent", "धन्यवाद! आपका ऑर्डर प्रीपेड में बदल दिया गया है। कृपया इस लिंक से भुगतान करें: https://pay.dellivery.example/DEMO1003", "confirm_yes"),
            ],
            "minutes_ago": 62,
            "ttr_s": 118,
        },
        {
            "awb": "DEMO1004",
            "brand": "Plum",
            "reason": "CUSTOMER_NOT_REACHABLE",
            "attempt_no": 2,
            "cod": 199.0,
            "city": "Chennai",
            "pin": "600020",
            "lang": "ta",
            "script": "tamil",
            "state": "ESCALATED_HUMAN",
            "outcome": None,
            "needs_human": True,
            "voice": True,
            "reminder_count": 1,
            "msgs": [
                ("agent", "வணக்கம், உங்கள் Plum ஆர்டர் (COD ₹199) டெலிவரிக்காக அழைத்தபோது தொடர்பு கொள்ள முடியவில்லை.", None),
                ("agent", "நினைவூட்டல்: உங்கள் Plum ஆர்டர் (COD ₹199) டெலிவரிக்குக் காத்திருக்கிறது.", "clarify"),
            ],
            "minutes_ago": 20,
        },
        {
            "awb": "DEMO1005",
            "brand": "Snitch",
            "reason": "CUSTOMER_REFUSED",
            "attempt_no": 2,
            "cod": 1299.0,
            "city": "Mumbai",
            "pin": "400021",
            "lang": "en",
            "script": "latin",
            "state": "RESOLVED_RTO_CONFIRMED",
            "outcome": "rto",
            "tms_status": "RTO_CONFIRMED",
            "msgs": [
                ("agent", "Your Snitch order (COD ₹1299) was marked as refused at delivery. Could a family member have placed this order?", None),
                ("customer", "Nobody ordered it, please cancel and return", "rto"),
                ("agent", "Please confirm: would you like us to cancel this order and return it to origin (RTO)?", "rto"),
                ("customer", "Yes, confirm", "confirm_yes"),
                ("agent", "Understood. Your order has been cancelled and marked for return to origin (RTO).", "confirm_yes"),
            ],
            "minutes_ago": 75,
            "ttr_s": 88,
        },
        {
            "awb": "DEMO1006",
            "brand": "Bewakoof",
            "reason": "CUSTOMER_NOT_REACHABLE",
            "attempt_no": 1,
            "cod": 499.0,
            "city": "Pune",
            "pin": "411021",
            "lang": "en",
            "script": "latin",
            "state": "CLOSED_OPT_OUT",
            "outcome": "opt_out",
            "opted_out": True,
            "msgs": [
                ("agent", "Hi! We tried delivering your Bewakoof order (COD ₹499), but could not reach you.", None),
                ("customer", "STOP", "opt_out"),
                ("agent", "You have been opted out. You will not receive any further automated messages from us.", "opt_out"),
            ],
            "minutes_ago": 90,
            "ttr_s": 12,
        },
        {
            "awb": "DEMO1007",
            "brand": "The Souled Store",
            "reason": "CUSTOMER_REFUSED",
            "attempt_no": 2,
            "cod": 899.0,
            "city": "Jaipur",
            "pin": "302001",
            "lang": "hinglish",
            "script": "latin",
            "state": "CLOSED_ABUSE",
            "outcome": "close_politely",
            "needs_human": True,
            "msgs": [
                ("agent", "Namaste, aapke The Souled Store order (COD ₹899) ki delivery refuse hui hai.", None),
                ("customer", "Tum log bekaar ho, dimaag mat khao", "close_politely"),
                ("agent", "Aapki asuvidha ke liye khed hai. Hum yeh chat yahin close kar rahe hain; aage ki madad ke liye hamari support team sampark karegi.", "close_politely"),
            ],
            "minutes_ago": 15,
        },
    ]

    created = 0
    for c in cases:
        created_at = now - timedelta(minutes=int(c["minutes_ago"]))
        resolved_at = (
            created_at + timedelta(seconds=int(c["ttr_s"]))
            if c.get("ttr_s")
            else None
        )
        ship = Shipment(
            tms_api_key_hash=DEMO_KEY_HASH,
            awb=c["awb"],
            ndr_id=f"NDR_{c['awb']}",
            brand_id=slugify_brand(c["brand"]),
            brand_name=c["brand"],
            reason_code=c["reason"],
            courier_remark="Demo showcase NDR",
            attempt_no=c["attempt_no"],
            cod_amount=c["cod"],
            payment_mode=c.get("payment_mode", "COD"),
            city=c["city"],
            original_pincode=c["pin"],
            preferred_language=c["lang"],
            pii_vault={"customer_name": "Demo Buyer", "customer_phone": "9000000000", "line1": "Demo Address Line"},
            tms_snapshot={
                "awb": c["awb"],
                "brand": c["brand"],
                "status": c.get("tms_status", "NDR"),
                "payment_mode": c.get("payment_mode", "COD"),
                "payment_link": c.get("payment_link"),
                "cod_amount": c["cod"],
                "next_attempt": c.get("next_attempt"),
                "opted_out": bool(c.get("opted_out", False)),
                "address": {"city": c["city"], "pincode": c["pin"]},
            },
            status=c.get("tms_status", "NDR"),
            opted_out=bool(c.get("opted_out", False)),
            created_at=created_at,
            updated_at=now,
        )
        db.add(ship)
        db.flush()

        conv = Conversation(
            tms_api_key_hash=DEMO_KEY_HASH,
            awb=c["awb"],
            tms_api_key=None,
            source="live",
            state=c["state"],
            language=c["lang"],
            script=c["script"],
            outcome=c["outcome"],
            needs_human=bool(c.get("needs_human", False)),
            opted_out=bool(c.get("opted_out", False)),
            reminder_count=int(c.get("reminder_count", 0)),
            voice_fallback_status="QUEUED" if c.get("voice") else "NONE",
            token_cost_inr=0.045,
            created_at=created_at,
            last_message_at=resolved_at or now,
            resolved_at=resolved_at,
        )
        db.add(conv)
        db.flush()

        for sender, text, intent in c["msgs"]:
            db.add(
                Message(
                    conversation_id=conv.id,
                    sender=sender,
                    text_masked=text,
                    text_display=text,
                    intent=intent,
                    language=c["lang"],
                    script=c["script"],
                    created_at=created_at,
                )
            )

        db.add(
            TimelineEvent(
                tms_api_key_hash=DEMO_KEY_HASH,
                awb=c["awb"],
                conversation_id=conv.id,
                event_type="OUTREACH_SENT",
                actor="agent",
                metadata_masked={"reason_code": c["reason"], "attempt_no": c["attempt_no"], "language": c["lang"]},
                created_at=created_at,
            )
        )

        if c.get("reconciled"):
            db.add(
                TMSAction(
                    conversation_id=conv.id,
                    tms_api_key_hash=DEMO_KEY_HASH,
                    awb=c["awb"],
                    action_type="reattempt",
                    idempotency_key=f"demo_idem_{c['awb']}",
                    payload={"date": "2026-12-28", "slot": "evening"},
                    status="RECONCILED",
                    attempts=1,
                    http_status=500,
                    latency_ms=842,
                    reconciled_from_get=True,
                )
            )
            db.add(
                TimelineEvent(
                    tms_api_key_hash=DEMO_KEY_HASH,
                    awb=c["awb"],
                    conversation_id=conv.id,
                    event_type="TMS_WRITE_AMBIGUOUS",
                    actor="tms",
                    metadata_masked={"reason": "SimulatedLostWriteResponse", "attempt": 1},
                    created_at=resolved_at or now,
                )
            )
            db.add(
                TimelineEvent(
                    tms_api_key_hash=DEMO_KEY_HASH,
                    awb=c["awb"],
                    conversation_id=conv.id,
                    event_type="TMS_WRITE_RECONCILED",
                    actor="tms",
                    metadata_masked={"date": "2026-12-28", "slot": "evening", "reconciled_from_get": True},
                    created_at=resolved_at or now,
                )
            )
        elif c["outcome"] in {"address_update", "prepaid", "rto", "opt_out"}:
            act_map = {"address_update": "address", "prepaid": "payment_mode", "rto": "rto", "opt_out": "opt_out"}
            db.add(
                TMSAction(
                    conversation_id=conv.id,
                    tms_api_key_hash=DEMO_KEY_HASH,
                    awb=c["awb"],
                    action_type=act_map[c["outcome"]],
                    idempotency_key=f"demo_idem_{c['awb']}",
                    payload={"pincode": c["pin"], "line1": "[NEW_ADDRESS_CAPTURED]"} if c["outcome"] == "address_update" else {},
                    status="CONFIRMED",
                    attempts=1,
                    http_status=200,
                    latency_ms=195,
                )
            )
            db.add(
                TimelineEvent(
                    tms_api_key_hash=DEMO_KEY_HASH,
                    awb=c["awb"],
                    conversation_id=conv.id,
                    event_type="TMS_WRITE_CONFIRMED",
                    actor="tms",
                    metadata_masked={"action_type": act_map[c["outcome"]], "http_status": 200},
                    created_at=resolved_at or now,
                )
            )

        if c.get("voice"):
            script = build_ivr_script_masked(
                language=c["lang"],
                brand_name=c["brand"],
                awb=c["awb"],
                cod_amount=c["cod"],
            )
            db.add(
                VoiceCall(
                    conversation_id=conv.id,
                    tms_api_key_hash=DEMO_KEY_HASH,
                    awb=c["awb"],
                    language=c["lang"],
                    script_text_masked=script,
                    status="QUEUED",
                    provider="simulator",
                )
            )
            db.add(
                TimelineEvent(
                    tms_api_key_hash=DEMO_KEY_HASH,
                    awb=c["awb"],
                    conversation_id=conv.id,
                    event_type="VOICE_FALLBACK_TRIGGERED",
                    actor="voice",
                    metadata_masked={"language": c["lang"], "status": "QUEUED"},
                    created_at=now,
                )
            )

        created += 1

    db.commit()
    return created


if __name__ == "__main__":
    init_db()
    with get_session_factory()() as session:
        n = seed_if_empty(session)
        print(f"Seeded {n} demo conversations.")

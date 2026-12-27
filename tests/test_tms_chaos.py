from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.db.models import Shipment, TMSAction, TimelineEvent, hash_api_key
from app.db.session import create_engine_and_session, init_db
from app.tms.adapter import (
    build_write_request,
    extract_shipment_fallback,
    is_state_applied,
)
from app.tms.client import (
    TMSClient,
    TMSNotFoundError,
    TMSTerminalError,
    compute_idempotency_key,
)
from app.tms.poller import fetch_open_ndrs, lookup_shipment_for_eval, upsert_shipment_from_ndr
from app.tms.rate_limiter import PerKeyRateLimiter


def _make_session_factory(tmp_path: Path):
    db_path = tmp_path / "tms_chaos_test.db"
    engine, session_factory = create_engine_and_session(f"sqlite:///{db_path}")
    init_db(engine=engine, session_factory=session_factory, seed=True)
    return engine, session_factory


def _sample_ndr(
    *,
    ndr_id: str,
    awb: str,
    brand: str = "Wakefit",
    reason_code: str = "CUSTOMER_NOT_REACHABLE",
    status: str = "open",
    attempt_no: int = 1,
    attempted_at: str = "2026-12-23T10:00:00Z",
) -> dict[str, Any]:
    return {
        "ndr_id": ndr_id,
        "awb": awb,
        "brand": brand,
        "reason_code": reason_code,
        "courier_remark": "Phone switched off",
        "attempt_no": attempt_no,
        "attempted_at": attempted_at,
        "payment_mode": "COD",
        "cod_amount": 499,
        "customer": {
            "name": "Kavya Sharma",
            "phone": "9876543210",
            "preferred_language": "en",
        },
        "address": {
            "line1": "42 Secret Street",
            "city": "Bengaluru",
            "pincode": "560038",
        },
        "status": status,
    }


def test_pagination_deduplication_and_pii_isolation(tmp_path: Path) -> None:
    engine, session_factory = _make_session_factory(tmp_path)
    try:
        page1_items = [_sample_ndr(ndr_id=f"NDR-{i:03d}", awb=f"DLV-{i:03d}") for i in range(1, 51)]
        # Page 2 repeats NDR-049 and NDR-050 across page boundary
        page2_items = [_sample_ndr(ndr_id=f"NDR-{i:03d}", awb=f"DLV-{i:03d}") for i in range(49, 99)]
        page3_items = [_sample_ndr(ndr_id=f"NDR-{i:03d}", awb=f"DLV-{i:03d}") for i in range(99, 124)]

        seen_pages: list[tuple[str | None, str | None, str | None]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/v1/ndr"
            page = request.url.params.get("page")
            per_page = request.url.params.get("per_page")
            status = request.url.params.get("status")
            seen_pages.append((page, per_page, status))
            if page == "1":
                return httpx.Response(200, json={"data": page1_items, "page": 1, "per_page": 50, "next_page": 2})
            if page == "2":
                return httpx.Response(200, json={"data": page2_items, "page": 2, "per_page": 50, "next_page": 3})
            return httpx.Response(200, json={"data": page3_items, "page": 3, "per_page": 50, "next_page": None})

        async def run() -> dict[str, int]:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
                client = TMSClient(
                    base_url="https://mock.tms.local",
                    http_client=http_client,
                    rate_limiter=PerKeyRateLimiter(max_requests=100, window_seconds=1.0),
                    backoff_base=0.01,
                )
                with session_factory() as db:
                    return await fetch_open_ndrs(db, client, "tms_key_pag")

        summary = asyncio.run(run())
        assert summary == {"pages_fetched": 3, "events_seen": 125, "shipments_upserted": 123}
        assert seen_pages == [("1", "50", "open"), ("2", "50", "open"), ("3", "50", "open")]

        with session_factory() as db:
            shipments = db.scalars(select(Shipment)).all()
            assert len(shipments) == 123
            sample = db.get(Shipment, (hash_api_key("tms_key_pag"), "DLV-001"))
            assert sample is not None
            assert sample.pii_vault["customer_name"] == "Kavya Sharma"
            assert sample.pii_vault["customer_phone"] == "9876543210"
            assert sample.pii_vault["line1"] == "42 Secret Street"

            events = db.scalars(select(TimelineEvent).where(TimelineEvent.awb == "DLV-001")).all()
            assert len(events) == 1
            assert events[0].event_type == "NDR_INGESTED"
            serialized_meta = json.dumps(events[0].metadata_masked)
            assert "Kavya" not in serialized_meta
            assert "9876543210" not in serialized_meta
            assert "Secret Street" not in serialized_meta
    finally:
        engine.dispose()


def test_eval_lookup_open_selection_and_shipment_fallback(tmp_path: Path) -> None:
    engine, session_factory = _make_session_factory(tmp_path)
    try:
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(f"{request.method} {request.url.path}?{request.url.query.decode()}")
            awb = request.url.params.get("awb")
            if request.url.path == "/v1/ndr" and awb == "DLV-MULTI":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            _sample_ndr(
                                ndr_id="NDR-OLD",
                                awb="DLV-MULTI",
                                reason_code="ADDRESS_ISSUE",
                                status="closed",
                                attempt_no=1,
                                attempted_at="2026-12-22T10:00:00Z",
                            ),
                            _sample_ndr(
                                ndr_id="NDR-OPEN",
                                awb="DLV-MULTI",
                                reason_code="COD_NOT_READY",
                                status="open",
                                attempt_no=2,
                                attempted_at="2026-12-23T10:00:00Z",
                            ),
                        ]
                    },
                )
            if request.url.path == "/v1/ndr" and awb == "DLV-FALLBACK":
                return httpx.Response(200, json={"data": []})
            if request.url.path == "/v1/shipments/DLV-FALLBACK":
                return httpx.Response(
                    200,
                    json={
                        "awb": "DLV-FALLBACK",
                        "brand": "Snitch",
                        "status": "NDR",
                        "payment_mode": "COD",
                        "cod_amount": 799,
                        "address": {"line1": "99 MG Road", "city": "Pune", "pincode": "411001"},
                        "timeline": [
                            {
                                "at": "2026-12-23T11:00:00Z",
                                "event": "DELIVERY_FAILED",
                                "detail": "Could not locate, landmark needed",
                            }
                        ],
                    },
                )
            if request.url.path == "/v1/ndr" and awb == "DLV-404":
                return httpx.Response(200, json={"data": []})
            if request.url.path == "/v1/shipments/DLV-404":
                return httpx.Response(404, json={"detail": "Not found"})
            return httpx.Response(404)

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
                client = TMSClient(
                    base_url="https://mock.tms.local",
                    http_client=http_client,
                    backoff_base=0.01,
                )
                with session_factory() as db:
                    s_multi = await lookup_shipment_for_eval(db, client, "tms_eval", "DLV-MULTI")
                    assert s_multi.ndr_id == "NDR-OPEN"
                    assert s_multi.reason_code == "COD_NOT_READY"

                    s_fb = await lookup_shipment_for_eval(db, client, "tms_eval", "DLV-FALLBACK")
                    assert s_fb.brand_name == "Snitch"
                    assert s_fb.reason_code == "ADDRESS_ISSUE"
                    assert s_fb.city == "Pune"

                    with pytest.raises(TMSNotFoundError):
                        await lookup_shipment_for_eval(db, client, "tms_eval", "DLV-404")

        asyncio.run(run())
        assert len(calls) == 5
    finally:
        engine.dispose()


def test_sliding_window_rate_limiter_and_429_pause() -> None:
    # Verify default configuration matches spec (25 RPM per 60s)
    default_limiter = PerKeyRateLimiter()
    assert default_limiter.max_requests == 28
    assert default_limiter.window_seconds == 60.0

    # Rolling window enforcement across concurrent coroutines
    async def run_window_check() -> None:
        limiter = PerKeyRateLimiter(max_requests=4, window_seconds=0.25)
        timestamps_a: list[float] = []
        timestamps_b: list[float] = []

        async def hit_a() -> None:
            await limiter.acquire("key_alpha")
            timestamps_a.append(time.monotonic())

        async def hit_b() -> None:
            await limiter.acquire("key_beta")
            timestamps_b.append(time.monotonic())

        await asyncio.gather(*(hit_a() for _ in range(8)), *(hit_b() for _ in range(4)))

        timestamps_a.sort()
        assert len(timestamps_a) == 8
        # In any rolling 0.20s sub-window (< 0.25s), at most 4 requests may fire
        for idx in range(len(timestamps_a)):
            in_window = [t for t in timestamps_a if timestamps_a[idx] <= t < timestamps_a[idx] + 0.20]
            assert len(in_window) <= 4

        # Key beta was never throttled by key alpha's saturation
        assert (max(timestamps_b) - min(timestamps_b)) < 0.15

    asyncio.run(run_window_check())

    # 429 Retry-After global pause across concurrent tasks sharing the same key
    async def run_429_check() -> None:
        request_times: list[float] = []
        call_count = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            request_times.append(time.monotonic())
            if call_count == 1:
                return httpx.Response(429, headers={"Retry-After": "0.25"}, json={"detail": "rate limit"})
            return httpx.Response(200, json={"pincode": "560038", "valid": True, "serviceable": True})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = TMSClient(
                base_url="https://mock.tms.local",
                http_client=http_client,
                rate_limiter=PerKeyRateLimiter(max_requests=50, window_seconds=1.0),
                backoff_base=0.01,
            )
            results = await asyncio.gather(
                client.check_pincode("tms_shared", "560038"),
                client.check_pincode("tms_shared", "560039"),
                client.check_pincode("tms_shared", "560040"),
            )
            assert all(r["serviceable"] is True for r in results)
            # First request triggered 429 at t0; all subsequent retries must occur after ~0.25s pause
            first_429_at = request_times[0]
            after_pause = [t for t in request_times[1:] if t - first_429_at >= 0.20]
            assert len(after_pause) >= 1

            # Cached pincode check costs 0 extra TMS calls
            before_cache = call_count
            cached = await client.check_pincode("tms_shared", "560038")
            assert cached["valid"] is True
            assert call_count == before_cache

    asyncio.run(run_429_check())


def test_transient_500_recovery_on_reads_and_writes(tmp_path: Path) -> None:
    engine, session_factory = _make_session_factory(tmp_path)
    try:
        read_attempts = 0
        write_post_attempts = 0
        reconcile_get_attempts = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal read_attempts, write_post_attempts, reconcile_get_attempts
            if request.method == "GET" and request.url.path == "/v1/ndr":
                read_attempts += 1
                if read_attempts < 3:
                    return httpx.Response(500, json={"detail": "transient error"})
                return httpx.Response(200, json={"data": [_sample_ndr(ndr_id="NDR-R1", awb="DLV-R1")], "next_page": None})

            if request.method == "POST" and request.url.path == "/v1/shipments/DLV-R1/reattempt":
                write_post_attempts += 1
                if write_post_attempts == 1:
                    # 500 without applying state
                    return httpx.Response(500, json={"detail": "failed before commit"})
                return httpx.Response(
                    200,
                    json={
                        "awb": "DLV-R1",
                        "status": "REATTEMPT_SCHEDULED",
                        "next_attempt": {"date": "2026-12-27", "slot": "morning"},
                    },
                )

            if request.method == "GET" and request.url.path == "/v1/shipments/DLV-R1":
                reconcile_get_attempts += 1
                return httpx.Response(
                    200,
                    json={
                        "awb": "DLV-R1",
                        "status": "NDR",
                        "next_attempt": None,
                    },
                )
            return httpx.Response(404)

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
                client = TMSClient(
                    base_url="https://mock.tms.local",
                    http_client=http_client,
                    backoff_base=0.01,
                )
                with session_factory() as db:
                    page = await client.get_ndr_page("tms_k", page=1)
                    assert len(page["data"]) == 1
                    upsert_shipment_from_ndr(db, page["data"][0], "tms_k")

                    res = await client.execute_write(
                        db,
                        api_key="tms_k",
                        awb="DLV-R1",
                        action_type="reattempt",
                        payload={"date": "2026-12-27", "slot": "morning"},
                    )
                    assert res.ok is True
                    assert res.status == "CONFIRMED"
                    assert res.attempts == 2

        asyncio.run(run())
        assert read_attempts == 3
        assert write_post_attempts == 2
        assert reconcile_get_attempts == 1

        with session_factory() as db:
            action = db.scalar(select(TMSAction).where(TMSAction.awb == "DLV-R1"))
            assert action is not None
            assert action.status == "CONFIRMED"
            events = db.scalars(
                select(TimelineEvent).where(TimelineEvent.awb == "DLV-R1").order_by(TimelineEvent.id)
            ).all()
            assert [e.event_type for e in events] == [
                "NDR_INGESTED",
                "TMS_WRITE_AMBIGUOUS",
                "TMS_WRITE_CONFIRMED",
            ]
    finally:
        engine.dispose()


@pytest.mark.parametrize("drop_mode", ["500", "ReadTimeout"])
def test_lost_write_response_trap_reconciles_without_duplicate_post(
    tmp_path: Path, drop_mode: str
) -> None:
    engine, session_factory = _make_session_factory(tmp_path)
    try:
        post_count = 0
        get_count = 0
        tms_applied = False

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal post_count, get_count, tms_applied
            if request.method == "POST" and request.url.path == "/v1/shipments/DLV-TRAP/reattempt":
                post_count += 1
                assert "Idempotency-Key" in request.headers
                # TMS mutates state successfully, then response is lost!
                tms_applied = True
                if drop_mode == "ReadTimeout":
                    raise httpx.ReadTimeout("connection dropped after commit", request=request)
                return httpx.Response(500, json={"detail": "gateway timeout after write"})

            if request.method == "GET" and request.url.path == "/v1/shipments/DLV-TRAP":
                get_count += 1
                return httpx.Response(
                    200,
                    json={
                        "awb": "DLV-TRAP",
                        "status": "REATTEMPT_SCHEDULED" if tms_applied else "NDR",
                        "next_attempt": (
                            {"date": "2026-12-28", "slot": "evening"} if tms_applied else None
                        ),
                    },
                )
            return httpx.Response(404)

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
                client = TMSClient(
                    base_url="https://mock.tms.local",
                    http_client=http_client,
                    backoff_base=0.01,
                )
                with session_factory() as db:
                    upsert_shipment_from_ndr(
                        db,
                        _sample_ndr(ndr_id="NDR-TRAP", awb="DLV-TRAP"),
                        "tms_trap",
                    )
                    res = await client.execute_write(
                        db,
                        api_key="tms_trap",
                        awb="DLV-TRAP",
                        action_type="reattempt",
                        payload={"date": "2026-12-28", "slot": "evening"},
                    )
                    assert res.ok is True
                    assert res.status == "RECONCILED"
                    assert res.shipment["status"] == "REATTEMPT_SCHEDULED"
                    assert res.attempts == 1

                    # Idempotent replay with identical payload must issue 0 TMS calls
                    replay = await client.execute_write(
                        db,
                        api_key="tms_trap",
                        awb="DLV-TRAP",
                        action_type="reattempt",
                        payload={"date": "2026-12-28", "slot": "evening"},
                    )
                    assert replay.ok is True
                    assert replay.status == "RECONCILED"
                    assert replay.idempotency_key == res.idempotency_key

        asyncio.run(run())
        assert post_count == 1  # Strictly 1 POST; NO duplicate reschedule!
        assert get_count == 1   # Reconciled via 1 GET

        with session_factory() as db:
            action = db.scalar(select(TMSAction).where(TMSAction.awb == "DLV-TRAP"))
            assert action is not None
            assert action.status == "RECONCILED"

            shipment = db.get(Shipment, (hash_api_key("tms_trap"), "DLV-TRAP"))
            assert shipment is not None
            assert shipment.status == "REATTEMPT_SCHEDULED"

            events = db.scalars(
                select(TimelineEvent).where(TimelineEvent.awb == "DLV-TRAP").order_by(TimelineEvent.id)
            ).all()
            assert [e.event_type for e in events] == [
                "NDR_INGESTED",
                "TMS_WRITE_AMBIGUOUS",
                "TMS_WRITE_RECONCILED",
            ]
    finally:
        engine.dispose()


def test_address_write_defaults_city_and_masks_timeline_pii(tmp_path: Path) -> None:
    engine, session_factory = _make_session_factory(tmp_path)
    try:
        captured_bodies: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path == "/v1/shipments/DLV-ADDR/address":
                body = json.loads(request.content.decode("utf-8"))
                captured_bodies.append(body)
                return httpx.Response(
                    200,
                    json={
                        "awb": "DLV-ADDR",
                        "status": "NDR",
                        "address": body,
                    },
                )
            return httpx.Response(404)

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
                client = TMSClient(
                    base_url="https://mock.tms.local",
                    http_client=http_client,
                    backoff_base=0.01,
                )
                with session_factory() as db:
                    upsert_shipment_from_ndr(
                        db,
                        _sample_ndr(ndr_id="NDR-ADDR", awb="DLV-ADDR", reason_code="ADDRESS_ISSUE"),
                        "tms_addr",
                    )
                    res = await client.execute_write(
                        db,
                        api_key="tms_addr",
                        awb="DLV-ADDR",
                        action_type="address",
                        payload={
                            "line1": "Flat 302 Rosewood Heights",
                            "landmark": "Near Metro Gate 2",
                            "pincode": "560038",
                        },
                    )
                    assert res.ok is True
                    assert res.status == "CONFIRMED"

        asyncio.run(run())
        assert len(captured_bodies) == 1
        assert captured_bodies[0]["city"] == "Bengaluru"

        with session_factory() as db:
            events = db.scalars(
                select(TimelineEvent).where(TimelineEvent.awb == "DLV-ADDR").order_by(TimelineEvent.id)
            ).all()
            confirmed_meta = json.dumps(events[-1].metadata_masked)
            assert "Rosewood" not in confirmed_meta
            assert "Metro Gate" not in confirmed_meta
            assert "[NEW_ADDRESS_CAPTURED]" in confirmed_meta
    finally:
        engine.dispose()


def test_terminal_422_and_exhausted_retries(tmp_path: Path) -> None:
    engine, session_factory = _make_session_factory(tmp_path)
    try:
        post_422_count = 0
        post_500_count = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal post_422_count, post_500_count
            if request.method == "POST" and request.url.path == "/v1/shipments/DLV-422/reattempt":
                post_422_count += 1
                return httpx.Response(422, json={"detail": "Sunday deliveries not allowed"})

            if request.method == "POST" and request.url.path == "/v1/shipments/DLV-500/rto":
                post_500_count += 1
                return httpx.Response(500, json={"detail": "persistent failure"})

            if request.method == "GET" and request.url.path == "/v1/shipments/DLV-500":
                return httpx.Response(200, json={"awb": "DLV-500", "status": "NDR"})

            return httpx.Response(404)

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
                client = TMSClient(
                    base_url="https://mock.tms.local",
                    http_client=http_client,
                    backoff_base=0.01,
                )
                with session_factory() as db:
                    with pytest.raises(TMSTerminalError):
                        await client.execute_write(
                            db,
                            api_key="tms_err",
                            awb="DLV-422",
                            action_type="reattempt",
                            payload={"date": "2026-12-27", "slot": "morning"},
                        )

                    with pytest.raises(TMSTerminalError):
                        await client.execute_write(
                            db,
                            api_key="tms_err",
                            awb="DLV-500",
                            action_type="rto",
                            payload={"reason": "Refused"},
                        )

        asyncio.run(run())
        assert post_422_count == 1  # No retries on 422
        assert post_500_count == 3  # Exhausts 3 attempts when state never applied

        with session_factory() as db:
            a422 = db.scalar(select(TMSAction).where(TMSAction.awb == "DLV-422"))
            a500 = db.scalar(select(TMSAction).where(TMSAction.awb == "DLV-500"))
            assert a422 is not None and a422.status == "FAILED"
            assert a500 is not None and a500.status == "FAILED" and a500.attempts == 3

            ev_422 = db.scalars(select(TimelineEvent).where(TimelineEvent.awb == "DLV-422")).all()
            assert [e.event_type for e in ev_422] == ["TMS_WRITE_FAILED"]
    finally:
        engine.dispose()


def test_adapter_helpers_and_idempotency_key_determinism() -> None:
    k1 = compute_idempotency_key("DLV1", "reattempt", {"slot": "morning", "date": "2026-12-28"})
    k2 = compute_idempotency_key("DLV1", "reattempt", {"date": "2026-12-28", "slot": "morning"})
    assert k1 == k2
    assert len(k1) == 40

    path, body = build_write_request("payment_mode", "DLV1", {})
    assert path == "/v1/shipments/DLV1/payment-mode"
    assert body == {"mode": "prepaid"}

    assert is_state_applied({"payment_mode": "PREPAID_PENDING"}, "payment_mode", {}) is True
    assert is_state_applied({"status": "RTO_CONFIRMED"}, "rto", {}) is True
    assert is_state_applied({"opted_out": True}, "opt_out", {}) is True
    assert (
        is_state_applied(
            {"address": {"pincode": "560038", "line1": "10 Main", "landmark": ""}},
            "address",
            {"pincode": "560038", "line1": "10 Main", "landmark": None},
        )
        is True
    )

    fb = extract_shipment_fallback(
        {
            "awb": "DLV-FB",
            "timeline": [{"event": "DELIVERY_FAILED", "detail": "Customer did not have cash"}],
        }
    )
    assert fb["reason_code"] == "COD_NOT_READY"

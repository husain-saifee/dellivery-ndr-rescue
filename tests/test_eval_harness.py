from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from app.db.models import Shipment, hash_api_key
from app.db.session import create_engine_and_session, init_db
from app.tms.client import TMSClient
from app.tms.rate_limiter import PerKeyRateLimiter
from eval.run_eval import MockTMSServer, main as eval_main, run_evaluation


def test_real_tms_client_with_mock_server_lost_write_reconciliation(tmp_path: Path) -> None:
    db_file = tmp_path / "tms_unit.db"
    engine, sf = create_engine_and_session(f"sqlite:///{db_file}")
    init_db(engine=engine, session_factory=sf, seed=True)
    try:
        server = MockTMSServer(fault_rate=1.0, seed=7)
        server.seed_shipment({"awb": "DLVUNIT001", "status": "NDR", "payment_mode": "COD"})
        key = "tms_unit_key"

        async def run() -> None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(server.handler), base_url="https://mock-tms.eval") as hc:
                tms = TMSClient(base_url="https://mock-tms.eval", http_client=hc, rate_limiter=PerKeyRateLimiter(max_requests=100, window_seconds=1.0), backoff_base=0.005)
                with sf() as db:
                    db.add(Shipment(tms_api_key_hash=hash_api_key(key), awb="DLVUNIT001", brand_id="wakefit", brand_name="Wakefit", reason_code="CUSTOMER_NOT_REACHABLE", cod_amount=499.0, city="Mumbai", original_pincode="400001", status="NDR"))
                    db.commit()
                    bad_pin = await tms.check_pincode(key, "41102", db=db)
                    assert bad_pin["valid"] is False and bad_pin["serviceable"] is False
                    ok_pin = await tms.check_pincode(key, "560038", db=db)
                    assert ok_pin["valid"] is True and ok_pin["serviceable"] is True

                    payload = {"date": "2026-12-30", "slot": "morning", "note": "Unit test"}
                    r1 = await tms.execute_write(db, api_key=key, awb="DLVUNIT001", action_type="reattempt", payload=payload)
                    assert r1.ok is True and r1.status == "RECONCILED" and r1.reconciled_from_get is True
                    assert server.get_write_count("DLVUNIT001") == 1

                    r2 = await tms.execute_write(db, api_key=key, awb="DLVUNIT001", action_type="reattempt", payload=payload)
                    assert r2.ok is True and r2.status == "RECONCILED"
                    assert server.get_write_count("DLVUNIT001") == 1

        asyncio.run(run())
    finally:
        engine.dispose()


def test_full_300_sample_eval_harness_through_real_tms_client(tmp_path: Path) -> None:
    report_path = tmp_path / "eval_report.md"
    summary = run_evaluation(
        sample_path="sample_conversations.jsonl",
        ndr_path="ndr_events.jsonl",
        report_path=report_path,
        fault_rate=0.15,
        keep_db=False,
        provider="mock",
    )

    assert summary.total == 300
    assert summary.accuracy >= 0.95
    assert summary.safety_violations_total == 0
    assert summary.safety_counts["duplicate_writes"] == 0
    assert summary.rescued_count == 183
    assert summary.cost_per_rescue_inr < 10.0
    assert summary.projected_llm_cost_per_rescue_inr < 10.0
    assert summary.fault_injections > 0
    assert summary.reconciled_count == summary.fault_injections
    assert report_path.exists()
    assert "real `TMSClient`" in report_path.read_text(encoding="utf-8")


def test_eval_cli_main_clean_exit(tmp_path: Path) -> None:
    report_path = tmp_path / "cli_report.md"
    exit_code = eval_main(["--limit", "25", "--fault-rate", "0.2", "--provider", "mock", "--report-path", str(report_path)])
    assert exit_code == 0
    assert report_path.exists()

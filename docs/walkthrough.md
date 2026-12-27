# Dellivery NDR Rescue — Walkthrough & Engineering Log

## 3-Line Submission Summary
1. Built **Dellivery NDR Rescue**, a Hybrid Neuro-Symbolic NDR recovery platform combining **Gemini 2.5 Flash (`thinking_budget=0`, strict Pydantic `response_schema`)** with deterministic safety/policy firewalls across English, Hinglish, Hindi Devanagari, and Tamil.
2. Hardened multi-tenant `(tms_api_key_hash, awb)` TMS integration with **28 RPM adaptive limiting**, permanent DB+memory pincode caching, **Zero-TX-across-I/O**, delta **Reconcile-Before-Retry**, and retryable reconcile `GET` (never blind-retries `POST`).
3. Shipped a live **Ops Console** (urgency/Attempt-2 triage, auto-takeover on human reply, G2 brand configs, interactive **TTS + DTMF voice bonus**) paired with a WhatsApp chat simulator and a real-`TMSClient` 300-sample eval harness.

---

## Real Bugs Found & Fixed (Live Walkthrough Reference)

1. **`RTO_CONFIRMED` silently overwritten by TMS (`smoke_live_tms.py`):**
   Live probing proved `POST /reattempt` after `POST /rto` returns `200` and flips the shipment back to `REATTEMPT_SCHEDULED`. *Fix:* App FSM enforces terminal locks inside `orchestrator.py` so resolved/RTO shipments never issue overwriting writes.
2. **DB Connection Pool Exhaustion Under 429s:**
   The initial `orchestrator.py` opened an implicit SQLAlchemy transaction (`conversation.shipment`) and held it across LLM calls, pincode checks, and 429 sleeps—starving Postgres `QueuePool(5+10)` at 15+ concurrent requests. *Fix:* Snapshot state into plain variables and `db.commit()` before every network `await` (Zero-TX-Across-I/O), re-checking `human_takeover` in a short `<5ms` transaction pre-commit.
3. **Blind Retry Risk When Reconcile `GET` Fails:**
   If a lost-response `POST` was followed by an unreachable reconcile `GET`, naive retry logic could double-book a courier run. *Fix:* Retry reconcile `GET` up to 4 times; if still unreachable, persist `AMBIGUOUS_UNRESOLVED` and escalate to Ops (`TMSAmbiguousError`) with **0 blind `POST` retries**.
4. **Multi-Tenant Same-AWB Collision:**
   Keying `shipments` on `awb` alone let sequential/concurrent eval tenants collide or skip writes. *Fix:* Composite PK `(tms_api_key_hash, awb)`, tenant hash inside every `Idempotency-Key` and per-AWB lock, plus delta-based `is_state_applied(..., baseline_snapshot=...)`.
5. **Subtle Turn N+1 PII Leaks (`91`-prefix phones, UPI IDs, raw new addresses):**
   `919876543210` and `arjun@okicici` bypassed the original phone/email regexes, and `SlotState` could re-expose a customer's new street address on Turn N+1. *Fix:* Scrubbed `91`-phones, UPI IDs, PAN, Aadhaar, cards, API keys; enforced word-boundary `\b` + `len>=4` on vault literals (`Dev`/`Ram`/`Sai` won't corrupt `device`/`program`); replaced newly captured addresses with `[NEW_ADDRESS_CAPTURED]` and passed only boolean presence flags to Gemini.
6. **Live TMS IST Validation & Dual-Write Requirement:**
   Live probing at `2026-12-26T21:53Z` (`2026-12-27T03:23 IST` Sunday) confirmed TMS validates dates strictly in **IST** (rejecting `2026-12-26` as `BAD_DATE` and `2026-12-27` as `SUNDAY`), returns `409 OPTED_OUT` after `/opt-out`, and does **not** auto-schedule a re-attempt after `/address`. *Fix:* Pre-computed IST calendar table injected per-request; sequential `/address` → `/reattempt` writes on one-shot requests; immediate `CLOSED_OPT_OUT` on `409 OPTED_OUT` and pre-existing `shipment.opted_out`.
7. **Eval Harness Was Bypassing Real `TMSClient`:**
   The initial `eval/run_eval.py` reimplemented a fake `InMemoryEvalTMS.execute_write` instead of calling production `TMSClient`. *Fix:* Wired `MockTMSServer` via `httpx.MockTransport` directly into the **real `TMSClient`** with real `ReadTimeout`/`500` lost-write injection.
8. **Ops Cost Formula & Auto-Takeover Mismatch:**
   Ops Console billed ₹0.15 per *agent message* (3–4× higher than Meta's 24h utility session window and `eval/report.md`), and replying as human ops didn't auto-pause AI. *Fix:* Aligned to `contacted × ₹0.15 + token_cost`, added `?source=` filter, and auto-enabled `human_takeover=True` on human reply.
9. **Hardcoded `Dockerfile` Port (`8000`):**
   Cloud hosts inject `$PORT`. *Fix:* Dynamic `${PORT:-8000}` in `CMD` and `HEALTHCHECK`.

---

## AI Judgment (Where AI Helped, Checked & Was Excluded)

- **Where AI helped:** Fast scaffolding, multilingual phrasing templates, and **System 2 NLU** (`gemini-2.5-flash` with `thinking_budget=0` + strict Pydantic `response_schema`) for messy unseen Hinglish/Tanglish/code-mixed inputs.
- **Where we checked & overruled AI:** Live TMS probing caught 3 wrong assumptions (`RTO` overwrite, `409 OPTED_OUT` body, `address` not auto-scheduling); dropped dual-NLU regex fallback drift; deleted `circuit_breaker.py` (fail-fast hurts chaos grading); eliminated fake `InMemoryEvalTMS` stub.
- **Where we refused to use AI (100% deterministic Python):** `STOP` opt-out, already-opted-out/takeover/terminal silence, PII/UPI/PAN/card scrubbing, Unicode script lock, emoji/1-word confirm fast-path, IST calendar & Sunday validation, pincode serviceability, no-promise firewall, brand policy enforcement, transactional copy, and TMS idempotency/reconciliation.

---

## Operational Walkthrough Answers

### A. Wrong Reschedule Role-Play (Explaining to Ritu, Ops Head)
1. **Diagnose with evidence:** Inspect AWB `timeline_events` + `tms_actions` (`idempotency_key`, `attempts`, `http_status`, `latency_ms`, `reconciled_from_get`, masked customer turn timestamps) to distinguish date misparse vs customer mind-change vs lost-response retry.
2. **Contain immediately:** Takeover in Ops Console (auto-pauses AI), message customer, update slot via idempotent write, and audit `tms_actions` over the past 24h for `AMBIGUOUS_UNRESOLVED` or multi-attempt rows.
3. **Prevent permanently:** Server-side IST/Sunday check + `AWAITING_CONFIRMATION` gate + delta Reconcile-Before-Retry + add anonymized case to regression tests.

### B. Week 1 Shadow → Canary Rollout Metrics
- **North Star:** Pilot RTO rate (`31% → <24%`), **actual re-attempt delivery success % (`>70%`)**, net RTO freight saved (`₹150–₹200/order` vs `₹0.25–₹0.28/rescue`).
- **Guardrails:** Duplicate write rate (`0%`), `AMBIGUOUS_UNRESOLVED` rate, safety violations (`0`), `STOP` opt-out rate, Attempt-2 rescue rate, quiet-hours deferral count, human escalation rate, P95 latency, median TTR (`<2h`).

---

## Deployment Checklist (When Ready for Cloud)
1. Set `DATABASE_URL` (Neon Postgres `postgresql+psycopg://...?sslmode=require`), `GEMINI_API_KEY`, `ENABLE_EVAL_HOOKS=true`, `ENABLE_BACKGROUND_WORKERS=true`, `RESPECT_QUIET_HOURS=true`, `SEED_DEMO_ON_EMPTY=true`.
2. Deploy single container with `--workers 1` on an always-on host (no sleep, dynamic `$PORT` already handled in `Dockerfile`).
3. Verify `GET /api/health` returns `llm_provider: "gemini-2.5-flash"`, run `python -m eval.run_eval --provider gemini`, and run live eval-hook roundtrip against the public URL.

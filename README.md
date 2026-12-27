# Dellivery NDR Rescue

A **Hybrid Neuro-Symbolic** COD Non-Delivery Report (NDR) rescue platform for Indian D2C brands. Combines **Gemini 2.5 Flash (`thinking_budget=0`, strict Pydantic `response_schema`, `gemini-2.5-flash-lite` fallback)** with deterministic safety, policy, and multi-tenant TMS engineering across **English, Hinglish, Hindi (Devanagari), and Tamil**.

---

## Architecture

- **System 1 — Deterministic Edge Gates (`<1ms`):** Pre-LLM `STOP`/indirect opt-out, already-opted-out/takeover/terminal locks, **UPI/`91`-phone/PAN/Aadhaar/card/API-key PII scrubbing** (`[NEW_ADDRESS_CAPTURED]` on Turn N+1), Unicode script lock, emoji/1-word confirmation fast-path (`👍`, `👌`, `✅`, `haan`, `ok`, `sari`, `ஆமாம்`, `हाँ`).
- **System 2 — Gemini 2.5 Flash NLU (`app/agent/llm.py`):** Single-call strict Pydantic `LLMAgentOutput` schema (`thinking_budget=0`), pre-computed IST calendar table, 2 fast transient retries → `gemini-2.5-flash-lite` → safe `ESCALATED_HUMAN` (zero dual-NLU regex drift). `draft_reply` is used **only** for open-ended empathy/clarify/redirect/probe turns; all transactional/legal copy uses verified localized templates.
- **System 3 — Multi-Tenant TMS Kernel (`app/tms/`):**
  - Composite **`(tms_api_key_hash, awb)`** isolation across `shipments`, `conversations`, `tms_actions`, `timeline_events`, and per-AWB locks.
  - **28 RPM adaptive sliding-window limiter** honoring `429 Retry-After` broadcasts.
  - **Zero-TX-Across-I/O:** DB transactions close before every LLM/pincode/TMS `await`, eliminating Postgres `QueuePool` starvation under concurrent evals.
  - **Delta-based `Reconcile-Before-Retry` + Retryable Reconcile `GET`:** verifies state against `baseline_snapshot`; if `GET` stays unreachable, escalates as `AMBIGUOUS_UNRESOLVED` (**never** blind-retries `POST`).
  - **Permanent Pincode Cache (`pincode_cache` table + memory LRU)** verified against live TMS (`41102` invalid, `000000`/`194101` unserviceable).
  - **Live-verified TMS behaviors** (`scripts/smoke_live_tms.py`): IST-only dates, `409 OPTED_OUT` handling, `RTO_CONFIRMED` terminal lock in app FSM (TMS does not guard it!), sequential `/address` → `/reattempt` writes on one-shot requests.
- **Ops Console (`/`) & WhatsApp Simulator (`/chat`):** Urgency-ranked triage queue (`Needs Human` → `Attempt #2` → `High COD` → `Low-Margin ₹199`), source-filtered KPIs with Meta 24h session cost parity (`contacted × ₹0.15 + LLM tokens`), auto-takeover on human reply, G2 brand config CRUD with live SSE (`brand_updated`), and **interactive TTS + DTMF `1/2/3` Voice fallback bonus** executing real idempotent TMS writes.

---

## Quickstart

```bash
pip install -r requirements.txt
cp .env.example .env
# Set GEMINI_API_KEY (for live NLU) and optionally DATABASE_URL (Neon Postgres)

npm --prefix frontend install && npm --prefix frontend run build
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

- **Ops Console:** `http://localhost:8000/`
- **WhatsApp Simulator:** `http://localhost:8000/chat`
- **Health:** `http://localhost:8000/api/health`
- **Optional Demo Seed:** `python -m scripts.seed_demo` (or set `SEED_DEMO_ON_EMPTY=true`)

> Always run `--workers 1` so in-process rate limiting, per-AWB/per-conversation locks, and SSE stay coherent.

---

## Verification & Eval

```bash
python scripts/smoke_live_tms.py            # Live hosted TMS sandbox probe (0 PII printed)
python -m pytest -q                         # Full unit/integration/invariant test suite
python -m eval.run_eval --provider gemini   # Real-TMSClient 300-sample eval (requires GEMINI_API_KEY)
python -m eval.run_eval --provider mock     # Offline pipeline verification (FakeLLMClient)
```

---

## Docs
- **Discovery Note (M1):** [`docs/discovery.md`](docs/discovery.md)
- **Engineering Log & Walkthrough:** [`docs/walkthrough.md`](docs/walkthrough.md)
- **G1 Evaluation Report:** [`eval/report.md`](eval/report.md)

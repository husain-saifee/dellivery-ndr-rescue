# Dellivery NDR Rescue — Discovery Note

## 1. Problem & Executive Context
Roughly **18% of COD shipments** fail first delivery (NDR). Dellivery's **40-person Gurugram desk** calls from spreadsheets and reaches **~35%**—often past cutoff—pushing pilot-brand RTO rates to **31%**. Each RTO costs **₹150–₹200** in two-way freight.

This pilot ships a **2-Tier Neuro-Symbolic NDR Rescue platform**: deterministic safety, policy, and TMS reliability wrapped around **Tier-1 `fast_nlu` (₹0, clean single-intent)** + **Tier-2 Gemini 3.5 Flash-Lite (`thinking_level="MINIMAL"` → `gemini-3.1-flash-lite` fallback)** across English, Hinglish, Hindi (Devanagari), and Tamil.

## 2. Users & Stakeholders
- **COD Shoppers:** Resolve NDRs in 1–2 turns via WhatsApp-style chat in their preferred language/script.
- **Gurugram NDR Desk (40 agents + Lead):** Triage urgent `Attempt #2` / high-COD orders, inspect masked timelines, and reply with auto-pause takeover.
- **Ops Head & 10 D2C Brands:** Track rescued %, COD at risk/rescued, duplicates prevented, TTR, and ₹/rescue; configure brand tone, allowed actions, languages, and voice fallback (`Bewakoof`, `Bombay Shaving Co`, `Lenskart Lite`, `Mamaearth`, `Plum`, `Snitch`, `Sugar Cosmetics`, `The Souled Store`, `Wakefit`, `boAt`).
- **TMS / Couriers:** Receive validated, idempotent writes within 28 RPM with zero double-bookings.

## 3. Baseline Process & Pilot Data Insights (`n=2,000` NDRs, `n=300` Chats)
Manual spreadsheet dialing delays contact past auto-RTO and causes occasional double-bookings on re-entry.
- **COD Exposure & Margin Cliff:** **₹18.52L GMV** at risk (`min ₹199`, `med ₹899`, `max ₹1,649`). **54 orders (2.7%) = ₹199** (RTO freight eats 75–100% of order value—negative margin!).
- **Attempt-2 Cliff:** `attempt_no=2` is **50.8% (1,015/2,000)**—one miss from auto-RTO. Ops Console defaults to urgency sort (`Needs human` → `Attempt #2` → highest `COD ₹`).
- **Failure & `courier_remark` Split:** `CUSTOMER_NOT_REACHABLE` 37.9%, `ADDRESS_ISSUE` 23.1% (**38% pincode mismatch**, **33% house no. missing**, **29% landmark needed**; 20% of fixes start with 5-digit pins), `FUTURE_DELIVERY_REQUESTED` 13.5%, `CUSTOMER_REFUSED` 13.3% (**49% reported not-ordered — often family member**), `COD_NOT_READY` 12.3%. Remark-aware openers target the exact sub-cause to cut turns.
- **Language Skew:** `preferred_language=null` on **30.7% (613/2,000)**. `infer_lang_from_city=false` by default (avoids forcing Devanagari on English metro speakers), switching and script-locking immediately on Turn 1.
- **Quiet Hours:** Synthetic flat 24h traffic (`Sun: 401`). Reminders/IVR honor **21:00–09:00 IST quiet hours**.
- **Live TMS Sandbox Quirks:** Validates dates strictly in **IST** (rejects Sunday & `+4d`); `/address` does **not** auto-schedule re-attempt (requires sequential `/address` → `/reattempt`); `opt-out` returns `409 OPTED_OUT`; `RTO_CONFIRMED` is **not** locked server-side (locked in app FSM); `Idempotency-Key` replays return `idempotent-replay: true`.

## 4. Architecture Rationale & Key Trade-offs
- **2-Tier Neuro-Symbolic vs Pure LLM:** Tier-1 handles clean single-intent turns (₹0, `<5ms`, immune to 429s); Tier-2 **Gemini 3.5 Flash-Lite** (`gemini-3.1-flash-lite` fallback — both `5/5` schema & accuracy with `0` errors in live bake-off) handles compound, frustrated, sarcastic, retracted-RTO, and ambiguous turns with PII-free prompts. On `LLMUnavailableError`, `best_effort_fallback` rescues standard orders before safely escalating unparseable turns.
- **`OPT_OUT_SCOPE=awb` vs `phone`:** The sandbox assigns phone `9167021521` to unrelated generated NDRs; phone-wide opt-out would suppress unrelated test AWBs. Production switches to `phone` once real customer numbers flow.
- **Pure `policy.py` + Thin `orchestrator.py`:** Zero DB/HTTP imports in policy let every rule (compound bait+slot, `already_paid` → Ops, `"no landmark"` ask-once, one-shot `address+slot`, reopen `RESOLVED_RESCHEDULED` while locking `OPT_OUT`/`ABUSE`/`RTO`) be tested deterministically.

## 5. Pilot Success Metrics & Week 1 Shadow → Canary Plan
| Metric | Baseline | Target | Guardrail |
| --- | --- | --- | --- |
| **Pilot RTO Rate** | 31% | **< 24%** | Actual re-attempt delivery success **> 70%** |
| **Median TTR / First SLA** | > 4h / ~35% | **< 2h / < 30 min** | Contacted via webhook + 28 RPM poller |
| **Cost / Rescue** | Manual desk | **< ₹10** (`~₹0.15–₹0.28`) | `(LLM tokens + ₹0.15 Meta 24h session) / rescued` |
| **Safety & Duplicates** | Manual audit | **0 leaks / 0 dupes** | **Kill-switch: > 1% wrong-reschedule rate** |

- **Days 1–2 (Shadow, 0% outbound):** Ingest live NDRs, score NLU/masking/pincode checks, spot-audit 50 threads.
- **Days 3–5 (10% Canary):** Watch wrong-reschedule (`>1%` halts rollout), opt-out leaks (`0` tolerance), `AMBIGUOUS_UNRESOLVED`, p95 latency.
- **Days 6–7 (Review):** Join courier delivery-outcome webhooks vs control brands before expanding.

## 6. Scope & Out of Scope
- **In Scope:** Webhook (`POST /api/webhooks/tms`) + backup poller; multi-tenant `(tms_api_key_hash, awb)` TMS client (`10s` GET / `20s` write deadlines, `A→B→A` `seq`, delta reconcile-before-retry); 2-Tier EN/Hinglish/HI/TA agent; Ops Console (COD at risk/rescued, duplicates prevented, `by_reason`, takeover, DTMF voice); 300-sample + 60-case adversarial evals.
- **Out of Scope:** Refund/discount/free-delivery promises, Sunday/`>+3d` IST bookings, WABA approval, payment settlement, route optimization.

## 7. Key Risks & Mitigations
1. **Lost Write Responses / Double-Booking:** Per-`(key_hash, awb)` lock, `A→B→A` `seq`, delta `is_state_applied`, `10s`/`20s` deadlines; unreachable reconcile `GET` raises `TMSAmbiguousError` (0 blind `POST` retries).
2. **PII Leaks (incl. Unicode Digits):** Devanagari/Tamil digit normalization before masking `91`-phones, UPI, PAN, Aadhaar, cards, API keys, vault literals, and `[NEW_ADDRESS_CAPTURED]`.
3. **Logging Crash & Bottleneck:** `uvicorn.access` 5-tuple preservation + O(1) static regex & cached secrets filter (deleted per-line vault regex loop).
4. **LLM 429 / Outage:** Tier-1 fast-path + Flash-Lite fallback + `best_effort_fallback` + safe `ESCALATED_HUMAN`.

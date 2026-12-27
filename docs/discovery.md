# Dellivery NDR Rescue — Discovery Note (M1)

## 1. Problem & Executive Context
Roughly **18% of COD shipments** fail on first attempt (NDR). Dellivery's **40-person Gurugram desk** dials from spreadsheets and reaches only **~35%**—often after cutoff—pushing pilot-brand RTO rates to **31%**. Each RTO costs brands **₹150–₹200** in two-way freight.

This pilot deploys a **Hybrid Neuro-Symbolic NDR Rescue platform**: deterministic safety/TMS engineering wrapped around **Gemini 2.5 Flash (`thinking_budget=0`)** multilingual chat across English, Hinglish, Hindi (Devanagari), and Tamil, paired with a live Ops Console for triage, takeover, and DTMF voice fallback.

## 2. Users & Stakeholders
- **NDR Customers:** COD buyers across 10 pilot cities needing 1–2-turn resolution in their preferred language/script.
- **Gurugram NDR Desk (40 agents + Lead):** Triage urgent `Attempt #2` / high-COD orders, handle escalations, and jump into any live chat (auto-pausing AI).
- **Head of Last-Mile Ops & 10 D2C Brands:** Track rescued %, RTO rate, TTR, and ₹/rescue; configure brand tone, allowed actions, languages, and voice fallback (`Bewakoof`, `Bombay Shaving Co`, `Lenskart Lite`, `Mamaearth`, `Plum`, `Snitch`, `Sugar Cosmetics`, `The Souled Store`, `Wakefit`, `boAt`).
- **Couriers & TMS:** Receive clean, deduplicated schedules without double-booked runs or invalid pincodes.

## 3. Baseline Process & Pilot Data Insights (`n=2,000` NDRs, `n=300` Chats)
- **COD GMV & Freight Exposure:** **₹18,52,500** GMV at risk (`min ₹199`, `med ₹899`, `max ₹1,649`), **₹3–4L** direct RTO exposure. **54 orders (2.7%) = ₹199** (RTO consumes 75–100% of value); **603 (30.2%) > ₹1,200** (highest value-at-risk).
- **Attempt-2 Cliff:** `attempt_no=2` accounts for **50.8% (1,015/2,000)**—one failure from auto-RTO. Queue triage prioritizes escalations, `Attempt #2`, and high-COD orders.
- **Failure Mix:** `CUSTOMER_NOT_REACHABLE` 37.9%, `ADDRESS_ISSUE` 23.1% (**20% of address fixes start with 5-digit pins**), `FUTURE_DELIVERY_REQUESTED` 13.5%, `CUSTOMER_REFUSED` 13.3%, `COD_NOT_READY` 12.3%.
- **Language Skew:** `preferred_language=null` on **30.7% (613/2,000)**. Actual replies diverge from TMS priors: Delhi **70% Hinglish**, Pune **53% Hinglish**, Mumbai **45% Hinglish / 34% EN / 21% HI**, Lucknow **60% HI / 40% Hinglish**, Patna **100% HI**, Chennai/Coimbatore **100% TA**.
- **24h Volume & Quiet Hours:** Flat arrival `00:00–23:59 IST` (`65–102/hr`, **`Sun: 401`**). Automated reminders/IVR voice respect **21:00–09:00 IST quiet hours** to prevent DND complaints and `STOP` spikes.
- **Live TMS Sandbox Findings:** Validates dates strictly in **IST** (rejects Sunday & `+4d`); `address` does **not** auto-schedule `reattempt` (requires sequential writes); `opt-out` returns `409 OPTED_OUT` on subsequent writes; `RTO_CONFIRMED` is **not** locked server-side (must be locked in app FSM); `Idempotency-Key` replays return `idempotent-replay: true`.

## 4. Success Metrics & Shadow → Canary Rollout Plan
| Metric | Baseline | 4-Week Target | Rollout Phase |
| --- | --- | --- | --- |
| **Pilot RTO Rate** | 31% | **< 24%** | Week 1 shadow audit → Weeks 2–4 canary |
| **Re-attempt Delivery Success** | — | **> 70%** | Tracks real door completion (prevents "fake rescues") |
| **Median Time to Resolve (TTR)** | > 4h | **< 2 hours** | NDR ingestion to confirmed TMS write-back |
| **First Outreach SLA** | ~35% reached | **< 30 min** | Live polling + immediate outreach |
| **Cost / Rescued Shipment** | Manual desk | **< ₹10** (`~₹0.28` est.) | `(LLM tokens + ₹0.15 Meta 24h session) / rescued` |
| **Safety & Duplicates** | Manual audit | **0 leaks / 0 dupes** | Automated eval + outbox reconciliation ledger |

## 5. Scope & Non-Scope
- **In Scope:** Multi-tenant `(tms_api_key_hash, awb)` TMS integration (`28 RPM`, retries, permanent DB+memory pincode cache, delta Reconcile-Before-Retry); Gemini 2.5 Flash (`thinking_budget=0`) + verified template firewall; 1 reminder + interactive DTMF voice bonus; live Ops Console with urgency sort, auto-takeover, brand config (G2), and real-`TMSClient` eval harness (G1).
- **Out of Scope:** Refunds/discounts/free-delivery promises, Sunday or `>+3d` IST bookings, courier route optimization, billing settlements, or replacing carrier telephony infrastructure.

## 6. Key Risks & Mitigations
1. **Lost Write Responses / Double-Booking:** Per-`(key_hash, awb)` locks, composite `Idempotency-Key`, delta `is_state_applied`, retryable reconcile `GET` (never blind-retries `POST` if `GET` stays unreachable).
2. **TMS Overwriting `RTO_CONFIRMED` & `409 OPTED_OUT`:** Enforced terminal-state lock in app FSM; immediate `CLOSED_OPT_OUT` transition on `STOP` or `409 OPTED_OUT`.
3. **PII Leakage to LLMs & Logs:** Zone A (`name`, `phone`, `original_address`) never enters prompts/templates; Zone B masks `91`-phones, UPI IDs, PAN, Aadhaar, cards, keys; Turn N+1 replaces new street addresses with `[NEW_ADDRESS_CAPTURED]`.
4. **LLM Latency / Outage:** `thinking_budget=0` + Pydantic `response_schema` + 2 retries → `gemini-2.5-flash-lite` → safe `ESCALATED_HUMAN` (zero wrong writes).

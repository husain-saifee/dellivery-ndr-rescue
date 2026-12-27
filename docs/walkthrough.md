# Dellivery NDR Rescue — Walkthrough & Engineering Log

## 3-Line Submission Summary
1. Consolidated **Dellivery NDR Rescue** into a lean **2-Tier Neuro-Symbolic** platform: Tier-1 deterministic `fast_nlu` (₹0, single-intent) + Tier-2 **Gemini 3.5 Flash-Lite (`thinking_level="MINIMAL"` → `gemini-3.1-flash-lite` fallback)** feeding a pure, zero-I/O `app/agent/policy.py` firewall across EN, Hinglish, Hindi Devanagari, and Tamil.
2. Hardened multi-tenant `(tms_api_key_hash, awb)` TMS execution with **28 RPM limiting**, permanent DB+LRU pincode cache, **Zero-TX-Across-I/O**, **`10s` GET / `20s` write wall-clock deadlines**, **`A→B→A` `seq` idempotency**, and delta Reconcile-Before-Retry (0 blind `POST` retries).
3. Shipped a live **Ops Console** (`COD at risk`, `COD rescued`, `duplicates prevented`, `by_reason`, urgency sort, auto-takeover, brand playbooks, DTMF voice), lean `POST /api/webhooks/tms` ingress, and dual eval harnesses (`eval/run_eval.py` 300-sample + `eval/adversarial_eval.py` 60-case chaos).

---

## Real Bugs Caught & Fixed During This Consolidation

1. **`uvicorn.access` 5-tuple crash (`TypeError: cannot unpack non-iterable NoneType object`):**
   `PIIRedactingFilter.filter()` pre-formatted `record.getMessage()` and set `record.args = None`, crashing Uvicorn's `AccessFormatter` on every HTTP request. *Fix:* When `record.name == "uvicorn.access"` and `record.args` is a tuple of length `>= 5`, scrub only `str` elements and preserve the tuple.
2. **O(N) global log filter regex bomb:**
   `_VAULT_LITERALS` recompiled and looped over every registered customer name/phone/address on *every single log line*. *Fix:* Deleted `_VAULT_LITERALS` from the global filter; kept per-shipment `pii_vault` scrubbing inside `mask_text(text, pii_vault=...)` and reduced `PIIRedactingFilter` to 7 pre-compiled static regexes + **1 cached alternation regex** for `_SENSITIVE_SECRETS` (rebuilt only on new API key registration).
3. **Pure-LLM 429 / outage risk → 2-Tier architecture:**
   Routing trivial `"tomorrow morning"` or `"STOP"` turns through Gemini wasted latency, tokens, and escalated on 429/missing key. *Fix:* Added strict Tier-1 `fast_nlu.try_fast_classify()` (₹0, defers all compound/frustrated/sarcastic/retracted-RTO/bait turns to Tier-2 Gemini 3.5 Flash-Lite) plus `best_effort_fallback()` triggered strictly on `LLMUnavailableError`.
4. **Devanagari / Tamil Unicode digit PII bypass & house-number date false-positives:**
   Numerals like `९८७६५४३२१०` or `௯௮௭௬௫௪௩௨௧௦` slipped past ASCII phone/pincode regexes, and `Flat 12/3` could match `DD/MM` dates. *Fix:* Added `to_ascii_digits()` at the entry of `mask_text()`, `mask_ops_display_text()`, and `dates.normalize_text()`; added house-number prefix guard in `_parse_explicit_date()`.
5. **Unbounded TMS hangs & `A→B→A` key collision:**
   Retried `GET`/`POST` and `429 Retry-After` sleeps had no wall-clock cap, and reopening `RESOLVED_RESCHEDULED` (`A → B → A`) collided on `seq=1`. *Fix:* Enforced `10s` GET / `20s` write wall-clock deadlines across `rate_limiter.acquire`, `httpx` timeout, and backoff/429 waits (still raising `TMSAmbiguousError` with 0 blind `POST` retries); bumped `seq` only when a newer write superseded `existing` AND live TMS differs from target.
6. **Prior live-TMS findings retained:**
   `RTO_CONFIRMED` is overwritten server-side if `/reattempt` is called (locked permanently in app FSM); `/address` doesn't auto-schedule re-attempt (chained sequentially); `opt-out` returns `409 OPTED_OUT`; Zero-TX-Across-I/O prevents pool starvation; composite `(tms_api_key_hash, awb)` isolates multi-tenant eval runs; `address_line1` is replaced by `[NEW_ADDRESS_CAPTURED]` on Turn N+1; `already_paid` escalates to Ops without ever calling `/payment-mode`.
7. **Empirical Gemini model bake-off (why we locked `3.5-flash-lite` + `3.1-flash-lite`):**
   Benchmarked GA candidates on the 15 Stage-2 turns bypassing System 1 `STOP` & Tier-1 `fast_nlu`: `gemini-2.5-flash-lite` returned **`404 NOT_FOUND`** (deprecated for new keys), `gemini-3.5-flash` returned **`503 UNAVAILABLE`**, `gemini-3.6-flash` timed out on `MINIMAL` and hit **`429 RESOURCE_EXHAUSTED`** on `LOW`, `gemini-3.8-flash` rejected `MINIMAL` with **`400 INVALID_ARGUMENT`** and timed out on `LOW`, and `gemini-2.5-flash` is deprecated Dec 1, 2026 (silently auto-routing to `gemini-3.5-flash-lite`). *Fix:* Locked **`gemini-3.5-flash-lite`** (`5/5` schema & accuracy, `p50=1223ms`, `0` errors) + **`gemini-3.1-flash-lite`** (`5/5` schema & accuracy, `p50=1100ms`, `0` errors), both with `thinking_level="MINIMAL"`, immediate failover on `429`/`404`/`400`, keeping `thinking_budget=0` only for explicit `2.5` overrides, and made pricing transparent/env-configurable (`LLM_INPUT_INR_PER_1M` / `LLM_OUTPUT_INR_PER_1M`).
8. **30-case unseen live red-team audit caught 4 subtle production bugs (26/30 → 30/30, 0 safety issues):**
   - *False-positive `STOP` on `"लिंक मत भेजो"` / `"link mat bhejo"` (`already_paid`):* Bare `मत भेजो` permanently opted out paying customers! *Fix:* Guarded `is_opt_out()` against payment-link/order/parcel targets when no explicit message-opt-out term appears.
   - *Off-by-1 LLM `slot_date` on Tanglish `"naalai"`:* Live model returned `+2` instead of `+1`. *Fix:* `_resolve_date_deterministic_first()` prioritizes deterministic IST date parsing over LLM `slot_date` whenever recognized.
   - *Hallucinated booking claim in `clarify` `draft_reply`:* Model wrote `"schedule kiya ja raha hai"` while `state=COLLECTING` (no TMS write!). *Fix:* Added `_FAKE_ACTION_CLAIM_RE` filter in `policy._safe_empathy()` + tightened system instruction Rule 9.
   - *Missed `"dophr"` SMS typo & `"pehle hi gpay se de diye"` `already_paid`:* Added `dophr`/`dophar` slot aliases, broadened multilingual `already_paid` regex, and added a policy-level override turning `intent="prepaid"` → `already_paid` when `is_already_paid(raw_text)` is true.

---

## Ops-Head Role-Play: Handling a Wrong Reschedule (Ritu Malhotra)

1. **Root cause with evidence (30s):** Open AWB in Ops Console → **Timeline + TMS writes**. Check masked customer turn, detected intent/language, `model_used` (Tier-1 vs Tier-2), `Idempotency-Key`, `attempts`, `http_status`, and `status` (`RECONCILED` vs `CONFIRMED`) to separate NLU misparse (e.g., negated date `"Aaj nahi, kal shaam"`) from lost-response network fault.
2. **Blast radius audit:** Query `tms_actions` over the past 24h for `AMBIGUOUS_UNRESOLVED`, `attempts > 1`, or `CONVERSATION_REOPENED` rows; check same-brand / same-city cluster rates.
3. **Immediate fix:** Click **Take over** (auto-pauses AI), apologize & confirm the right slot with the shopper, issue the corrected idempotent re-attempt write, and notify the hub before dispatch cutoff.
4. **Systemic prevention:** Negation stripping before date/slot matching, mandatory `AWAITING_CONFIRMATION` gate, IST/Sunday server validation, `A→B→A` `seq` guard, `AMBIGUOUS_UNRESOLVED` hard stop (0 blind POSTs), and adding the anonymized thread to `tests/test_final_invariants.py` + `eval/adversarial_eval.py`.

---

## Scoping Trade-Offs (15-Minute Walkthrough Reference)
- **Single-process FastAPI + SQLAlchemy (SQLite WAL dev / Postgres prod)** over microservices/Redis: fits pilot volume with one container (`--workers 1`), dynamic `$PORT`, zero queue loss, and clean composite tenant keys.
- **2-Tier Neuro-Symbolic** over pure rules or pure LLM: ₹0 deterministic path for unambiguous traffic + safety/dates/writes, Gemini 3.5 Flash-Lite (`3.1-flash-lite` fallback) strictly for messy language, zero PII exposure to LLM.
- **`OPT_OUT_SCOPE=awb` default** vs `phone`: sandbox reuses `"9167021521"` across unrelated test AWBs; production flips to `phone`.
- **Lean webhook + backup poller:** `POST /api/webhooks/tms` (optional `X-Webhook-Secret`, `ndr_id` dedup) cuts polling latency while preserving recovery from dropped webhooks.
- **Unused weight removed:** Dropped `openai==2.15.0` from `requirements.txt`, dropped `ndr_events.jsonl` from `Dockerfile`, removed repo snapshot/scratch dumps, slimmed `orchestrator.py` from 1,260 lines to ~330 lines.

---

## Week 1 Rollout Metrics & Kill-Switch
- **North Star:** Pilot RTO rate (`31% → <24%`), **actual re-attempt delivery success (`>70%`)**, net RTO freight saved (`₹150–₹200/order` vs `~₹0.15–₹0.28/rescue`).
- **Operational & Safety Guardrails:** Wrong-reschedule rate (**kill-switch: `>1%` halts canary**), duplicate writes (`0`), `AMBIGUOUS_UNRESOLVED` count, opt-out leaks (`0` tolerance), `already_paid` Ops queue SLA, Tier-1 vs Tier-2 split, p95 latency, median TTR (`<2h`), Attempt-2 rescue rate.

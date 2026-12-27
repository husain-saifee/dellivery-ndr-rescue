# Changelog

All notable changes to Dellivery NDR Rescue are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.0.0] - 2026-12-27

### Added
- **2-Tier Neuro-Symbolic NDR Brain**: Tier-1 deterministic `fast_nlu` (`app/agent/fast_nlu.py`) handling clean unambiguous turns at ₹0, paired with Tier-2 `gemini-3.5-flash-lite` (`thinking_level="MINIMAL"`) and `gemini-3.1-flash-lite` fallback (`app/agent/llm.py`).
- **Pure Policy Engine** (`app/agent/policy.py`): zero DB/HTTP imports; enforces `already_paid` human escalation, compound `no_promise` + slot confirmation, one-shot `address + slot` chaining, and safe `RESOLVED_RESCHEDULED` reopen with permanent opt-out/abuse/RTO locks.
- **Unicode-Aware Date & Address Parsing** (`app/agent/dates.py`): Devanagari/Tamil digit normalization, negation stripping (`"not today, tomorrow"`), explicit dates (`28 Dec`, `28/12`, `28 tarikh`), 24h clocks, and Indian clock phrases (`10 baje`, `6 மணிக்கு`).
- **Webhook Ingress & Enhanced Ops Metrics**: `POST /api/webhooks/tms` (`app/api/webhook_routes.py`) and `cod_at_risk_inr`, `cod_rescued_inr`, `duplicate_writes_prevented`, and `by_reason` metrics in `GET /api/ops/metrics`.
- **Adversarial & Invariant Test Suites**: `eval/adversarial_eval.py` (60 unseen cases) and expanded `tests/test_final_invariants.py`.
- **Monsoon Canopy & Marigold UI**: Redesigned Ops Inbox (`/`) and WhatsApp Simulator (`/chat`) with translucent Liquid Glass chrome, cotton-paper message thread, rolling spring KPIs, delivery route stepper, ink-seal status stamps, `⌘K` Command Palette, `J`/`K`/`D` keyboard shortcuts, and ambient route corridor artwork (`bg-canopy.svg`).

### Fixed
- `uvicorn.access` `TypeError` crash on every HTTP request by preserving `>=5`-element arg tuples in `PIIRedactingFilter.filter()` (`app/safety/pii.py`).
- O(N) per-log-line vault regex compilation bottleneck replaced with pre-compiled static patterns + single cached secret alternation regex.
- Devanagari/Tamil digit PII masking via `to_ascii_digits()` inside `mask_text()` and `mask_ops_display_text()`.
- TMS wall-clock deadlines (`tms_get_deadline_seconds=10.0`, `tms_write_deadline_seconds=20.0`) and explicit `A -> B -> A` idempotency `seq` bump (`app/tms/client.py`).
- `fetchOpsMetrics` in `frontend/src/api.ts` dropping `cod_at_risk_inr`, `cod_rescued_inr`, `duplicate_writes_prevented`, and `by_reason`.
- Missing `COPY frontend/public ./public` in `Dockerfile`.

### Removed
- Unused `openai==2.15.0` dependency from `requirements.txt`.
- Unused `ndr_events.jsonl` copy from runtime `Dockerfile` stage.

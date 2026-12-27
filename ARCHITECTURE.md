# Architecture — Dellivery NDR Rescue

## System Overview

Dellivery NDR Rescue is a **2-Tier Neuro-Symbolic** COD recovery system serving a single container (FastAPI + SQLAlchemy 2 + React 18 SPA) backed by Neon Serverless Postgres in Singapore (`ap-southeast-1`) and hosted on Render Free Docker (`singapore`).

```mermaid
flowchart LR
    TMS["Live / Mock TMS\nCloudFront HTTPS"] -->|Poll / Webhook| API["FastAPI App\n(--workers 1)"]
    WA["Buyer Message\nEN · Hinglish · HI · TA"] --> S1["System 1 Guards\nSTOP · PII · Locks"]
    API --> S1
    S1 --> T1{"Tier-1 fast_nlu\nUnambiguous?"}
    T1 -->|Yes · ₹0| POL["Pure Policy Engine\napp/agent/policy.py"]
    T1 -->|No| T2["Tier-2 Gemini 3.5 Flash-Lite\nFallback: 3.1 Flash-Lite"]
    T2 --> POL
    POL --> PIN["Pincode Cache\nGET /v1/pincodes"]
    POL --> WR["TMSClient\n28 RPM · Delta Reconcile"]
    WR --> TMS
    API <--> DB[("Neon Postgres\npsycopg v3")]
    API -->|SSE /api/ops/stream| UI["Ops Inbox (/) &\nSimulator (/chat)"]
```

## Request & Turn Pipeline (`app/agent/orchestrator.py`)

Every turn executes under a per-conversation `asyncio.Lock` with **Zero-TX-Across-I/O** (read snapshot committed before any network await, then a single atomic commit):

1. **System 1 Guards (`app/safety/`):** Permanent terminal locks (`CLOSED_OPT_OUT`, `CLOSED_ABUSE`, `RESOLVED_RTO_CONFIRMED`), human-takeover silence, pre-LLM `STOP` opt-out write to TMS, and Unicode digit normalization (`०-९`, `௦-௯` → `0-9`) before PII masking. `RESOLVED_RESCHEDULED` remains reopenable on explicit new requests.
2. **Tier-1 Fast NLU (`app/agent/fast_nlu.py`, `dates.py`):** Handles clean single-intent turns at ₹0 — negation-stripped IST dates (`"not today, tomorrow morning"`), `28 tarikh` / `10 baje` / `6 மணிக்கு`, address + pincode extraction, prepaid switch, `already_paid`, bare opt-out/abuse, and off-topic redirects. Ambiguous, frustrated, sarcastic, retracted, or discount-bait turns bypass Tier-1.
3. **Tier-2 LLM (`app/agent/llm.py`):** Calls `gemini-3.5-flash-lite` (`thinking_level="MINIMAL"`) with strict Pydantic `response_schema`, 2 transient retries, and immediate failover to `gemini-3.1-flash-lite` on `429`/`404`/`400`. If both fail or no key is set, `best_effort_fallback` resolves unambiguous core intents instead of blindly escalating.
4. **Pure Policy Engine (`app/agent/policy.py`):** Zero DB or HTTP imports. Enforces brand policy, no-promise refusal (while preserving valid slots/addresses in compound messages), `already_paid` → `ESCALATED_HUMAN` (never calls `/payment-mode`), graceful landmark omission, and sequential `address_update` → `reattempt` chaining.
5. **TMS Execution (`app/tms/client.py`):** Sliding-window `28 RPM` per API key, wall-clock deadlines (`10s` GET / `20s` write), `seq`-aware `A → B → A` idempotency keys, and **delta reconciliation**: before retrying any ambiguous POST, performs `GET /v1/shipments/{awb}` and compares against `baseline_snapshot`; if `GET` is unreachable, raises `TMSAmbiguousError` instead of blind-retrying `POST`.

## Data Model (`app/db/models.py`)

Multi-tenant isolation uses a composite primary key `(tms_api_key_hash, awb)` derived from SHA-256 of each tenant's TMS API key so two tenants sharing an AWB never collide.

```mermaid
erDiagram
    BRAND_CONFIGS {
        string brand_id PK
        string name UK
        string tone
        json allowed_actions
        json languages
        int max_reschedule_days
        bool allow_prepaid_switch
        bool voice_fallback_enabled
    }
    PINCODE_CACHE {
        string pincode PK
        bool valid
        bool serviceable
        datetime checked_at
    }
    SHIPMENTS {
        string tms_api_key_hash PK
        string awb PK
        string ndr_id
        string brand_id
        string reason_code
        text courier_remark
        int attempt_no
        float cod_amount
        string payment_mode
        json pii_vault
        json tms_snapshot
        string status
        bool opted_out
    }
    CONVERSATIONS {
        string id PK
        string tms_api_key_hash FK
        string awb FK
        string source
        string state
        string language
        string script
        json slot_state
        json pending_action
        bool human_takeover
        bool needs_human
        bool opted_out
        float token_cost_inr
    }
    MESSAGES {
        int id PK
        string conversation_id FK
        string sender
        text text_masked
        text text_display
        string intent
        string language
        string script
    }
    TMS_ACTIONS {
        int id PK
        string conversation_id FK
        string tms_api_key_hash
        string awb
        string action_type
        string idempotency_key UK
        json payload
        json baseline_snapshot
        string status
        int attempts
        bool reconciled_from_get
    }
    TIMELINE_EVENTS {
        int id PK
        string tms_api_key_hash
        string awb
        string conversation_id
        string event_type
        string actor
        json metadata_masked
    }
    VOICE_CALLS {
        int id PK
        string conversation_id FK
        string tms_api_key_hash
        string awb
        string language
        text script_text_masked
        string status
        string dtmf_digit
        string dtmf_outcome
    }

    SHIPMENTS ||--o{ CONVERSATIONS : has
    CONVERSATIONS ||--o{ MESSAGES : contains
    CONVERSATIONS ||--o{ TMS_ACTIONS : executes
    CONVERSATIONS ||--o{ VOICE_CALLS : triggers
    SHIPMENTS ||--o{ TIMELINE_EVENTS : audits
```

## API Surface

| Group | Endpoints | Notes |
| --- | --- | --- |
| Health | `GET /api/health` | Zero-SQL probe (keeps Render warm while Neon sleeps) |
| Eval hooks | `POST /api/eval/conversations`, `POST /api/eval/conversations/{conversation_id}/messages`, `POST /api/eval/conversations/{conversation_id}/tick` | Gated by `ENABLE_EVAL_HOOKS` |
| Simulator | `POST /api/chat/sessions`, `GET /api/chat/sessions/{id}`, `POST /api/chat/sessions/{id}/messages` | Optional `X-Gemini-Api-Key` BYOK header (never persisted) |
| Ops Console | `GET /api/ops/metrics`, `GET /api/ops/conversations`, `GET /api/ops/conversations/{id}`, `POST .../takeover`, `POST .../messages`, `POST .../remind`, `POST .../voice-fallback`, `POST /api/ops/sync`, `POST /api/ops/sandbox/seed`, `GET/PUT /api/ops/brands`, `GET /api/ops/stream` | Real-time SSE updates |
| Voice | `POST /api/voice/{call_id}/dtmf` | Interactive IVR digit (`1`/`2`/`3`) resolution |
| Webhook | `POST /api/webhooks/tms` | Deduplicates by `ndr_id`; optional `X-Webhook-Secret` |

## Key Engineering Trade-offs

| Decision | Trade-off | Why Chosen |
| --- | --- | --- |
| **2-Tier NLU (`fast_nlu` + Gemini) vs pure LLM** | ~250 lines of deterministic parsers to maintain | Cuts LLM calls on clean turns to ₹0, lowers p50 latency, and survives Gemini 429/outages via `best_effort_fallback`. |
| **`--workers 1` single process** | No horizontal multi-worker scaling in-process | Keeps `28 RPM` sliding-window limiter, per-conversation `asyncio.Lock`, and SSE fan-out coherent with zero Redis cost. |
| **`ENABLE_BACKGROUND_WORKERS=false` in cloud** | No 30s background reminder loop on free tier | Keeps Neon Postgres scaled to zero (0 CU-hrs while idle) so free 100 CU-hrs/mo lasts well past Jan 31. Reminders remain triggerable from Ops UI and `/api/eval/.../tick`. |
| **`gemini-3.5-flash-lite` + `3.1-flash-lite` (`MINIMAL`)** | Slightly less reasoning depth than large thinking models | Live bake-off showed `5/5` schema & accuracy with zero errors (unlike `3.5-flash` 503s, `3.6-flash` 429s, and deprecated `2.5-flash` alias). |
| **Delta Reconcile-Before-Retry vs blind POST retries** | Extra `GET` call after uncertain write failures | Prevents duplicate reschedules/address overwrites on lost-write timeouts; unreachable `GET` escalates safely as `TMSAmbiguousError`. |
| **O(1) static `PIIRedactingFilter` + per-shipment `pii_vault` masking** | Vault literals aren't scanned inside arbitrary global log lines | Eliminates O(N) per-log regex compilation bottleneck and fixes `uvicorn.access` 5-tuple crash while scrubbing prompts/messages/timelines strictly. |
| **Optional session-only BYOK (`window.sessionStorage`)** | Key clears when browser tab closes | Lets anyone test live Gemini without committing keys to Git or storing user keys on the server/database. |
| **Pooled Neon `postgresql+psycopg://` + SQLite local** | Normalized URL helper in `app/db/session.py` | Avoids `psycopg2` import crash on Render/Neon while keeping fast zero-setup SQLite for tests and local runs. |

## Security & Deployment Notes

- **Secrets:** Zero secrets committed to Git history; `DATABASE_URL`, `GEMINI_API_KEY`, and `TMS_DEFAULT_API_KEY` are injected as Render environment secrets only.
- **PII & Prompt Injection:** Customer messages are wrapped in `<customer_message>` delimiters; Devanagari/Tamil digits are normalized to ASCII before regex masking; `X-Gemini-Api-Key` headers are registered with the log scrubber and never written to the DB.
- **Uptime:** Render Free (`750 hrs/mo` sole service) + permanent Neon Free Postgres (Singapore `ap-southeast-1`) + `cron-job.org` pinging `GET /api/health` every 10 minutes (zero SQL queries, keeping Neon asleep).

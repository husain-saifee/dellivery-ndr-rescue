<div align="center">

<img src="assets/hero.png" alt="Dellivery NDR Rescue banner" width="100%" />

# Dellivery NDR Rescue

**2-Tier Neuro-Symbolic COD recovery agent across English, Hinglish, Hindi (Devanagari), and Tamil — with delta-reconciled TMS writes, live human takeover, and an interactive ops desk.**

[![License](https://img.shields.io/github/license/husain-saifee/dellivery-ndr-rescue?style=flat-square&color=0f3328)](LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/husain-saifee/dellivery-ndr-rescue/ci.yml?style=flat-square&label=ci&color=17b279)](.github/workflows/ci.yml)
[![Last Commit](https://img.shields.io/github/last-commit/husain-saifee/dellivery-ndr-rescue?style=flat-square&color=0f3328)](https://github.com/husain-saifee/dellivery-ndr-rescue/commits/main)
[![Repo Size](https://img.shields.io/github/repo-size/husain-saifee/dellivery-ndr-rescue?style=flat-square&color=0f3328)](https://github.com/husain-saifee/dellivery-ndr-rescue)
<br />
![Python](https://img.shields.io/badge/Python-3.13-0f3328?style=flat-square)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-0f3328?style=flat-square)
![React](https://img.shields.io/badge/React-18-0f3328?style=flat-square)
![Gemini](https://img.shields.io/badge/Gemini-3.5_Flash--Lite-c47606?style=flat-square)

<br /><br />
**[Live Ops Inbox](https://dellivery-ndr-rescue-ppy3.onrender.com)** &nbsp;·&nbsp; **[WhatsApp Simulator](https://dellivery-ndr-rescue-ppy3.onrender.com/chat)** &nbsp;·&nbsp; **[Architecture](ARCHITECTURE.md)** &nbsp;·&nbsp; **[Demo Video](assets/demo.mp4)**

</div>

---

Cash-on-delivery Non-Delivery Reports (NDRs) turn profitable D2C orders into costly two-way Return-to-Origin (RTO) losses. Dellivery NDR Rescue contacts buyers in their own language and script, resolves unambiguous intents locally at ₹0 via deterministic NLU, escalates nuanced/compound turns to Gemini 3.5 Flash-Lite, and writes back to the TMS safely under lost-write faults.

<p align="center">
  <img src="assets/ops-inbox.png" alt="Dellivery NDR Rescue Ops Inbox showing Tamil outreach, delivery route stepper, and telemetry bar" width="100%" />
  <br />
  <sub><em>Ops Inbox (/) — unified telemetry bar, brand-coded triage queue, cotton-paper conversation thread, and 3-step delivery route tracker.</em></sub>
</p>

## Live Walkthrough

<p align="center">
  <img src="assets/demo.gif" alt="Animated walkthrough of Dellivery NDR Rescue Ops Inbox, Details breakdown, Command Palette, and Tamil thread" width="100%" />
  <br />
  <sub><em>Preview clip — download or watch the full captioned walkthrough: <a href="assets/demo.mp4"><code>assets/demo.mp4</code></a>.</em></sub>
</p>

## Features

- **Cuts LLM spend and latency with 2-Tier routing:** `app/agent/fast_nlu.py` resolves clean single-intent turns (date/slot reschedule, address+pincode, prepaid switch, `already_paid`, bare opt-out/abuse) at ₹0; compound, sarcastic, frustrated, or retracted turns route to Gemini 3.5 Flash-Lite (`thinking_level="MINIMAL"`) with `gemini-3.1-flash-lite` fallback and outage rescue.
- **Eliminates duplicate TMS writes under chaos:** `app/tms/client.py` enforces wall-clock deadlines (`10s` GET / `20s` write), `28 RPM` sliding-window limiting, and delta-based *Reconcile-Before-Retry* (`GET` before any retry; unreachable `GET` escalates as `AMBIGUOUS_UNRESOLVED` instead of blind-retrying `POST`).
- **Prevents PII leaks and unauthorized promises:** `app/safety/pii.py` normalizes Devanagari/Tamil digits before masking phones, UPI handles, emails, PAN, cards, Aadhaar, and API keys; `PIIRedactingFilter` runs in O(1) static regexes without crashing `uvicorn.access`.
- **Handles Indian multilingual edge cases natively:** Negation-stripped IST dates (`"not today, tomorrow morning"`), `28 tarikh` / `28 Dec` / `10 baje` / `6 மணிக்கு`, courier-remark-aware openers across EN, Hinglish, Hindi Devanagari, and Tamil script, and one-shot `address + slot` chaining.
- **Keeps Ops in full control:** Real-time SSE inbox (`/`), WhatsApp simulator (`/chat`), `⌘K` Command Palette, `J`/`K`/`D` keyboard navigation, human takeover pausing AI immediately, per-brand policy modal, and interactive TTS + DTMF (`1`/`2`/`3`) voice fallback.
- **Zero-config BYOK fallback when no server key is set:** When `GEMINI_API_KEY` is unset, `/chat` surfaces a centered inline key card (also reachable via top-bar **Add key** or `⌘K`) that stores the key only in `window.sessionStorage` and sends it per request over `X-Gemini-Api-Key` — never persisted to the server, database, or logs.

## Architecture

```mermaid
flowchart LR
    TMS["Mock / Live TMS"] -->|Sync / Webhook| IN["FastAPI Ingress"]
    WA["Customer Reply\nEN · Hinglish · HI · TA"] --> S1["System 1 Guards\nSTOP · PII · Locks"]
    IN --> S1
    S1 --> T1{"Tier-1 fast_nlu\nUnambiguous?"}
    T1 -->|Yes · ₹0| POL["Pure Policy Engine\napp/agent/policy.py"]
    T1 -->|No| T2["Tier-2 Gemini 3.5 Flash-Lite\nFallback: 3.1 Flash-Lite"]
    T2 --> POL
    POL --> WR["TMSClient\n28 RPM · Reconcile-Before-Retry"]
    WR --> DB[("SQLAlchemy\nComposite Tenant Key")]
    DB -->|SSE Stream| UI["Ops Inbox (/) &\nSimulator (/chat)"]
```

| Layer | Responsibility |
| --- | --- |
| `app/safety/` | Pre-LLM opt-out, Unicode digit normalization, O(1) `PIIRedactingFilter`, no-promise guard |
| `app/agent/` | `fast_nlu.py` (₹0 Tier-1), `dates.py` (IST + negation stripping), `llm.py` (strict schema), `policy.py` (pure FSM), `orchestrator.py` |
| `app/tms/` | `TMSClient` deadlines, `seq`-aware `A → B → A` idempotency keys, delta reconciliation, `pincode_cache` |
| `app/api/` | Ops REST + SSE (`/api/ops/*`), Simulator (`/api/chat/*`), Voice DTMF (`/api/voice/*`), Webhook (`/api/webhooks/tms`), env-gated Eval hooks |
| `frontend/` | React 18, Vite 6, Tailwind v4, shadcn/ui, `motion` spring physics |

## Quickstart

**Prerequisites:** Python `3.13+`, Node.js `22+` (only needed to rebuild `frontend/`; pre-built assets live in `app/static/`).

```bash
python -m pip install -r requirements.txt
cp .env.example .env
npm --prefix frontend ci && npm --prefix frontend run build
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

On Windows PowerShell, use `Copy-Item .env.example .env` instead of `cp`.

- **Live deployment:** [https://dellivery-ndr-rescue-ppy3.onrender.com](https://dellivery-ndr-rescue-ppy3.onrender.com) (Render Free Docker + Neon Postgres in Singapore)
- **Ops Inbox:** `http://127.0.0.1:8000/` (local) · [`/`](https://dellivery-ndr-rescue-ppy3.onrender.com/) (live)
- **WhatsApp Simulator:** `http://127.0.0.1:8000/chat` (local) · [`/chat`](https://dellivery-ndr-rescue-ppy3.onrender.com/chat) (live)
- **Health check:** `http://127.0.0.1:8000/api/health`
- **Test logins / demo data:** **No login required.** Seven synthetic orders (`DEMO1001–DEMO1007`) auto-seed when `SEED_DEMO_ON_EMPTY=true` (or via `python -m scripts.seed_demo`). Use **Seed demo** in the top bar (or `POST /v1/sandbox/tenants` on the TMS) to test live sandbox shipments.

> [!IMPORTANT]
> Always run `--workers 1` so in-process 28 RPM rate limiting, per-AWB/conversation locks, and SSE fan-out stay coherent.

## Interface Highlights

| WhatsApp Simulator (`/chat`) | Quick Jump Palette (`⌘K` / `Ctrl+K`) |
| :---: | :---: |
| <img src="assets/whatsapp-simulator.png" alt="WhatsApp Simulator displaying Hindi Devanagari conversation and Prepaid link sent banner" width="100%" /> | <img src="assets/command-palette.png" alt="Command Palette dialog over blurred Ops Inbox showing shipment and action search" width="100%" /> |
| <sub>Hindi Devanagari prepaid UPI switch with humanized outcome banner.</sub> | <sub>Keyboard-first search across AWBs, brands, and actions (`J`/`K` move, `D` details).</sub> |

## Evaluation Results

<p align="center">
  <img src="assets/eval-chart.png" alt="Evaluation chart showing 300/300 accuracy across 9 gold actions, 4 languages, and Tier-1 vs Tier-2 turn routing" width="100%" />
  <br />
  <sub><em>Measured from <code>eval/report.md</code> — 300 conversations through real <code>TMSClient</code> with 15% injected lost-write faults (offline <code>FakeLLMClient</code>).</em></sub>
</p>

| Check | Command | Verified Result |
| --- | --- | --- |
| Full test suite | `python -m pytest -q` | `62 passed, 1 warning` |
| 300-sample eval (offline) | `python -m eval.run_eval --provider mock` | `300/300 (100.00%)`, `34/34` faults reconciled, `0` safety violations, `₹0.25` projected cost/rescue |
| 60-case adversarial eval | `python -m eval.adversarial_eval --provider offline` | `60/60 (100.0%)`, `4/4` faults reconciled, `0` safety violations |
| Frontend build | `npm --prefix frontend run build` | Exit `0`, zero warnings (`index.js` `100.17 kB` gzip) |

> [!NOTE]
> The 300-sample and 60-case runs above are **offline** pipeline verifications (`FakeLLMClient` / Tier-1 `fast_nlu` + `best_effort_fallback`). Set `GEMINI_API_KEY` in `.env` and run `python -m eval.run_eval --provider gemini` to evaluate with live Gemini 3.5 Flash-Lite.

## Usage Examples

```bash
# Health check (reports active NLU model without exposing keys)
curl http://127.0.0.1:8000/api/health
# {"status":"ok","eval_hooks_enabled":false,"llm_provider":"gemini-3.5-flash-lite"}

# Operational KPI snapshot (COD at risk, rescued, duplicates prevented, per-reason breakdown)
curl http://127.0.0.1:8000/api/ops/metrics

# TMS webhook ingress (deduplicates by ndr_id; optional X-Webhook-Secret header)
curl -X POST http://127.0.0.1:8000/api/webhooks/tms \
  -H "Content-Type: application/json" \
  -d '{"ndr_id":"NDR_9001","awb":"DLV900001","reason_code":"CUSTOMER_NOT_REACHABLE"}'
```

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./ndr_rescue.db` | SQLite locally; `postgresql+psycopg://...` for Postgres |
| `TMS_BASE_URL` | `https://d2fx6o52qv8n2b.cloudfront.net` | Target TMS base URL |
| `TMS_DEFAULT_API_KEY` | `""` | Default tenant key for sync/webhook operations |
| `TMS_RPM_LIMIT` | `28` | Per-key sliding-window rate limit |
| `TMS_GET_DEADLINE_SECONDS` | `10.0` | Wall-clock deadline for GET/reconcile calls |
| `TMS_WRITE_DEADLINE_SECONDS` | `20.0` | Wall-clock deadline for idempotent write calls |
| `TMS_WEBHOOK_SECRET` | `""` | Optional shared secret checked on `X-Webhook-Secret` |
| `GEMINI_API_KEY` | `""` | Google Gemini API key (never commit) |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Primary Tier-2 model (`thinking_level="MINIMAL"`) |
| `GEMINI_LITE_MODEL` | `gemini-3.1-flash-lite` | Fallback Tier-2 model |
| `ENABLE_EVAL_HOOKS` | `false` | Enables `/api/eval/*` test harness routes |
| `ENABLE_BACKGROUND_WORKERS` | `false` | Enables quiet-hours reminder & escalation worker |
| `SEED_DEMO_ON_EMPTY` | `false` | Seeds `DEMO1001–DEMO1007` when DB is empty |
| `INFER_LANG_FROM_CITY` | `false` | If `false`, defaults `null` `preferred_language` to English on Turn 0 |
| `WHATSAPP_UTILITY_FEE_INR` | `0.15` | Meta 24h utility session cost factor |

## Project Structure

```text
dellivery-ndr-rescue/
├── app/
│   ├── agent/          # fast_nlu, dates, llm, policy, orchestrator, templates
│   ├── api/            # ops, chat, voice, webhook, and eval routes
│   ├── db/             # composite multi-tenant SQLAlchemy models & session pool
│   ├── safety/         # O(1) PIIRedactingFilter, Unicode digit normalizer, guardrails
│   ├── static/         # pre-built Vite bundle + bg-canopy.svg
│   ├── tms/            # TMSClient, rate limiter, delta reconciliation, pincode cache
│   ├── voice/          # TTS script builder & DTMF fallback handlers
│   └── workers/        # quiet-hours reminder escalation loop
├── assets/             # README screenshots, hero, social card, eval chart, demo.mp4/.gif
├── docs/               # discovery.md and walkthrough.md
├── eval/               # 300-sample eval, 60-case adversarial eval, report.md
├── frontend/           # React 18 + Vite 6 + Tailwind v4 + shadcn/ui + motion
├── scripts/            # seed_demo.py and smoke_live_tms.py
└── tests/              # unit, chaos, voice, eval, and invariant test suite
```

## Testing

```bash
python -m pytest -q
python -m eval.run_eval --provider mock
python -m eval.adversarial_eval --provider offline
python scripts/smoke_live_tms.py
```

## Roadmap

- [x] 2-Tier `fast_nlu` + Gemini 3.5 Flash-Lite (`MINIMAL`) brain with `3.1-flash-lite` fallback
- [x] Delta-reconciled TMS client with wall-clock deadlines and `A → B → A` idempotency keys
- [x] Ops Inbox, WhatsApp Simulator, `⌘K` Command Palette, and interactive DTMF Voice
- [x] CI workflow for pytest, offline evals, and frontend build
- [ ] Run full 300-sample live `--provider gemini` eval and publish side-by-side latency/cost numbers
- [ ] Add distributed lock + Redis-backed rate limiter to support `--workers > 1`
- [ ] Add brand-level recovery trend charts and CSV export in Ops Inbox

## Stack

- **Backend:** Python 3.13, FastAPI, Uvicorn, SQLAlchemy 2, httpx, Pydantic v2, Google GenAI SDK (`google-genai`)
- **Frontend:** React 18, TypeScript, Vite 6, Tailwind CSS v4, shadcn/ui, Radix UI, Lucide icons, `motion`
- **Docs & Testing:** pytest, Matplotlib, Playwright, FFmpeg

## Feature Status

| Capability | Status | Notes |
| --- | --- | --- |
| 2-Tier NLU (`fast_nlu` + Gemini 3.5 Flash-Lite / `3.1-flash-lite`) | Live | Verified live on Render + CloudFront TMS (Cases A–D) |
| Delta-reconciled `TMSClient` (`28 RPM`, `10s`/`20s` deadlines, `A→B→A` `seq`) | Live | Lost-write & unreachable-GET chaos verified in pytest + eval |
| Ops Inbox, SSE stream, Human Takeover, Brand Rules, `⌘K` Palette | Live | Pre-seeded `DEMO1001–DEMO1007` persisted in Neon Postgres |
| WhatsApp Simulator (`/chat`) + optional BYOK key card (`sessionStorage`) | Live | Card stays hidden when server `GEMINI_API_KEY` is configured |
| Interactive TTS + DTMF (`1`/`2`/`3`) Voice Fallback | Live | Simulator UI + `POST /api/voice/{call_id}/dtmf` |
| TMS Webhook ingress (`POST /api/webhooks/tms`) | Live | Deduplicates by `ndr_id`; optional `X-Webhook-Secret` |
| Quiet-hours background reminder worker | Disabled in cloud | Off by default (`ENABLE_BACKGROUND_WORKERS=false`) to preserve Neon free CU-hrs; trigger via Ops UI or `/api/eval/.../tick` |
| Full 300-sample live `--provider gemini` eval | Planned | Offline 300/300 & 60/60 verified; live bake-off & Cases A–D verified |

## AI Usage Log

- **Runtime models:** Primary `gemini-3.5-flash-lite` (`thinking_level="MINIMAL"`), fallback `gemini-3.1-flash-lite` (`thinking_level="MINIMAL"`). Chosen via a live bake-off against our hard adversarial subset (rejected `3.5-flash` due to 503s, `3.6-flash` due to 429s, and deprecated `2.5-flash` alias). Tier-1 `fast_nlu` resolves clean single-intent turns with zero LLM calls.
- **Engineering workflow:** AI coding assistants (Antigravity / Gemini) were used to accelerate repo consolidation, invariant test writing, frontend Liquid Glass UI polish, documentation, and Playwright visual verification. All architectural rules, live bake-offs, pytest runs, evals, and live Render + CloudFront TMS round-trips were verified directly against executed tool output.

## Contributing & License

See [ARCHITECTURE.md](ARCHITECTURE.md), [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), [CHANGELOG.md](CHANGELOG.md), and deeper engineering notes in [`docs/discovery.md`](docs/discovery.md) and [`docs/walkthrough.md`](docs/walkthrough.md).

Released under the [MIT License](LICENSE).

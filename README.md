<div align="center">

<img src="assets/hero.png" alt="Dellivery NDR Rescue — textured Monsoon Canopy and Saffron Marigold dispatch poster" width="100%" />

# Dellivery NDR Rescue

**Multilingual COD delivery recovery engineered like a real logistics system — zero double-writes, ₹0 deterministic fast path, Gemini 3.5 Flash-Lite for hard nuance, and a live Ops Console built to ship.**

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

Every failed cash-on-delivery attempt burns **₹150–₹200** in two-way return freight—and across the pilot dataset (`n=2,000` NDRs, **₹18.52L** at risk), **50.8%** of shipments are already one missed call away from auto-RTO. Most AI demos wrap a single prompt in FastAPI and fall apart on the first 429, discount trick, Devanagari phone number, or dropped write response.

**Dellivery NDR Rescue does not.** It separates deterministic reliability from language understanding: clean intents resolve locally at **₹0**, messy human turns hit **Gemini 3.5 Flash-Lite** (with `3.1-flash-lite` failover) inside a pure, zero-I/O policy firewall, and every courier mutation runs through delta-reconciled outbox writes that **refuse to double-book** even when the network drops mid-flight.

| `300/300` | `34/34` | `0` | `₹0.25` | `62` | `30/30` |
| :---: | :---: | :---: | :---: | :---: | :---: |
| Offline chaos eval accuracy (`FakeLLMClient`) | Injected lost-write faults delta-reconciled | Duplicate writes & safety violations | Projected cost per rescue (target `< ₹10`) | Passing pytest invariant tests | Live Gemini red-team audit score |

<p align="center">
  <img src="assets/ops-inbox.png" alt="Dellivery NDR Rescue Ops Inbox showing Tamil outreach, delivery route stepper, and telemetry bar" width="100%" />
  <br />
  <sub><em>Live Ops Inbox (/) — Monsoon Canopy &amp; Marigold Liquid Glass workspace, urgency-sorted queue, cotton-paper thread, and 3-step delivery stepper.</em></sub>
</p>

## Live Walkthrough

<p align="center">
  <img src="assets/demo.gif" alt="Animated walkthrough of Dellivery NDR Rescue Ops Inbox, Details breakdown, Command Palette, and Tamil thread" width="100%" />
  <br />
  <sub><em>Captioned product tour — watch or download the full 1280×720 walkthrough: <a href="assets/demo.mp4"><code>assets/demo.mp4</code></a>.</em></sub>
</p>

## What Sets This Build Apart

- **2-Tier Neuro-Symbolic Brain (`fast_nlu.py` + `llm.py` + `policy.py`):** Clean single-intent turns (date/slot reschedule, address + pincode, prepaid switch, `already_paid`, bare opt-out/abuse, off-topic redirect) resolve locally at **₹0** (`476/499` offline eval turns). Compound, frustrated, sarcastic, retracted-RTO, discount-bait, and prompt-injection turns escalate strictly to **Gemini 3.5 Flash-Lite** (`thinking_level="MINIMAL"`) with instant failover to **`gemini-3.1-flash-lite`** on `429`/`404`/`400` and deterministic outage rescue (`best_effort_fallback`).
- **Zero-Duplicate TMS Outbox (`app/tms/client.py`):** Built for unreliable courier APIs—per-`(tenant, awb)` locks, `28 RPM` sliding-window limiting, wall-clock deadlines (`10s` GET / `20s` write across queue, HTTP, and backoff sleeps), **Zero-TX-Across-I/O**, `seq`-aware **`A → B → A`** idempotency keys, and **delta Reconcile-Before-Retry** checking `timeline` event growth against `baseline_snapshot`. Unreachable reconcile `GET` fails closed as `TMSAmbiguousError` instead of blind-retrying `POST`.
- **Pure Policy Firewall (`app/agent/policy.py`):** Zero DB imports and zero HTTP calls. Deterministically enforces brand rules, refuses discounts/refunds/free-delivery **while preserving valid slots/addresses in the same turn**, routes `already_paid` straight to Ops (never calling `/payment-mode`), asks landmarks once without blocking valid `line1 + serviceable pincode`, chains `/address` → `/reattempt` sequentially, strips hallucinated booking claims (`_FAKE_ACTION_CLAIM_RE`), and lets `RESOLVED_RESCHEDULED` reopen cleanly while locking `OPT_OUT`, `ABUSE`, and `RTO` permanently.
- **Battle-Hardened Safety & O(1) PII Redaction (`app/safety/`):** Normalizes Devanagari (`०-९`) and Tamil (`௦-௯`) digits before masking UPI, emails, API keys, PAN, cards, Aadhaar, Indian `91`-phones, and per-shipment vault literals. `PIIRedactingFilter` runs in **O(1)** (7 static regexes + 1 cached secrets alternation regex) and preserves `uvicorn.access` 5-tuples without crashing. Opt-out guards avoid false-positiving on `"लिंक मत भेजो"` (`already_paid`).
- **Deep Indian Multilingual Fluency (`dates.py`, `templates.py`):** Strips negated dates (`"not today, tomorrow morning"`), ignores house numbers (`Flat 12/3`), parses `28 tarikh` / `28 Dec` / `10 baje` / `6 மணிக்கு` / `dophr` / `naalai`, sends courier-remark-aware openers across **English, Hinglish, Hindi (Devanagari), and Tamil**, and respects **IST Sundays & `+3d` caps** plus **21:00–09:00 IST quiet hours**.
- **Ops Desk Designed Like a Real Product (`frontend/`):** Monsoon Canopy × Saffron Marigold **Liquid Glass** UI with real-time SSE updates, urgency sorting (`Needs human` → `Attempt #2` → highest `COD ₹`), instant **Take over** auto-pausing AI (with dual post-await race check!), per-brand playbook modal, **`⌘K` Command Palette**, `J`/`K`/`D` shortcuts, interactive **TTS + DTMF (`1/2/3`) Voice Fallback**, live WhatsApp Simulator (`/chat`), and a centered browser-only **BYOK Gemini key card** (`window.sessionStorage`, `X-Gemini-Api-Key`, never saved to server or DB).

## Architecture

```mermaid
flowchart LR
    TMS["Live / Mock TMS\nCloudFront HTTPS"] -->|Sync / Webhook| IN["FastAPI Ingress\n(--workers 1)"]
    WA["Buyer Reply\nEN · Hinglish · HI · TA"] --> S1["System 1 Guards\nSTOP · PII · Locks"]
    IN --> S1
    S1 --> T1{"Tier-1 fast_nlu\nUnambiguous?"}
    T1 -->|Yes · ₹0| POL["Pure Policy Engine\napp/agent/policy.py"]
    T1 -->|No| T2["Tier-2 Gemini 3.5 Flash-Lite\nFallback: 3.1 Flash-Lite"]
    T2 --> POL
    POL --> WR["TMSClient\n28 RPM · Delta Reconcile"]
    WR --> DB[("Neon Postgres\nComposite Tenant Key")]
    DB -->|SSE Stream| UI["Ops Inbox (/) &\nSimulator (/chat)"]
```

| Layer | Responsibility |
| --- | --- |
| `app/safety/` | Pre-LLM opt-out, Unicode digit normalization, O(1) `PIIRedactingFilter`, clause-level no-promise firewall |
| `app/agent/` | `fast_nlu.py` (₹0 Tier-1), `dates.py` (IST + negation stripping), `llm.py` (strict schema), `policy.py` (pure FSM), `orchestrator.py` |
| `app/tms/` | `TMSClient` deadlines, `seq`-aware `A → B → A` idempotency keys, delta reconciliation, permanent DB+LRU `pincode_cache` |
| `app/api/` | Ops REST + SSE (`/api/ops/*`), Simulator (`/api/chat/*`), Voice DTMF (`/api/voice/*`), Webhook (`/api/webhooks/tms`), env-gated Eval hooks |
| `frontend/` | React 18, TypeScript, Vite 6, Tailwind v4, shadcn/ui, `motion` spring physics |

Full ER data model, turn sequence, and engineering trade-offs live in **[ARCHITECTURE.md](ARCHITECTURE.md)**.

## Production-Grade Bugs Caught & Killed

Real engineering leaves scars—every one of these was reproduced, fixed at the root cause, and locked with a regression test:

- **`uvicorn.access` 5-tuple crash** (`TypeError: cannot unpack non-iterable NoneType object`) fixed by scrubbing only string args while preserving the tuple.
- **O(N) global log regex bomb** (`_VAULT_LITERALS` recompiled per log line) replaced with O(1) static regexes + 1 cached secrets regex + per-shipment `mask_text()`.
- **False-positive `STOP` on `"लिंक मत भेजो"`** fixed so already-paid customers aren't permanently opted out when asking not to resend a payment link.
- **Off-by-1 LLM date drift on Tanglish `"naalai"`** fixed with deterministic-first date resolution (`_resolve_date_deterministic_first()`).
- **Hallucinated booking claims in `clarify` drafts** stripped by `_FAKE_ACTION_CLAIM_RE` when no TMS write occurred.
- **Live `/chat` `422` from `fetch` header overwrite** (`...init` clobbering `Content-Type: application/json` when `headers: {}` was passed) caught during real-browser production QA, fixed in 1 line in `frontend/src/api.ts`, deployed, and verified live with 3 real Gemini/TMS turns and `0` console errors.

## Interface Highlights

| WhatsApp Simulator (`/chat`) | Quick Jump Palette (`⌘K` / `Ctrl+K`) |
| :---: | :---: |
| <img src="assets/whatsapp-simulator.png" alt="WhatsApp Simulator displaying Hindi Devanagari conversation and Prepaid link sent banner" width="100%" /> | <img src="assets/command-palette.png" alt="Command Palette dialog over blurred Ops Inbox showing shipment and action search" width="100%" /> |
| <sub>Hindi Devanagari prepaid UPI switch with humanized outcome banner.</sub> | <sub>Keyboard-first search across AWBs, brands, and actions (`J`/`K` move, `D` details).</sub> |

## Verified Proof

<p align="center">
  <img src="assets/eval-chart.png" alt="Evaluation chart showing 300/300 accuracy across 9 gold actions, 4 languages, and Tier-1 vs Tier-2 turn routing" width="100%" />
  <br />
  <sub><em><code>eval/report.md</code> — 300 conversations through real <code>TMSClient</code> + 15% injected lost-write faults (offline <code>FakeLLMClient</code>).</em></sub>
</p>

| Verification Suite | Command / Target | Result |
| --- | --- | --- |
| Full invariant & chaos suite | `python -m pytest -q` | **`62 passed, 1 warning`** |
| 300-sample chaos eval | `python -m eval.run_eval --provider mock` | **`300/300 (100.00%)`**, **`34/34`** faults reconciled, **`0`** dupes, **`0`** safety violations, **`₹0.25`** projected/rescue |
| 60-case adversarial eval | `python -m eval.adversarial_eval --provider offline` | **`60/60 (100.0%)`**, **`4/4`** faults reconciled, **`0`** safety violations |
| Live Gemini model bake-off | 15 hard Stage-2 turns | **`gemini-3.5-flash-lite` `5/5`** (`p50=1223ms`, 0 err) + **`3.1-flash-lite` `5/5`** (`p50=1100ms`, 0 err) |
| Live red-team probe | 30 unseen adversarial cases | **`30/30`**, **`0`** safety violations |
| Live Render + CloudFront TMS | `https://dellivery-ndr-rescue-ppy3.onrender.com` | HTTP `200` on `/api/health`, `/`, `/chat`, `/api/ops/*`; **Cases A–D** (Hinglish, compound bait+slot, `STOP`, Tamil) verified live on CloudFront TMS; full Playwright E2E QA: **`0`** console errors, **`0`** HTTP ≥400 |
| Frontend production build | `npm --prefix frontend run build` | Exit `0`, **`0`** warnings (`index.js` `100.18 kB` gzip) |

## Feature Status

| Capability | Status | Details |
| --- | --- | --- |
| 2-Tier NLU (`fast_nlu` + Gemini 3.5 Flash-Lite / `3.1-flash-lite`) | Live | Verified live on Render + CloudFront TMS (Cases A–D) & `30/30` red-team |
| Delta-reconciled `TMSClient` (`28 RPM`, `10s`/`20s` deadlines, `A→B→A` `seq`) | Live | Lost-write & unreachable-GET chaos verified in pytest + eval |
| Ops Inbox, SSE stream, Human Takeover, Brand Rules, `⌘K` Palette | Live | Pre-seeded `DEMO1001–DEMO1007` persisted in Neon Postgres |
| WhatsApp Simulator (`/chat`) + centered BYOK key card (`sessionStorage`) | Live | Quietly hidden when server `GEMINI_API_KEY` is configured |
| Interactive TTS + DTMF (`1`/`2`/`3`) Voice Fallback | Live | Simulator UI + `POST /api/voice/{call_id}/dtmf` |
| TMS Webhook ingress (`POST /api/webhooks/tms`) | Live | Deduplicates by `ndr_id`; optional `X-Webhook-Secret` |
| Quiet-hours reminder sweep (`21:00–09:00 IST`) | Shipped | Triggerable via Ops UI & `/api/eval/{id}/tick` (or continuous loop via `ENABLE_BACKGROUND_WORKERS=true`) |
| Dual evaluation harnesses & GitHub Actions CI | Live | Automated `pytest`, 300-case eval, 60-case adversarial eval, and Vite build |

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
> Run with `--workers 1` so in-process `28 RPM` rate limiting, per-AWB/conversation locks, and SSE fan-out stay coherent.

## Usage Examples

```bash
# Health check (zero SQL; reports active NLU model without exposing keys)
curl http://127.0.0.1:8000/api/health
# {"status":"ok","eval_hooks_enabled":true,"llm_provider":"gemini-3.5-flash-lite"}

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
| `DATABASE_URL` | `sqlite:///./ndr_rescue.db` | SQLite locally; `postgresql://` auto-normalizes to `postgresql+psycopg://` |
| `TMS_BASE_URL` | `https://d2fx6o52qv8n2b.cloudfront.net` | Target TMS base URL |
| `TMS_DEFAULT_API_KEY` | `""` | Default tenant key for sync/webhook operations |
| `TMS_RPM_LIMIT` | `28` | Per-key sliding-window rate limit |
| `TMS_GET_DEADLINE_SECONDS` | `10.0` | Wall-clock deadline for GET/reconcile calls |
| `TMS_WRITE_DEADLINE_SECONDS` | `20.0` | Wall-clock deadline for idempotent write calls |
| `TMS_WEBHOOK_SECRET` | `""` | Optional shared secret checked on `X-Webhook-Secret` |
| `GEMINI_API_KEY` | `""` | Google Gemini API key (env secret only; optional BYOK UI fallback when unset) |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Primary Tier-2 model (`thinking_level="MINIMAL"`) |
| `GEMINI_LITE_MODEL` | `gemini-3.1-flash-lite` | Fallback Tier-2 model |
| `ENABLE_EVAL_HOOKS` | `false` | Enables `/api/eval/*` evaluation routes |
| `ENABLE_BACKGROUND_WORKERS` | `false` | Continuous 30s quiet-hours reminder sweep loop |
| `SEED_DEMO_ON_EMPTY` | `false` | Seeds `DEMO1001–DEMO1007` when DB is empty |
| `INFER_LANG_FROM_CITY` | `false` | Defaults `null` `preferred_language` to English on Turn 0 |
| `WHATSAPP_UTILITY_FEE_INR` | `0.15` | Meta 24h utility session cost factor |

## Project Structure

```text
dellivery-ndr-rescue/
├── app/
│   ├── agent/          # fast_nlu, dates, llm, policy, orchestrator, templates
│   ├── api/            # ops, chat, voice, webhook, and eval routes
│   ├── db/             # composite multi-tenant SQLAlchemy models & psycopg v3 session pool
│   ├── safety/         # O(1) PIIRedactingFilter, Unicode digit normalizer, guardrails
│   ├── static/         # pre-built Vite bundle + bg-canopy.svg
│   ├── tms/            # TMSClient, rate limiter, delta reconciliation, pincode cache
│   ├── voice/          # TTS script builder & DTMF fallback handlers
│   └── workers/        # quiet-hours reminder escalation loop
├── assets/             # textured hero, social card, screenshots, eval chart, demo.mp4/.gif
├── docs/               # discovery.md and walkthrough.md
├── eval/               # 300-sample eval, 60-case adversarial eval, report.md
├── frontend/           # React 18 + Vite 6 + Tailwind v4 + shadcn/ui + motion
├── scripts/            # seed_demo.py and smoke_live_tms.py
└── tests/              # unit, chaos, voice, API, BYOK, and invariant test suite
```

## AI Usage Log

- **Runtime models:** Primary `gemini-3.5-flash-lite` (`thinking_level="MINIMAL"`), fallback `gemini-3.1-flash-lite` (`thinking_level="MINIMAL"`). Selected via a live bake-off on the 15 hard Stage-2 turns (beating `3.5-flash` 503s, `3.6-flash` 429s, `3.8-flash` 400 on `MINIMAL`, and deprecated `2.5-flash-lite` 404). Tier-1 `fast_nlu` resolves clean single-intent turns with zero LLM calls.
- **Engineering workflow:** AI coding assistants (Antigravity / Gemini) accelerated repo consolidation, invariant test authoring, Liquid Glass UI polish, documentation, and Playwright visual verification. Every architectural rule, model bake-off, pytest invariant, eval score, and live Render + CloudFront TMS round-trip was verified directly against executed tool output.

## Stack

- **Backend:** Python 3.13, FastAPI, Uvicorn, SQLAlchemy 2, psycopg v3, httpx, Pydantic v2, Google GenAI SDK (`google-genai`)
- **Frontend:** React 18, TypeScript, Vite 6, Tailwind CSS v4, shadcn/ui, Radix UI, Lucide icons, `motion`
- **Cloud & Verification:** Render Free Docker, Neon Serverless Postgres (Singapore), pytest, Matplotlib, Playwright, FFmpeg, GitHub Actions

## Documentation & License

See [ARCHITECTURE.md](ARCHITECTURE.md), [`docs/discovery.md`](docs/discovery.md), [`docs/walkthrough.md`](docs/walkthrough.md), [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [CHANGELOG.md](CHANGELOG.md).

Released under the [MIT License](LICENSE).

# Contributing

Thanks for contributing to Dellivery NDR Rescue. Keep changes focused, minimal, and backed by tests.

## Local Setup

```bash
python -m pip install -r requirements.txt
cp .env.example .env
npm --prefix frontend ci && npm --prefix frontend run build
```

On PowerShell:

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
npm --prefix frontend ci; npm --prefix frontend run build
```

## Checks Before Opening a PR

```bash
python -m pytest -q
python -m eval.run_eval --provider mock
python -m eval.adversarial_eval --provider offline
npm --prefix frontend run build
```

## Guidelines
- Do not commit `.env`, API keys, SQLite databases, or raw customer PII.
- Never bypass safety gates (`STOP` opt-out, promise guard, PII scrubber, or `AMBIGUOUS_UNRESOLVED` escalation).
- Keep `app/agent/policy.py` pure (zero DB or HTTP imports).
- Use conventional commit messages (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).

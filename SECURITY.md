# Security Policy

## Reporting a Vulnerability

Do **not** open a public GitHub issue for security vulnerabilities, leaked credentials, or PII exposure.

Instead, report privately to the maintainer via GitHub Security Advisories on this repository (Security -> Report a vulnerability) with:
- Affected file path or endpoint
- Minimal reproduction steps (using synthetic AWBs/phones only)
- Impact summary

## Security Hygiene in This Repo
- All secrets (`GEMINI_API_KEY`, `TMS_DEFAULT_API_KEY`, `TMS_WEBHOOK_SECRET`, `DATABASE_URL`) are loaded from environment variables or gitignored `.env`.
- `PIIRedactingFilter` scrubs phones (including Devanagari/Tamil digits), UPI handles, emails, PAN, payment cards, Aadhaar numbers, and registered API keys from logs.
- All database entities are tenant-isolated by composite `(tms_api_key_hash, awb)` keys.

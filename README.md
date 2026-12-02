# Mutual Circle (v1.0.0)

Privacy-preserving mutual aid and disbursement platform built for Kenya (KES via Paystack, SMS/USSD via Africa's Talking, and Kenya ODPC compliance).

## Core Architecture
- **Privacy & Identity Isolation:** Keyed-HMAC anonymous requester tokens (`X-Token`), zero donor-to-requester foreign keys.
- **Double-Entry Integer Ledger:** Integer `pence` accounting with PostgreSQL zero-sum triggers, HMAC hash chaining (`/api/v1/ledger/head`), and snapshot anchoring (`/api/v1/ledger/anchors`).
- **Three-Role RBAC & MFA:** Strict separation across `enrolment`, `fulfilment`, and `audit` staff roles with revocable JWTs and TOTP MFA.
- **Transactional Outbox & Worker:** Atomic outbox delivery (`SKIP LOCKED`) for SMS PINs, webhooks, and 30-day ODPC retention purges.

## Quick Start
1. `cd backend && .\.venv\Scripts\Activate.ps1`
2. `alembic upgrade head`
3. `.\.venv\Scripts\python -m uvicorn mtc.main:app --host 127.0.0.1 --port 8000 --app-dir src`
4. Open `http://127.0.0.1:8000/docs` or `GET /openapi.json`.

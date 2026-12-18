# Mutual Circle Backend

Asynchronous **FastAPI + asyncpg** service behind the Mutual Circle platform. It implements the double-entry ledger, anonymous requester workflows, partner voucher settlement, Paystack and Africa's Talking integrations, and the Kenya Data Protection Act (ODPC) compliance endpoints, all under `/api/v1`.

> Part of the [Mutual Circle monorepo](../README.md). Frontend docs: [../frontend/README.md](../frontend/README.md).

---

## Contents

1. [Highlights](#highlights)
2. [Architecture](#architecture)
3. [Quickstart](#quickstart)
4. [Configuration](#configuration)
5. [Authentication model](#authentication-model)
6. [Money and ledger](#money-and-ledger)
7. [Request lifecycle and tiers](#request-lifecycle-and-tiers)
8. [Background worker](#background-worker)
9. [API surface](#api-surface)
10. [Testing](#testing)
11. [Observability](#observability)
12. [Deployment](#deployment)
13. [Production cutover checklist](#production-cutover-checklist)
14. [Operations and runbooks](#operations-and-runbooks)
15. [Project structure](#project-structure)
16. [Troubleshooting](#troubleshooting)

---

## Highlights

- **Integer money only.** Amounts are `pence` (1 KES = 100 pence); no floats touch the ledger.
- **Tamper-evident ledger.** Zero-sum triggers plus an HMAC-SHA256 hash chain, with public head and anchor endpoints.
- **Personal staff accounts.** One working role each (`enrolment`, `fulfilment`, `audit` or `finance`), with or without `admin`. Authenticator codes are required and sessions are revocable cookies. Roles are enforced in the API layer.
- **Minimal-PII requesters.** Keyed-HMAC tokens; phone numbers are stored only encrypted (Fernet) with a one-way hash for lookup, never in plaintext.
- **Transactional outbox.** SMS delivery and dispatch events are queued in the same transaction as the state change.
- **Hardened edges.** Raw-body HMAC verification of Paystack webhooks, a shared-secret check on Chui webhooks, idempotency keys on donation and pledge calls, partner nonce and skew checks, PIN lockout.
- **Uniform errors.** Every `4xx`/`5xx` returns `{ "ok": false, "reason": "...", "status": <code> }`.
- **Contract-first.** Versioned OpenAPI 3.1 in [`../docs/openapi.json`](../docs/openapi.json) (279 paths).

## Architecture

```mermaid
flowchart TB
    Client[Web · Mobile · SMS/USSD] --> MW

    subgraph API["FastAPI app (src/mtc/main.py)"]
        MW[Middleware<br/>request ID · logging · metrics · CORS] --> R[Routers /api/v1]
        R --> D[Domain modules<br/>ledger · requests_ · vouchers · auth]
    end

    D --> PG[(PostgreSQL<br/>row locks · triggers · RLS)]
    D --> OB[(outbox table)]
    OB --> W[Worker<br/>SKIP LOCKED]
    W --> AT[Africa's Talking SMS]
    W --> WH[Partner webhooks]
    R <--> PSK[Paystack]
    LK[Chui lockers] -- X-Webhook-Secret --> R
```

### Modules (`src/mtc/`)

| Module | Responsibility | Key guarantees |
| :--- | :--- | :--- |
| `main.py`, `api_v1.py` | App lifespan, middleware, router mounting, OpenAPI security schemes | Production start-up validates secrets and refuses to boot on weak or missing values |
| `config.py` | Typed settings via `pydantic-settings` (reads `.env`) | Case-insensitive env names; unknown keys ignored |
| `routes/` | HTTP endpoints by domain (requester, staff, enrolment, fulfilment, audit, payments, partner, locker, sms, ussd, privacy, ledger, stats, and more) | Pydantic v2 schemas; role-gated dependencies |
| `ledger/` | Posting engine, hash chain, reconciliation, anchors, verification | Integer arithmetic, zero-sum, append-only chain |
| `requests_/` | Swap and pool state machines, tier assignment | `reserved → collected → settled`; payment guard before settlement |
| `vouchers/` | Issue, PIN verification, redemption | bcrypt PINs with 3-strike lockout |
| `auth/`, `tokens/` | Staff sessions, TOTP, partner signing, requester HMAC tokens | Instant server-side session revocation; partner keys rotate with overlap |
| `paystack/` | Async client and payment lifecycle | Unique pending reference; webhook plus verify-API confirmation |
| `sms/`, `notifications/` | Africa's Talking client, in-app notifications | Enqueued through the outbox |
| `outbox/`, `workers/` | Transactional outbox store and consumer (`sms_delivery`, `pool_dispatched`) | `FOR UPDATE SKIP LOCKED`, exponential backoff, dead-letter |
| `admin/` | Evidence handling, OCR queue, flags, dispatch, export | MIME-validated uploads, 5 MB cap, retention expiry |
| `surveys/` | Intake questionnaires and aggregate stats | k-anonymity for funder-facing aggregates |
| `db/` | Connection pool and RLS helpers | Requester paths run in `requester_rls_scope`; everything else is in system mode |
| `rate_limit/`, `idempotency.py` | Throttling and replay-safe mutations | `Idempotency-Key` honoured on client mutations |
| `observability/` | Request correlation, JSON logs, Prometheus metrics | `X-Request-ID` sanitised or generated |
| `crypto.py`, `money.py` | Field encryption and money helpers | Fernet at rest; no float math |

## Quickstart

**Requirements:** Python 3.11+, PostgreSQL 15+ (16 used in CI and `docker-compose.yml`).

### Option A: Docker Compose (from the repo root)

```bash
cp backend/.env.example backend/.env      # fill in secrets, see Configuration
docker compose up --build
```

This starts Postgres (`:5432`), the API (`:8000`) and the outbox worker. The compose file overrides `DATABASE_URL_MAIN` to point at its own Postgres.

### Option B: Local virtualenv

```bash
docker compose up -d postgres             # or use any local / Neon Postgres

cd backend
python -m venv .venv
source .venv/bin/activate                 # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

cp .env.example .env
```

Set at minimum, in `.env`:

```dotenv
DATABASE_URL_MAIN=postgresql://mtc:mtc_local_dev_password@localhost:5432/mtc_main
```

Then migrate and run:

```bash
alembic upgrade head
uvicorn mtc.main:app --reload --host 127.0.0.1 --port 8000 --app-dir src

# in a second terminal, for SMS and webhook delivery:
python scripts/run_worker.py --interval 5
```

| URL | Purpose |
| :--- | :--- |
| `http://127.0.0.1:8000/docs` | Swagger UI |
| `http://127.0.0.1:8000/redoc` | ReDoc |
| `http://127.0.0.1:8000/openapi.json` | OpenAPI 3.1 |
| `http://127.0.0.1:8000/health` | Liveness (DB reachable) |
| `http://127.0.0.1:8000/ready` | Readiness |
| `http://127.0.0.1:8000/metrics` | Prometheus metrics |

> The backend has no `pyproject.toml`; install from `requirements.txt`.

## Configuration

All settings are environment variables (or `backend/.env`, which is gitignored). Defaults are in `src/mtc/config.py`.

### Core

| Variable | Default | Description |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `development` | `development`, `staging` or `production`. Staging and production enforce strict secret validation. |
| `LOG_LEVEL` | `info` | Application log level |
| `DATABASE_URL_MAIN` | *(empty)* | Primary Postgres URL. Use `?sslmode=require` in production. |
| `DATABASE_URL_BENCH` | *(empty)* | Reserved for a future peer-support store (unused today) |
| `DATABASE_URL_MESSAGING` | *(empty)* | Reserved for an encrypted messaging store (unused today) |

### Secrets (generate each independently)

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

| Variable | Purpose |
| :--- | :--- |
| `JWT_SECRET` | Signs staff session JWTs |
| `LEDGER_HMAC_KEY` | Keys the ledger hash chain |
| `TOKEN_HMAC_KEY_CURRENT` | Derives requester tokens from phone numbers |
| `TOKEN_HMAC_KEY_PREVIOUS` | Leave empty; only the SMS and USSD menus check it (see `../docs/auth.md`) |
| `PARTNER_HMAC_KEY` | Partner request signing |
| `CHUI_WEBHOOK_SECRET` | Verifies Chui locker webhooks |
| `AT_WEBHOOK_SECRET` | Verifies Africa's Talking calls to `/sms` and `/ussd`. Required in production. |
| `METRICS_TOKEN` | Bearer token for `GET /metrics`. Required in production. |
| `MESSAGING_ENCRYPTION_KEY` | Encrypts stored phone numbers (Fernet). Not in the startup check, but `POST /tokens` and SMS fail without it. |

### Staff accounts

Each person has their own account in the database, with a password and an authenticator. Create the first admin with `PYTHONPATH=src python -m mtc.cli create-admin`, then invite the rest from the console. See [`../docs/deploy.md`](../docs/deploy.md#staff-accounts).

| Variable | Default | Description |
| :--- | :--- | :--- |
| `CONSOLE_ORIGIN` | `http://localhost:5180` in development | The staff console's exact origin |
| `PAYOUT_SECOND_APPROVER_THRESHOLD_PENCE` | `500000` | Payouts above this need a finance or admin approver |
| `TRUSTED_PROXIES` | *(empty)* | Proxies allowed to name the visitor in `X-Forwarded-For`. Set it behind any proxy: [deploy.md](../docs/deploy.md#visitor-ip-addresses) |

The shared `STAFF_ENROL_*`, `STAFF_FULF_*` and `STAFF_AUDIT_*` logins (an ID and a bcrypt PIN hash each) work only when `ENVIRONMENT` is `development` or `test`.

### Integrations

| Variable | Default | Description |
| :--- | :--- | :--- |
| `PAYSTACK_SECRET_KEY` | *(empty)* | `sk_test_...` locally, `sk_live_...` in production. Also verifies webhook signatures. |
| `PAYSTACK_CURRENCY` | `KES` | Amounts are sent in the lowest unit, matching the `*_pence` columns |
| `PAYSTACK_CALLBACK_URL` | `http://localhost:3000/mutual-circle/donor/payment-return` | Where Paystack returns donors |
| `AT_ENVIRONMENT` | `sandbox` | `sandbox` or `production` |
| `AT_USERNAME` | `sandbox` | Africa's Talking username |
| `AT_API_KEY` | *(empty)* | Africa's Talking API key |
| `AT_SENDER_ID` | *(empty)* | Registered sender ID |

### Evidence storage (Tier 2 verification)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `EVIDENCE_STORAGE_DIR` | `uploads/evidence` | Persistent volume or object-storage mount |
| `EVIDENCE_MAX_SIZE_MB` | `5` | Per-file cap |
| `EVIDENCE_RETENTION_DAYS` | `30` | Auto-purge window (ODPC) |

> **Never commit real secrets.** Put them only in `backend/.env` or your platform's secret store.

### CORS

Allowed origins are set in `src/mtc/main.py`: local dev (`localhost`/`127.0.0.1` on ports 3000 and 5173) and the GitHub Pages origin `https://lowellowuor.github.io`. **If you deploy the frontend on a different origin, add it there**, or serve both from one domain (the Vercel setup does this).

## Authentication model

| Actor | Mechanism | Headers |
| :--- | :--- | :--- |
| **Requester** | Keyed-HMAC token from `issue_token(phone)`; phone stored only encrypted | `X-Token` (16 hex characters) |
| **Staff** | Own account: password plus an RFC 6238 authenticator code, or a one-time recovery code. Database-tracked session, ended by sign-out, suspension or an authenticator reset | `__Host-mtc_console` cookie, plus `X-CSRF-Token` and `Origin` on writes |
| **Partner** | Signed requests with replay protection | `X-Partner-Id`, `X-Key-Id`, `X-Timestamp` (max 300 s skew), `X-Nonce` (single-use), `X-Signature`. A legacy signed `X-Partner-Key` is also accepted. |
| **Paystack webhook** | HMAC-SHA512 over the raw body, constant-time compare | `X-Paystack-Signature` |
| **Chui lockers** | Shared secret, constant-time compare | `X-Webhook-Secret` |

Role responsibilities and visibility are documented in [`../docs/roles.md`](../docs/roles.md) and [`../docs/auth.md`](../docs/auth.md).

## Money and ledger

- Every posting is **double-entry** and must sum to zero, checked in code and by a deferred constraint trigger at commit.
- Appends lock the chain head (`SELECT ... FOR UPDATE`), so concurrent writers cannot fork the chain.
- Each entry carries `HMAC-SHA256(LEDGER_HMAC_KEY, previous_hash | object_hash | category | amount | settled_by)`, forming an append-only chain.
- `GET /api/v1/ledger/head` exposes the chain head; `GET /api/v1/ledger/anchors` lists published anchors.
- `scripts/publish_ledger_anchor.py` publishes an HMAC-signed snapshot to a public git repository (hourly via `.github/workflows/anchor.yml`); `scripts/verify_ledger_anchor.py` verifies it. Verification needs the shared anchor key, so it is open to the operator and named auditors rather than the general public.
- **Cash donations are architecturally unlinked** from requests: no column connects a gift to the request it funded. Pledges differ by design: fulfilment can match a pledge to a specific request.

Details: [`../docs/ledger-anchoring.md`](../docs/ledger-anchoring.md), [`../docs/payout.md`](../docs/payout.md), [`../docs/database.md`](../docs/database.md).

## Request lifecycle and tiers

| Tier | Rule (`requests_/tiers.py`) | Initial status |
| :--- | :--- | :--- |
| 1 | `swap_bundle` | `verified` |
| 2 | Pool request below KES 5,000 | `pending_evidence` → `pending_check` after photo upload |
| 3 | Pool request of KES 5,000 or more (`500_000` pence) | `pending_check` (OCR must complete before dispatch) |
| 4 | Routed by audit staff via `POST /audit/flags/{id}/route-tier4` | n/a |

Swap flow: created `verified`, then `collected`. Collection uses a bcrypt-verified PIN, and locker and voucher PINs have a **3-strike, 15-minute lockout**. Dispatch requires the request to be `verified`, and the ledger allows each object to be settled once.

See [`../docs/tiers.md`](../docs/tiers.md).

## Background worker

```bash
python scripts/run_worker.py --interval 5
```

- Drains the `outbox` table with `FOR UPDATE SKIP LOCKED`, so multiple workers are safe. Handlers: `sms_delivery` (sends SMS) and `pool_dispatched` (currently logs an acknowledgement). A topic with no handler goes straight to `dead_letter`.
- Retries with exponential backoff (30 s up to 1 hour, 5 attempts); exhausted messages move to `dead_letter`.
- Runs `run_maintenance_jobs`: deletes expired partner nonces, expired PIN lockouts, expired SMS codes and their counts, staff sessions 30 days past expiry, and evidence files past retention. Use `--once` for a single cycle.

Run it as its own process or container (the `worker` process in `fly.toml`, the `worker` line in `Procfile`, the `worker` service in `docker-compose.yml`).

## API surface

- Versioned under `/api/v1`, with backward-compatible unprefixed aliases.
- Interactive reference at `/docs`; static contract in [`../docs/openapi.json`](../docs/openapi.json).
- Integration guide for frontends and partners: [`../docs/api-guide.md`](../docs/api-guide.md).

Regenerate the contract after any API change:

```bash
python scripts/export_openapi.py ../docs/openapi.json
```

A contract test (`tests/test_api_contract.py`) guards against drift.

## Testing

```bash
cd backend
pytest -q
```

The suite (600+ tests) covers ledger invariants, concurrency, RBAC, MFA and RLS, Paystack flows, outbox behaviour, ODPC retention, schema and migration integrity, and deployment config.

Tests need a live Postgres and the secrets below. These are the same dummy values CI uses (never reuse them anywhere real):

```bash
export PYTHONPATH=src
export ENVIRONMENT=development
export DATABASE_URL_MAIN=postgresql://mtc:mtc_local_dev_password@localhost:5432/mtc_main
export JWT_SECRET=ci-dummy-jwt-secret-not-for-production-0000
export LEDGER_HMAC_KEY=ci-dummy-ledger-hmac-key-not-for-prod-0000
export TOKEN_HMAC_KEY_CURRENT=ci-dummy-token-hmac-key-not-for-prod-0000
export PARTNER_HMAC_KEY=ci-dummy-partner-hmac-key-not-for-prod-000
export CHUI_WEBHOOK_SECRET=ci-dummy-chui-webhook-secret-not-for-prod-000
export MESSAGING_ENCRYPTION_KEY=ci-dummy-messaging-key-not-for-prod-0000
```

Staff credentials for tests (`STAFF_*` IDs and bcrypt hashes) are defined in [`../.github/workflows/ci.yml`](../.github/workflows/ci.yml).

**No-database subset** (set `CI_NO_DB=1`):

```bash
pytest tests/test_secret_validation.py tests/test_paystack_client.py \
       tests/test_paystack_pay_routes.py tests/test_paystack_webhook.py -v
```

Windows helper: `run-tests.ps1`. End-to-end check on a private database: `../scripts/integration-test.sh` (Linux, macOS) or `../scripts/integration-test.ps1`.

## Observability

| Signal | Where |
| :--- | :--- |
| Structured JSON logs | stdout, with `X-Request-ID` correlation |
| Prometheus metrics | `GET /metrics`: request latency histograms, ledger and outbox gauges (including `mtc_outbox_queue_depth{status="dead_letter"}`, `mtc_active_pin_lockouts_total`) |
| Health | `GET /health` (liveness and DB), `GET /ready` (readiness) |

Suggested alerts: dead-letter depth above 0, sustained 5xx rate, ledger head not advancing, anchor job failures.

## Deployment

| Platform | Entry |
| :--- | :--- |
| **Docker** | `backend/Dockerfile`: multi-stage, Python 3.11-slim, non-root user, `/health` healthcheck; runs `alembic upgrade head` then Uvicorn |
| **Fly.io** | `../fly.toml`: region `jnb`, `app` and `worker` processes, forced HTTPS |
| **Railway** | `../railway.toml` |
| **Procfile hosts** | `web` and `worker` lines in `backend/Procfile` |
| **Vercel (serverless)** | `../api/index.py` wraps the app and strips the `/api` prefix |

Use a **persistent volume or S3/R2 mount** for `EVIDENCE_STORAGE_DIR`; container filesystems are ephemeral. Always run the API **and** the worker.

## Production cutover checklist

1. `ENVIRONMENT=production`, and `python scripts/preflight_check.py` exits `0`.
2. Distinct 64-character secrets for `JWT_SECRET`, `LEDGER_HMAC_KEY`, `TOKEN_HMAC_KEY_CURRENT`, `PARTNER_HMAC_KEY`, `CHUI_WEBHOOK_SECRET` and `MESSAGING_ENCRYPTION_KEY`; `CONSOLE_ORIGIN` set; no `STAFF_*` variables left over.
3. Live Paystack key (`sk_live_...`) and webhook URL `https://<api-host>/api/v1/paystack/webhook`.
4. Production Africa's Talking credentials (`AT_ENVIRONMENT=production`, `AT_USERNAME`, `AT_API_KEY`, `AT_SENDER_ID`).
5. PostgreSQL with `?sslmode=require` and point-in-time recovery enabled.
6. Persistent storage mounted at `EVIDENCE_STORAGE_DIR`.
7. CORS origins updated for the production frontend.
8. One-time business data created per [`../DEPLOYMENT.md`](../DEPLOYMENT.md): staff accounts (with a **second admin**), first partner and opening inventory. **There is deliberately no seed data.**
9. Verify: `GET /health` returns `{"ok": true}`, `alembic current` shows head, a staff login succeeds.

## Operations and runbooks

[`../docs/runbooks.md`](../docs/runbooks.md) covers ten runbooks, including:

- Dead-letter outbox recovery
- PIN brute-force lockouts
- Ledger hash-chain and anchor verification
- Staff TOTP device loss
- Key rotation guidance (which keys must never change)

## Project structure

```text
backend/
├── alembic/               37 revisions (000 → 036): schema, ledger triggers, RLS, outbox
├── scripts/
│   ├── export_openapi.py          Deterministic OpenAPI generator
│   ├── preflight_check.py         Production secret/config validator
│   ├── publish_ledger_anchor.py   Publish chain head externally
│   ├── verify_ledger_anchor.py    Verify a published anchor
│   └── run_worker.py              Outbox and maintenance daemon
├── src/mtc/                       Application package (see Modules)
├── tests/                         Integration, concurrency, RBAC, contract tests
├── Dockerfile · Procfile · alembic.ini · pytest.ini · requirements.txt
└── main.py                        Thin entrypoint exposing `app`
```

## Troubleshooting

| Symptom | Likely cause and fix |
| :--- | :--- |
| App exits at start-up in production | A required secret is missing or under 32 chars. Run `python scripts/preflight_check.py` for the exact key. |
| `ModuleNotFoundError: mtc` | Run from `backend/` with `--app-dir src` or `PYTHONPATH=src`. |
| Browser shows CORS errors | Add the frontend origin to `allow_origins` / `allow_origin_regex` in `src/mtc/main.py`. |
| Paystack webhook returns 401 | `PAYSTACK_SECRET_KEY` does not match the key that signed the event, or the body was modified before verification. |
| SMS never arrives | Worker not running, or AT credentials wrong. Check `outbox` for `dead_letter` rows (runbook 1). |
| Evidence disappears after redeploy | `EVIDENCE_STORAGE_DIR` is not on a persistent volume. |
| Tests fail on DB connection | Postgres not running or `DATABASE_URL_MAIN` unset; run `alembic upgrade head` first. |

---

Copyright (c) 2026 Mutual Circle. All rights reserved. See [`../LICENSE`](../LICENSE).

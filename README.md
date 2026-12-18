<div align="center">

# Mutual Circle

**Privacy-preserving, audit-grade mutual aid and targeted disbursement for Kenya.**

*R.U.T.H – The Mutual Circle · LumiereCore CLG*

[![CI](https://github.com/Lowellowuor/mutual-circle/actions/workflows/ci.yml/badge.svg)](https://github.com/Lowellowuor/mutual-circle/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-1.0.0-1F6B4A)
![License](https://img.shields.io/badge/license-proprietary-lightgrey)

[Architecture](#architecture) · [Quickstart](#quickstart) · [Backend](./backend/README.md) · [Frontend](./frontend/README.md) · [Mobile](./mobile/README.md) · [Deployment](./DEPLOYMENT.md) · [Security](./SECURITY.md) · [Roadmap](./ROADMAP.md)

</div>

---

## Overview

Mutual Circle connects people who can give with people who need help, **without ever creating a link between the two**. Donors fund a shared pool. Requesters claim food bundles or pay essential bills (utilities, school, hospital) anonymously. Every shilling is recorded in a tamper-evident public ledger, so the system can be audited without exposing anyone.

It is built for Kenyan rails and regulation:

| Concern | Approach |
| :--- | :--- |
| **Money in** | Paystack hosted checkout (M-Pesa and card), settled in **KES** |
| **Reach** | Web, SMS, USSD and WhatsApp channels, plus a Flutter mobile app, via Africa's Talking |
| **Compliance** | Designed around the **Kenya Data Protection Act (2019)** and ODPC guidance, including automatic 30-day evidence purge and privacy export and erasure endpoints |
| **Trust** | Double-entry ledger, HMAC hash chain, external anchoring, segregation of duties |

## Core guarantees

| Invariant | How it is enforced |
| :--- | :--- |
| **Minimal-PII requesters** | Requesters authenticate with keyed-HMAC tokens derived from phone numbers. Phone numbers are stored only encrypted (for SMS delivery), never in plaintext. Cash donations are never linked to a request; pledges can be matched to one by design. |
| **Double-entry, zero-sum ledger** | All amounts are integers in `pence` (1 KES = 100 pence), posted atomically and checked by a deferred zero-sum trigger at commit. |
| **Tamper-evident history** | Each posting extends an HMAC-SHA256 hash chain. Signed snapshots of the ledger are published hourly to a public repository; auditors holding the anchor key can verify them. |
| **Segregation of duties** | Every staff member has their own account with a required authenticator code and revocable sessions. Each holds one working role (`enrolment`, `fulfilment`, `audit` or `finance`), with or without `admin`. Nobody approves their own payout, and large payouts need finance or an admin. Row-Level Security policies for requester isolation are in place and being adopted. |
| **Reliable delivery** | SMS delivery and dispatch events use a transactional outbox, drained by `FOR UPDATE SKIP LOCKED` workers with backoff and a dead-letter state. |
| **Replay and forgery defence** | Raw-body HMAC verification of Paystack webhooks, `Idempotency-Key` on donation and pledge calls, nonce and timestamp-skew checks on partner calls. |

## Architecture

```mermaid
flowchart LR
    subgraph Clients
        W[Web SPA<br/>React + Vite]
        M[Mobile<br/>Flutter]
        S[SMS / USSD /<br/>WhatsApp]
    end

    subgraph Backend
        API[FastAPI API<br/>/api/v1]
        WK[Outbox Worker<br/>run_worker.py]
    end

    DB[(PostgreSQL<br/>ledger · RLS · outbox)]
    EV[(Evidence storage<br/>5 MB cap, 30-day TTL)]

    PS[Paystack]
    AT[Africa's Talking]
    LK[Chui Smart Lockers]
    AN[External ledger anchor]

    W --> API
    M --> API
    S --> AT --> API
    API --> DB
    API --> EV
    API <--> PS
    LK -- signed webhook --> API
    WK --> DB
    WK --> AT
    WK --> EV
    DB -. head hash .-> AN
```

| Process | Command | Responsibility |
| :--- | :--- | :--- |
| **API** | `uvicorn mtc.main:app` | Stateless FastAPI workers serving `/api/v1/*`, `/health`, `/ready`, `/metrics`, `/openapi.json` |
| **Worker** | `python scripts/run_worker.py` | Outbox drain (SMS and webhooks), maintenance jobs, ODPC evidence purge |
| **Database** | PostgreSQL 15+ (Neon-compatible) | 33 Alembic revisions, ledger triggers, RLS policies |
| **Frontend** | Vite static build | Role-based single-page app (requester, donor, simulators) |

## Repository layout

```text
mutual-circle/
├── backend/        FastAPI service, Alembic migrations, scripts, tests     → backend/README.md
├── frontend/       React 19 + Vite + Tailwind 4 single-page app            → frontend/README.md
├── mobile/         Flutter app for Android and iOS (demo and live modes)   → mobile/README.md
├── api/            Vercel serverless entrypoint that wraps the FastAPI app
├── docs/           API guide, OpenAPI spec, roles, tiers, runbooks, anchoring
├── scripts/        Integration test helper (PowerShell)
├── .github/        CI pipeline and scheduled ledger anchoring workflow
├── docker-compose.yml   Local Postgres + API + worker
├── fly.toml · railway.toml · vercel.json   Deployment configs
└── DEPLOYMENT.md · SECURITY.md · ROADMAP.md · CONTRIBUTING.md
```

## Quickstart

**Prerequisites:** Python 3.11+, Node.js 20+, and Docker (or any PostgreSQL 15+).

### 1. Backend

```bash
# Start Postgres (and optionally the whole stack)
docker compose up -d postgres

cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

cp .env.example .env
# Set DATABASE_URL_MAIN (see backend/README.md), then generate secrets:
python -c "import secrets; print(secrets.token_hex(32))"   # run once per key

alembic upgrade head
uvicorn mtc.main:app --reload --host 127.0.0.1 --port 8000 --app-dir src
```

API docs: <http://127.0.0.1:8000/docs> · ReDoc: <http://127.0.0.1:8000/redoc>

### 2. Frontend

```bash
cd frontend
npm install --legacy-peer-deps
npm run dev            # http://localhost:3000/mutual-circle/
```

By default the frontend calls `http://127.0.0.1:8000`. Override with `VITE_API_URL` (see [frontend/README.md](./frontend/README.md)).

### 3. Everything in Docker

```bash
cp backend/.env.example backend/.env    # fill in secrets
docker compose up --build               # Postgres :5432, API :8000, worker
```

## Apps and surfaces

| Surface | Audience | Where |
| :--- | :--- | :--- |
| Landing page | Public | `/` |
| Requester app | Beneficiaries | `/app` or `/requester` |
| Donor portal | Donors | `/donor` |
| Staff console | Enrolment, fulfilment, audit, finance staff and admins | `console/`, its own site |
| SMS, USSD, WhatsApp simulators | Demos and QA | `/sms`, `/ussd`, `/whatsapp` |
| Public ledger and architecture view | Anyone | `/architecture`, `GET /api/v1/ledger/head` |
| Mobile app | Requesters and donors | `mobile/` |

(Frontend routes are relative to the base path `/mutual-circle/` unless deployed on Vercel.)

## Verification tiers

Requests are risk-tiered before money or goods move (source of truth: `backend/src/mtc/requests_/tiers.py`):

| Tier | Trigger | Status on creation | Control |
| :--- | :--- | :--- | :--- |
| 1 | Food bundle swap | `verified` | Self-declared, rate-limited, sampled audit |
| 2 | Pool request under KES 5,000 | `pending_evidence` | Photo evidence reviewed by staff |
| 3 | Pool request of KES 5,000 or more | `pending_check` | OCR check in the audit queue before dispatch |
| 4 | Set manually by audit staff | n/a | Anomaly routing |

See [`docs/tiers.md`](./docs/tiers.md) and [`docs/roles.md`](./docs/roles.md) for the full flows.

## Testing and quality gates

CI (`.github/workflows/ci.yml`) runs on every push and pull request to `main`:

- **Frontend:** `tsc --noEmit` and a production build on Node 20.
- **Backend:** Alembic migrations against a fresh PostgreSQL 16, a no-database suite (secret validation and mocked Paystack), then the full suite of 250+ integration, concurrency and RBAC tests.

A separate scheduled workflow (`anchor.yml`) publishes a signed ledger snapshot every hour.

## Deployment

| Target | Config | Notes |
| :--- | :--- | :--- |
| **Fly.io** (API and worker) | `fly.toml` | Region `jnb`; runs migrations on boot; `app` and `worker` processes |
| **Railway** (API) | `railway.toml` | Dockerfile build with `/health` check |
| **Vercel** (SPA, plus optional API) | `vercel.json`, `api/index.py` | Set `VITE_API_URL=/api` when the API is served from the same project, plus `VITE_CONSOLE_URL` and `VITE_DEMO_MODE=false` |
| **GitHub Pages** (SPA) | `npm run deploy` in `frontend/` | Set `VITE_API_URL`, `VITE_CONSOLE_URL` and `VITE_DEMO_MODE=false` at build time |

After the first deploy, follow [`DEPLOYMENT.md`](./DEPLOYMENT.md) for the one-time manual setup (staff credentials, first partner, opening inventory). Production start-up fails fast if any required secret is missing or shorter than 32 characters. Run `python backend/scripts/preflight_check.py` before every cutover.

## Documentation

| Document | Contents |
| :--- | :--- |
| [`backend/README.md`](./backend/README.md) | Backend architecture, configuration, operations |
| [`frontend/README.md`](./frontend/README.md) | Frontend architecture, routes, configuration, deployment |
| [`docs/README.md`](./docs/README.md) | Index of all documentation |
| [`docs/api-guide.md`](./docs/api-guide.md) | Authentication and integration guide for frontends and partners |
| [`docs/openapi.json`](./docs/openapi.json) | Versioned OpenAPI 3.1 spec (279 paths) |
| [`docs/roles.md`](./docs/roles.md) | The six roles and what each can see and do |
| [`docs/database.md`](./docs/database.md) | Tables, migrations, double-entry accounts, Row-Level Security |
| [`docs/ledger-anchoring.md`](./docs/ledger-anchoring.md) | Hash chain, signed anchors and verification |
| [`docs/runbooks.md`](./docs/runbooks.md) | Incident response, key rotation, recovery |
| [`SECURITY.md`](./SECURITY.md) | Security policy and threat model |
| [`ROADMAP.md`](./ROADMAP.md) | Shipped work and what is next |

## Contributing

Please read [`CONTRIBUTING.md`](./CONTRIBUTING.md) first. In short: branch from `main`, keep CI green, regenerate `docs/openapi.json` when you change the API (`python backend/scripts/export_openapi.py docs/openapi.json`), and **never** commit secrets or real personal data.

## Security

Report vulnerabilities privately as described in [`SECURITY.md`](./SECURITY.md). Do not open public issues for security problems.

## License

Copyright (c) 2026 Mutual Circle. All rights reserved. This software is provided as a prototype for evaluation and pilot deployment; redistribution, modification, or production use requires written permission from the copyright holder. See [`LICENSE`](./LICENSE).

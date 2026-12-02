# Mutual Circle Backend (v1.0.0)

FastAPI + PostgreSQL (`asyncpg`) backend serving `/api/v1` (with legacy unprefixed aliases).

## Package Structure (`src/mtc/`)
- `api_v1.py`: Versioned `/api/v1` mount, uniform `{ok, reason, status}` error envelope, and OpenAPI 3.1 security schemes.
- `routes/`: Domain routers (`requester`, `staff`, `enrolment`, `fulfilment`, `audit`, `payments`, `partner`, `locker`, `sms`, `ussd`, `privacy`, `ledger_public`, `ledger_anchors`, `stats`).
- `ledger/`: Double-entry integer accounting, hash-chain verification, and snapshot anchoring.
- `auth/` & `tokens/`: Staff JWT + TOTP MFA, requester HMAC token derivation, and rotating partner HMAC verification.
- `workers/`: Background outbox processor (`scripts/run_worker.py`) and ODPC retention jobs.
- `observability/`: `X-Request-ID` correlation, structured JSON logs, and Prometheus `/metrics`.

## Commands (from `backend/`)
- Migrate: `alembic upgrade head`
- Test (255 tests): `pytest -q`
- Preflight check: `python scripts/preflight_check.py`
- Export OpenAPI: `python scripts/export_openapi.py ../docs/openapi.json`
- Start server: `.\.venv\Scripts\python -m uvicorn mtc.main:app --host 0.0.0.0 --port 8000 --app-dir src`
- Start worker: `python scripts/run_worker.py`

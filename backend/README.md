# Mutual Circle Backend (`v1.0.0`)

Asynchronous FastAPI + `asyncpg` service implementing the `/api/v1` financial ledger, anonymous requester workflows, partner voucher settlement, and Kenya ODPC compliance endpoints.

---

## 1. Module Architecture (`src/mtc/`)

| Module | Responsibility | Key Guarantees |
| :--- | :--- | :--- |
| `main.py` & `api_v1.py` | Application lifespan, middleware stack, `/api/v1` router mount, and OpenAPI 3.1 security definitions. | Uniform `{ok, reason, status}` error envelope across all `4xx`/`5xx` handlers; strict secret validation on production startup. |
| `routes/` | Domain HTTP endpoints (`requester`, `staff`, `enrolment`, `fulfilment`, `audit`, `payments`, `partner`, `locker`, `sms`, `ussd`, `privacy`, `ledger_public`, `ledger_anchors`, `stats`). | Strict Pydantic v2 input schemas; role-gated dependencies; raw-body HMAC verification for Paystack and Chui locker webhooks. |
| `ledger/` | Double-entry posting engine, hash-chain calculation, and public head/anchor inspection. | Integer `pence` arithmetic only; zero-sum balance enforcement; append-only HMAC chain. |
| `requests_/` | Swap and pool lifecycle state machines (`reserved` -> `collected` -> `settled`). | Bcrypt locker PIN verification with 3-strike lockout protection; pre-payment settlement guard (`payment_status == 'paid'`). |
| `auth/` & `tokens/` | Staff JWT session lifecycle, TOTP MFA enrollment/verification, requester HMAC derivation, and partner key rotation. | Immediate server-side JWT revocation on logout; dual-key grace period (`CURRENT` / `PREVIOUS`) for zero-downtime key rotation. |
| `workers/` | Transactional outbox consumer and scheduled maintenance tasks. | `FOR UPDATE SKIP LOCKED` concurrency safety; exponential backoff retries; automated 30-day ODPC evidence purge. |
| `observability/` | Request correlation, structured JSON logging, and Prometheus instrumentation. | Sanitizes/generates `X-Request-ID` headers; exports latency histograms and ledger/outbox gauges on `/metrics`. |

---

## 2. Authentication & Security Boundaries

- **Requester (`RequesterTokenAuth`):** `X-Token` header carrying a 64-hex keyed-HMAC token issued via `issue_token(phone)`. Never exposes raw MSISDNs in logs or API responses.
- **Staff (`StaffBearerAuth`):** `Authorization: Bearer <jwt>` issued by `POST /api/v1/staff/login` (PIN + RFC 6238 TOTP MFA). Sessions are tracked in PostgreSQL and invalidated immediately on `POST /api/v1/staff/logout`.
- **Partner (`PartnerHmacAuth`):** `X-Partner-Id`, `X-Partner-Key-Id`, `X-Timestamp` (max 300s skew), `X-Nonce` (single-use replay cache), and `X-Partner-Signature` over canonical request bytes.
- **Webhooks:** Paystack (`X-Paystack-Signature` HMAC-SHA512) and Chui Smart Lockers (`X-Chui-Signature` HMAC-SHA256) validate raw request bodies before deserialization.

---

## 3. Operational & Verification Commands

Execute all commands from `backend/`:

```powershell
# Database migrations
alembic upgrade head
alembic current

# Verification & contract export
pytest -q                                              # Full 255-test regression & invariant suite
python scripts/preflight_check.py                      # Validate production env vars, secrets & DB SSL
python scripts/export_openapi.py ../docs/openapi.json  # Regenerate deterministic OpenAPI 3.1 spec

# Runtime processes
.\.venv\Scripts\python -m uvicorn mtc.main:app --host 0.0.0.0 --port 8000 --app-dir src
python scripts/run_worker.py
```

---

## 4. Production Cutover Checklist

1. **Environment:** Set `ENVIRONMENT=production` and confirm `python scripts/preflight_check.py` exits `0`.
2. **Secrets:** Provision distinct 64-character random secrets for `JWT_SECRET`, `LEDGER_HMAC_KEY`, `TOKEN_HMAC_KEY_CURRENT`, `PARTNER_HMAC_KEY`, and `CHUI_WEBHOOK_SECRET`, plus bcrypt hashes for `enrolment`, `fulfilment`, and `audit` staff accounts.
3. **Rails:** Configure live `PAYSTACK_SECRET_KEY` (`sk_live_...`), live Paystack webhook URL (`/api/v1/paystack/webhook`), and production Africa's Talking credentials (`AT_ENVIRONMENT=production`, `AT_USERNAME`, `AT_API_KEY`, `AT_SENDER_ID`).
4. **Persistence & Backups:** Enable Point-in-Time Recovery (PITR) on PostgreSQL (`?sslmode=require`) and mount persistent storage at `EVIDENCE_STORAGE_DIR`.
5. **Incident Procedures:** Follow `../docs/runbooks.md` for key rotation, outbox backlog recovery, and ledger anchor verification.

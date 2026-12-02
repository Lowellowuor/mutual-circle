# Mutual Circle (`v1.0.0`)

Privacy-preserving, audit-grade mutual aid and targeted disbursement engine built for Kenyan financial rails (**KES** via Paystack M-Pesa/Card collections, **SMS/USSD** via Africa's Talking) and engineered for **Kenya ODPC Data Protection Act (2019)** compliance.

---

## 1. System Design & Security Invariants

Mutual Circle eliminates direct financial and relational links between donors and recipients while maintaining cryptographic proof of every shilling settled:

| Invariant | Enforcement Mechanism | Verification Surface |
| :--- | :--- | :--- |
| **Zero-PII Requester Isolation** | Requesters authenticate via keyed-HMAC tokens (`TOKEN_HMAC_KEY_CURRENT`) derived from normalized MSISDNs. Raw phone numbers are never stored in relational tables, and zero foreign keys exist between donors and requesters. | `mtc/tokens/hmac.py`, `GET /api/v1/privacy/export` |
| **Double-Entry Zero-Sum Ledger** | All monetary state transitions execute in integer `pence` (1 KES = 100 pence) inside serializable PostgreSQL transactions guarded by `BEFORE INSERT` zero-sum balance triggers. | `mtc/ledger/`, `alembic/versions/` |
| **Tamper-Evident Hash Chaining** | Each ledger posting appends an HMAC-SHA256 digest linking the previous head hash to the current entry, periodically published to external immutable anchors. | `GET /api/v1/ledger/head`, `.github/workflows/anchor.yml` |
| **Three-Role Segregation of Duties** | Staff operations are partitioned across mutually exclusive `enrolment`, `fulfilment`, and `audit` roles backed by DB-revocable JWT sessions, RFC 6238 TOTP MFA, and PostgreSQL Row-Level Security (RLS). | `mtc/auth/`, `mtc/routes/{enrolment,fulfilment,audit}.py` |
| **Transactional Outbox Delivery** | Outbound SMS PINs (Africa's Talking) and partner webhooks enqueue atomically inside the state-transition DB transaction and drain via `FOR UPDATE SKIP LOCKED` workers. | `mtc/workers/`, `scripts/run_worker.py` |
| **Idempotent Mutation & Replay Defense** | Payment webhooks verify raw-body HMAC signatures (`X-Paystack-Signature`, `X-Chui-Signature`) with constant-time comparison; client mutations honor `Idempotency-Key` headers; partner vouchers enforce nonces and timestamp skew windows. | `mtc/routes/payments.py`, `mtc/vouchers/` |

---

## 2. Production Topology

1. **API Ingress (`uvicorn mtc.main:app`):** Stateless FastAPI workers serving `/api/v1/*` (plus backward-compatible unprefixed aliases), `/health`, `/ready`, `/metrics` (Prometheus), and `/openapi.json`.
2. **Background Worker (`python scripts/run_worker.py`):** Dedicated process polling the transactional outbox for SMS/webhook retries and executing scheduled ODPC 30-day evidence file purges.
3. **Primary Data Store (PostgreSQL 15+ / Neon):** Enforces schema constraints across 32 deterministic Alembic migrations, double-entry ledger triggers, and role-scoped RLS policies.
4. **Evidence Object Storage (`EVIDENCE_STORAGE_DIR`):** Persistent volume or S3/Cloudflare R2 mount storing Tier-2 verification attachments (5 MB cap, MIME-validated) subject to automated retention expiry.

---

## 3. Repository Structure

```text
mutual-circle/
├── backend/
│   ├── alembic/                  # 32 sequential PostgreSQL schema & trigger migrations
│   ├── scripts/
│   │   ├── export_openapi.py     # Deterministic OpenAPI 3.1 contract generator
│   │   ├── preflight_check.py    # Pre-boot production secret & config validator
│   │   ├── publish_ledger_anchor.py # External ledger head hash publisher
│   │   └── run_worker.py         # Transactional outbox & ODPC retention daemon
│   ├── src/mtc/                  # Core application package (see backend/README.md)
│   └── tests/                    # 255 automated integration, concurrency & RBAC tests
├── docs/
│   ├── api-guide.md              # Frontend & partner authentication / SDK guide
│   ├── openapi.json              # Versioned OpenAPI 3.1 specification (179 paths)
│   └── runbooks.md               # Incident response, key rotation & recovery runbooks
└── .github/workflows/            # CI regression gate & scheduled ledger anchoring
```

---

## 4. Local Development Quickstart

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# Apply all 32 PostgreSQL migrations
alembic upgrade head

# Run the full 255-test verification suite
pytest -q

# Start the API server
.\.venv\Scripts\python -m uvicorn mtc.main:app --host 127.0.0.1 --port 8000 --app-dir src
```

- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **ReDoc Reference:** `http://127.0.0.1:8000/redoc`
- **OpenAPI 3.1 JSON:** `http://127.0.0.1:8000/openapi.json`

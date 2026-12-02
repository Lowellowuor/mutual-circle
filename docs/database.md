# Database

PostgreSQL 15+ (CI and Docker Compose use 16; Neon is supported). One database, `mtc_main`, with schema managed by Alembic (`backend/alembic/versions/`). The connection pool uses `statement_cache_size=0` so it works behind PgBouncer, and SSL is required for non-local hosts.

## Migrations

The chain is linear, `000_baseline` to `032_staff_mfa_and_rls` (33 revisions).

| Revision | Purpose |
| :--- | :--- |
| 000 `baseline` | All 21 application tables at their post-005 shape |
| 001 `ledger` | `ledger_entries`: append-only hash chain |
| 002 `collected_status` | Add `collected` to the request status check |
| 003 `idempotency_keys` | Idempotency key store |
| 004 `pledge_request_link` | `requests.pledge_id` |
| 005 `notification_read_at` | `notifications.read_at` |
| 006, 008 | M-PESA payment fields and `mpesa_transactions` (historical) |
| 007 `voucher_lockout` | Voucher failed-attempt and lockout fields |
| 009 `sms_sessions` | Stateful SMS menu sessions |
| 010 `requests_pin_last4` | Locker webhook lookup |
| 011 `pledges_payment_status` | Separate payment status from match status |
| 012 `donations_status_fix` | `donor_contributions.status` defaults to `unpaid` |
| 013 `donor_auth_tables` | Captures `donor_otp_challenges` and `donor_sessions` (not used by current routes) |
| 014, 017, 018, 024 | Intake surveys: context, standalone surveys, token hash, urgency and duration |
| 015, 020 | Partner types and institutional payments, unique per request |
| 016 `encrypt_mpesa_phone` | Encrypt stored M-PESA phone |
| 019 `requesters_table` | `requesters`: encrypted phone and phone hash |
| 021, 022 | Photo-evidence columns and the full status constraint |
| 023 `paystack_payments` | One row per Paystack checkout attempt |
| 025 `ledger_accounts_postings` | Double-entry accounts and postings, deferred balance trigger |
| 026 `ledger_revenue_framing` | Accounts become `CASH`, `DONATIONS_IN`, `FULFILMENTS_OUT` |
| 027, 028 | Allow `donation` and `pledge` ledger categories |
| 029 `ledger_anchors` | Signed anchors |
| 030 `partner_auth_hardening` | `partner_keys`, `partner_nonces`, `pin_lockouts` |
| 031 `outbox_and_jobs` | `outbox` and `job_runs` |
| 032 `staff_mfa_and_rls` | `staff_mfa`, `staff_sessions.mfa_verified`, RLS policies |

Early migrations (001 to 005) are written to be idempotent (`IF NOT EXISTS` and early returns), so they are harmless on a database already created by 000.

## Tables by area

| Area | Tables |
| :--- | :--- |
| Requesters and requests | `requesters`, `requests`, `household_declarations`, `match_interests`, `notifications`, `sms_sessions`, `rate_counters` |
| Vouchers and partners | `vouchers`, `voucher_redemptions`, `partners`, `partner_keys`, `partner_nonces`, `partner_confirmations`, `statements`, `pin_lockouts` |
| Institutions | `institutions`, `institutional_payments`, `locker_stock`, `depot_state` |
| Donors and payments | `donor_contributions`, `donor_profiles`, `pledges`, `paystack_payments`, `mpesa_transactions` (legacy), `donor_otp_challenges`, `donor_sessions` (unused) |
| Ledger | `ledger_entries`, `ledger_postings`, `ledger_accounts`, `ledger_anchors` |
| Staff and audit | `staff_sessions`, `staff_mfa`, `audit_log`, `risk_flags`, `dedup_items` |
| Platform | `idempotency_keys`, `outbox`, `job_runs`, `campaigns`, `opportunities`, `helplines`, `intake_surveys` |

## Applying migrations

```bash
cd backend
alembic upgrade head       # fresh database: creates everything
alembic current            # shows the revision recorded in the database
alembic heads              # shows the head in the code; the two should match
```

- On a fresh database, one `alembic upgrade head` creates the entire schema.
- **Never stamp an existing database backwards.** It resets the version tracker, and the next upgrade tries to recreate objects that already exist (for example `ledger_entries`) and fails. Use `alembic current` to inspect state; it reads the database, not the files.
- Always take a `pg_dump` before changing a live database.
- Migration 026 refuses to run if `ledger_postings` already contains rows.
- A test (`tests/test_schema.py`) guards schema and migration integrity in CI.

## Ledger integrity in the database

- `ledger_entries.object_hash` is unique, so an object can be settled once.
- `ledger_postings.amount_pence` is non-zero, and a deferred constraint trigger verifies each entry's postings sum to zero at commit.
- `ledger_postings.entry_id` references `ledger_entries` with `ON DELETE RESTRICT`.

## Row-Level Security

Migration 032 enables and forces RLS on `requests`, `notifications`, `vouchers`, `staff_sessions` and `partner_keys`, and creates a non-login role `mtc_rls_scoped`.

| Policy | Applies when | Effect |
| :--- | :--- | :--- |
| `<table>_system_bypass` | `app.rls_mode` is unset or `system` | Full access (normal application path) |
| `requests_requester_isolation`, `notifications_requester_isolation` | `app.rls_mode = 'requester'` | Only rows whose `token_hash` equals `app.token_hash` |
| `vouchers_requester_isolation` | `app.rls_mode = 'requester'` | `SELECT` only on vouchers of the caller's own requests |

`mtc.db.rls.requester_rls_scope(conn, token_hash)` switches to the scoped role (`SET LOCAL ROLE`) and sets those variables for the length of a transaction. **Today it is exercised by tests (`tests/test_mfa_and_rls.py`) but not yet used by request handlers.** In normal operation the application connects in system mode and enforces ownership with `WHERE token_hash = ...`. Wrapping requester routes in `requester_rls_scope` turns RLS into a second line of defence.

## Retention and erasure (ODPC)

- **Evidence photos:** the worker deletes files older than `EVIDENCE_RETENTION_DAYS` (default 30).
- **Housekeeping:** the worker also deletes expired partner nonces, expired PIN lockouts, and staff sessions more than 30 days past expiry, and records each run in `job_runs`.
- **Erasure (`POST /privacy/erase`):** deletes the requester's notifications, household declaration and match interests, and anonymises their requests (`token_hash` becomes `REDACTED`; raw object ID, evidence path and PIN are removed from metadata). It is refused with `409` while a request is `verified` or `submitted_to_partner`. Ledger entries are immutable and are kept.
- **Export (`GET /privacy/export`):** returns the requester's household, requests, notifications and vouchers.

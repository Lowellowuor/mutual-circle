# Database

PostgreSQL 15+ (CI and Docker Compose use 16; Neon is supported). One database, `mtc_main`, with schema managed by Alembic (`backend/alembic/versions/`). The connection pool uses `statement_cache_size=0` so it works behind PgBouncer, and SSL is required for non-local hosts.

## Migrations

The chain is linear, `000_baseline` to `036_rls_empty_mode_is_system` (37 revisions).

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
| 013 `donor_auth_tables` | Captures `donor_otp_challenges` and `donor_sessions` (used by donor sign-in since 045) |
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
| 033 `auth_otp_channel_lockdown` | `token_otp_challenges` |
| 034 `audit_log_immutability` | Append-only trigger on `audit_log` |
| 035 `paystack_expert_ops` | Transfer columns, `paystack_webhook_events`, fee account |
| 036 `rls_empty_mode_is_system` | System RLS policies treat an empty `app.rls_mode` as unset |
| 045 `donor_web_sessions` | `donor_profiles.phone_hash`, `donor_sessions.token_hash` for donor SMS sign-in |
| 046 `staff_accounts` | `staff_accounts`, `staff_invites`, cookie sessions in `staff_sessions`, `payout_approvals.method` and `approver_role` |
| 047 `staff_recovery_codes` | `staff_recovery_codes` (hashes only) |
| 048 `transfer_reversed_status` | Allows `institutional_payments.status = 'reversed'` |
| 049 `approval_recipient` | `payout_approvals.recipient_details`, `cancelled_at`, `cancel_reason`; triggers on `requests` and `institutions` that cancel an approval when the payout changes; `institutional_payments.transfer_unresolved_since`. **Cancels approvals not yet paid**, because they name no recipient |
| 050 `phone_code_limits` | `phone_code_limits`: SMS code counts and lockouts for each phone, by keyed hash |

Early migrations (001 to 005) are written to be idempotent (`IF NOT EXISTS` and early returns), so they are harmless on a database already created by 000.

## Tables by area

| Area | Tables |
| :--- | :--- |
| Requesters and requests | `requesters`, `requests`, `household_declarations`, `match_interests`, `notifications`, `sms_sessions`, `rate_counters` |
| Vouchers and partners | `vouchers`, `voucher_redemptions`, `partners`, `partner_keys`, `partner_nonces`, `partner_confirmations`, `statements`, `pin_lockouts` |
| Institutions | `institutions`, `institutional_payments`, `payout_approvals`, `locker_stock`, `depot_state` |
| Donors and payments | `donor_contributions`, `donor_profiles`, `pledges`, `paystack_payments`, `mpesa_transactions` (legacy), `donor_otp_challenges`, `donor_sessions` |
| SMS sign-in | `token_otp_challenges`, `phone_code_limits` |
| Ledger | `ledger_entries`, `ledger_postings`, `ledger_accounts`, `ledger_anchors` |
| Staff and audit | `staff_accounts`, `staff_invites`, `staff_recovery_codes`, `staff_sessions`, `staff_mfa`, `audit_log`, `risk_flags`, `dedup_items` |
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

Migration 032 enables and forces RLS on `requests`, `notifications`, `vouchers`, `staff_sessions` and `partner_keys`. Migrations 046 and 047 do the same for `staff_accounts`, `staff_invites` and `staff_recovery_codes`, which only system mode can reach. Migration 032 also creates a non-login role `mtc_rls_scoped` if the database user is allowed to; the role is optional (see [deploy.md](./deploy.md#database-roles)).

| Policy | Applies when | Effect |
| :--- | :--- | :--- |
| `<table>_system_bypass` | `app.rls_mode` is unset, empty or `system` | Full access: staff, worker, webhook and maintenance paths |
| `requests_requester_isolation`, `notifications_requester_isolation` | `app.rls_mode = 'requester'` | Only rows whose `token_hash` equals `app.token_hash` |
| `vouchers_requester_isolation` | `app.rls_mode = 'requester'` | `SELECT` only on vouchers of the caller's own requests |

The helpers in `mtc.db.rls` set these variables for one transaction only, so nothing leaks between pooled connections:

- `requester_rls_scope(conn, token_hash)`: used by every requester path (web, and the SMS and USSD menus) for its queries on these tables. It also switches to `mtc_rls_scoped` when that role is available. The `WHERE token_hash = ...` filters remain, so RLS is a second line of defence.
- `system_rls_scope(conn)`: explicit system mode for the few steps of a requester flow that must cross requesters: the per-bill cooldown, telling 403 from 404, and anonymising requests during erasure.

**New requester code must use `requester_rls_scope`.** A connection with no scope is in system mode. Do not make HTTP calls inside a scope, and query only the five tables above in a requester scope.

**Why empty counts as unset.** After `set_config(..., true)` the variable returns to an empty string, not `NULL`, when the transaction ends, and stays that way for the session. The original 032 policies only accepted `NULL`, so one requester transaction blocked all later system queries on that connection. Migration 036 fixes the policies.

**Superusers and `BYPASSRLS` roles skip RLS**, so test as a normal user. `tests/test_rls_isolation.py` covers isolation.

## Retention and erasure (ODPC)

- **Evidence photos:** the worker deletes files older than `EVIDENCE_RETENTION_DAYS` (default 30).
- **Housekeeping:** the worker also deletes expired partner nonces, expired PIN lockouts, expired SMS codes and their counts, and staff sessions more than 30 days past expiry, and records each run in `job_runs`.
- **Erasure (`POST /privacy/erase`):** deletes the requester's notifications, household declaration and match interests, and anonymises their requests (`token_hash` becomes `REDACTED`; raw object ID, evidence path and PIN are removed from metadata). It is refused with `409` while a request is `verified` or `submitted_to_partner`. Ledger entries are immutable and are kept.
- **Export (`GET /privacy/export`):** returns the requester's household, requests, notifications and vouchers.

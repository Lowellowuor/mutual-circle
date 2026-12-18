# Operational Runbooks

Incident response and routine operations. SQL runs against `mtc_main`; take a backup before any manual write. Every table and column named here exists in `backend/alembic/versions/`.

| # | Runbook | Trigger |
| :--- | :--- | :--- |
| 1 | [Dead-letter outbox](#1-dead-letter-outbox) | `mtc_outbox_queue_depth{status="dead_letter"} > 0` |
| 2 | [PIN lockouts](#2-pin-lockouts) | `mtc_active_pin_lockouts_total` rising, or a user reports being locked out |
| 3 | [Ledger and anchor verification](#3-ledger-and-anchor-verification) | Routine, or `chain_ok` is false |
| 4 | [Staff device loss (TOTP)](#4-staff-device-loss-totp) | A staff member loses their authenticator |
| 5 | [Paystack payment problems](#5-paystack-payment-problems) | Stuck `pending` payments, or a `PAYSTACK_DOUBLE_PAYMENT` log line |
| 6 | [Key rotation](#6-key-rotation) | Scheduled, or a secret is suspected compromised |
| 7 | [Evidence storage](#7-evidence-storage) | Missing photos, or disk pressure |
| 8 | [Revoke staff sessions](#8-revoke-staff-sessions) | Suspected account compromise |
| 9 | [Worker down](#9-worker-down) | SMS not arriving, `pending` outbox growing |
| 10 | [Backup and restore](#10-backup-and-restore) | Routine, or data loss |

## 1. Dead-letter outbox

**Background.** The worker retries a failing message with backoff (30 s, 60 s, 120 s, 240 s, capped at 1 hour) up to `max_attempts` (default 5), then marks it `dead_letter`. A message whose `topic` has no registered handler goes to `dead_letter` immediately. Registered topics today: `sms_delivery` and `pool_dispatched`.

**Inspect:**

```sql
SELECT id, idempotency_key, topic, attempts, last_error, created_at
FROM outbox WHERE status = 'dead_letter' ORDER BY id DESC LIMIT 25;
```

**Decide from `last_error`:**

- `SMS provider rejected: ...`: check `AT_API_KEY`, `AT_USERNAME`, `AT_SENDER_ID`, `AT_ENVIRONMENT` and your Africa's Talking balance.
- `No handler registered for topic ...`: a code path enqueues a topic the worker cannot handle. Deploy the handler; do not requeue until then.

**Requeue SMS** once credentials or connectivity are fixed. Idempotency keys and the `notifications.status = 'sent'` check prevent duplicate sends:

```sql
UPDATE outbox
SET status = 'pending', attempts = 0, next_attempt_at = now(), last_error = NULL
WHERE status = 'dead_letter' AND topic = 'sms_delivery';
```

## 2. PIN lockouts

Locker and voucher PINs lock after **3 failed attempts for 15 minutes**. Locks expire by themselves, and the worker purges expired rows.

**Locker lockouts** (`pin_lockouts`; the scope key for a partner locker is `locker:<partner_id>:<locker_id>`):

```sql
SELECT scope_key, failed_attempts, locked_until, updated_at
FROM pin_lockouts WHERE locked_until > now();
```

**Voucher lockouts** (per voucher):

```sql
SELECT id, partner_name, pin_last4, locked_until
FROM vouchers WHERE locked_until > now();
```

Many lockouts at once on one scope suggest guessing; check the access logs before clearing. Clear only after verifying the person out of band:

```sql
DELETE FROM pin_lockouts WHERE scope_key = 'locker:<partner_id>:<locker_id>';
UPDATE vouchers SET locked_until = NULL, failed_attempts = 0 WHERE id = '<voucher_id>';
```

**SMS sign-in lockouts** (requesters and donors). Five wrong codes lock a phone for 15 minutes; it also gets at most 5 codes an hour and 10 a day. Waiting is usually enough. To find or clear one phone, work out its keyed hash on the server, with the app's environment. This asks for the number, so it stays out of your shell history:

```bash
cd backend && PYTHONPATH=src python -c 'from mtc.auth.phone_codes import kenyan_mobile; from mtc.crypto import hash_phone; print(hash_phone(kenyan_mobile(input("Phone: "))))'
```

```sql
SELECT sent_at, wrong_at, locked_until FROM phone_code_limits WHERE phone_hash = '<hash>';
DELETE FROM phone_code_limits WHERE phone_hash = '<hash>';   -- clears the lock and the counts
```

The audit log entry "Locked SMS sign-in for a phone" holds the first 12 characters of the same hash. Many different phones locked close together suggest an attack.

## 3. Ledger and anchor verification

**Live check.** `GET /api/v1/ledger/public` recomputes the chain and returns `chain_ok` and `broken_at`. `GET /api/v1/ledger/head` shows the head and the latest anchor. `GET /api/v1/audit/reconcile` (audit role) checks the double-entry balances.

**If `chain_ok` is false:** stop dispatches (do not use the fulfilment queue), preserve the database (snapshot it), and compare against the last published anchor CSV with `verify_ledger_anchor.py`. `broken_at` names the first bad entry and the reason (`chain break` or `tamper detected`). Treat it as a security incident.

**Verify an anchor** (needs the anchor key):

```bash
curl -o ledger.csv "https://<backend>/api/v1/ledger/public.csv?anchor_id=<N>"
python verify_ledger_anchor.py anchor.json ledger.csv <HMAC_KEY_B64>
```

**Do not run `publish_ledger_anchor.py` to "check" anything.** It has no verify-only mode (it ignores arguments); running it publishes a new anchor and pushes to the anchors repository. If an hourly run is missing, check the `Publish Ledger Anchor` workflow and its secrets. Details: [ledger-anchoring.md](./ledger-anchoring.md).

## 4. Staff device loss (TOTP)

**They still have a recovery code.** They choose **Use a recovery code instead** when signing in and can keep working. Each code works once. They still need a reset to set up a new phone.

**They need a reset.** Check it is really them first, by phone or in person. Then another admin opens **Staff**, picks the person, and chooses **Reset authenticator**. Their sessions and recovery codes end, and the admin gets a 48-hour link to pass on. The person needs their existing password to use it, and gets 10 new recovery codes.

**The only admin lost their phone.** With a recovery code, they sign in and invite a second admin, who can then reset them. Without one, nobody in the console can help, so it takes database access. Retire the old account and create a new first admin:

```sql
UPDATE staff_accounts SET status = 'removed' WHERE email = '<EMAIL>';
UPDATE staff_sessions SET revoked_at = now()
WHERE account_id = (SELECT id FROM staff_accounts WHERE email = '<EMAIL>') AND revoked_at IS NULL;
```

Then run `python -m mtc.cli create-admin` (see [deploy.md](./deploy.md#staff-accounts)), and add a second admin.

## 5. Paystack payment problems

**Pending payments that never completed:**

```sql
SELECT * FROM paystack_payments WHERE status = 'pending' ORDER BY 1 DESC LIMIT 25;
```

The donor can call `GET /payments/verify/{reference}`, which confirms with Paystack and updates the record. A new checkout for a target whose pending payment is older than 30 minutes re-checks the old one first.

**`PAYSTACK_DOUBLE_PAYMENT` (CRITICAL log).** Money moved twice for one target (for example a stale checkout completed after a newer one). The second payment is not credited again. Refund it in the Paystack dashboard using the `reference` in the log line.

**Webhook returns 401.** `PAYSTACK_SECRET_KEY` does not match the key that signed the event (test versus live mix-up), or a proxy altered the body.

**A transfer to an institution failed or got no answer.** The approver uses **Send again** under **Payouts**. The app first asks Paystack what happened to the last attempt. If that one went through or is still moving, nothing is sent. If Paystack cannot be reached, nothing is sent either: try again later. Do not pay by hand until the transfer is confirmed failed in the Paystack dashboard.

**A transfer was reversed.** The webhook posts the money back to the ledger and the request returns to `verified`. If the institution's details are right, the approver uses **Send again**. If they need correcting, change them and ask for approval again: the change cancels the old approval.

**An approval disappeared.** Something about the payout changed, and the request shows why. Check the recipient and amount, then **Ask again**. To list them:

```sql
SELECT request_id, cancelled_at, cancel_reason FROM payout_approvals
WHERE status = 'cancelled' ORDER BY cancelled_at DESC LIMIT 25;
```

## 6. Key rotation

| Secret | Procedure |
| :--- | :--- |
| `JWT_SECRET` | Change and redeploy. Console sessions are not affected; to end those see [section 8](#8-revoke-staff-sessions). |
| Partner keys (v2) | Issue a new key for the partner (`issue_partner_key`), have them switch, then set `revoked_at` on the old key in `partner_keys`. Several keys can be active during the overlap. |
| `PARTNER_HMAC_KEY` | Re-sign legacy partner keys with the new key and distribute them before redeploying. |
| `CHUI_WEBHOOK_SECRET` | Change it with Chui and in the environment at the same time. |
| `PAYSTACK_SECRET_KEY` | Roll the key in the Paystack dashboard and update the environment. |
| `LEDGER_ANCHOR_HMAC_KEY` | Generate a new key, publish anchors with it (new `key_id`), and give it to auditors. Old anchors verify with the old key, so retain it. |
| `LEDGER_HMAC_KEY` | **Do not rotate** without a migration plan: it would invalidate verification of every existing entry hash. |
| `TOKEN_HMAC_KEY_CURRENT` | **Do not rotate.** The previous-key setting is not honoured by any code path, so a new key changes every requester's token and orphans their existing requests. |
| `MESSAGING_ENCRYPTION_KEY` | **Do not rotate** without re-encrypting `requesters.phone_encrypted` (and any other encrypted columns), or stored phone numbers become unreadable. |

## 7. Evidence storage

- Files live under `EVIDENCE_STORAGE_DIR` and must be on a persistent volume. If photos vanish after a deploy, the directory was ephemeral.
- The worker deletes files older than `EVIDENCE_RETENTION_DAYS` (default 30), based on file modification time, as part of housekeeping. This is the ODPC retention control; confirm recent `job_runs` rows show `success`:

```sql
SELECT job_name, status, processed_count, finished_at
FROM job_runs ORDER BY id DESC LIMIT 10;
```

## 8. Revoke staff sessions

One person: an admin chooses **Suspend** in the console. Every session ends at once, and **Reactivate** undoes it.

Everyone, including admins:

```sql
UPDATE staff_sessions SET revoked_at = now() WHERE revoked_at IS NULL;
```

Revoked sessions are rejected on the next request. If a password may be known to someone else, suspend the account until the person has been reached; they can then change it under **My account**.

## 9. Worker down

**Symptoms:** SMS (PINs, KPLC tokens, notifications) not arriving; `mtc_outbox_queue_depth{status="pending"}` growing; `job_runs` stale.

1. Confirm the worker process or container is running (`worker` process on Fly, the `worker` line in the Procfile, or the compose `worker` service).
2. Read its log. The worker keeps running when a job or the database fails, and tries again every cycle. The first failure is logged as `Worker job failed` with the traceback, then as `Worker job still failing: ..., N times since HH:MM UTC` for an hour, and `Worker job works again` once it recovers.
3. Run one cycle by hand to see the error: `python scripts/run_worker.py --once`. It exits with 1 if anything failed.
4. Once healthy, `pending` rows drain on their own. Check for `dead_letter` rows afterwards (runbook 1).

## 10. Backup and restore

- Enable point-in-time recovery on the database provider. Also schedule `backend/scripts/backup.sh`, and run it before every migration or manual write. It needs `DATABASE_URL_BACKUP`, a separate role: see [deploy.md](./deploy.md#backups).
- Restore into a scratch database first and run `alembic current` to confirm the revision. Do not stamp backwards on a live database.
- After a restore, call `GET /ledger/public` and confirm `chain_ok`, then compare the head with the latest published anchor.

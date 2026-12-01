# Operational Incident & Audit Runbooks (P8)

## 1. Dead-Letter Outbox Recovery (`mtc_outbox_queue_depth{status="dead_letter"} > 0`)
- **Inspect:** `SELECT id, idempotency_key, topic, attempts, last_error, created_at FROM outbox WHERE status = 'dead_letter' ORDER BY id DESC LIMIT 25;`
- **Remediate:** Once provider credentials or connectivity are verified, requeue safely (idempotency keys prevent duplicate sends):
  `UPDATE outbox SET status = 'pending', attempts = 0, next_attempt_at = now(), last_error = NULL WHERE status = 'dead_letter' AND topic = 'sms_delivery';`

## 2. Locker PIN Brute-Force Lockout (`mtc_active_pin_lockouts_total`)
- **Inspect:** `SELECT scope_key, failed_attempts, locked_until, updated_at FROM pin_lockouts WHERE locked_until > now();`
- **Remediate:** Lockouts auto-expire after 15 minutes (`run_maintenance_jobs` purges expired rows). Clear manually only after verifying beneficiary identity out-of-band:
  `DELETE FROM pin_lockouts WHERE scope_key = '<partner_id>:<locker_id>';`

## 3. Ledger Hash-Chain & Anchor Verification
- Run `python backend/scripts/publish_ledger_anchor.py --verify-only` or inspect `GET /ledger/head` and `GET /ledger/anchors`.

## 4. Staff TOTP MFA Device Loss
- Revoke active sessions and clear `staff_mfa` so the staff member can re-enroll via `POST /staff/mfa/enroll`:
  `UPDATE staff_sessions SET revoked_at = now() WHERE staff_id = '<STAFF_ID>' AND revoked_at IS NULL; DELETE FROM staff_mfa WHERE staff_id = '<STAFF_ID>';`

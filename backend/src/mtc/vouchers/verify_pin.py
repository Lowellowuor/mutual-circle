"""Unified PIN verification - checks both vouchers and swap requests.

R.U.T.H 4.2: Lockers use single-use PINs. Two PIN sources exist:
- vouchers table: partner-issued vouchers (retailer, hospital)
- requests.metadata: swap requests (locker pickups)

Includes brute-force lockout protection (3 consecutive failures -> 15 min lock)
to defeat 6-digit PIN enumeration attacks.
"""
import logging
from typing import Any

import asyncpg
import bcrypt

logger = logging.getLogger(__name__)

MAX_PIN_FAILURES = 3
LOCKOUT_MINUTES = 15


class PinLockedError(Exception):
    """Raised when a PIN verification scope is temporarily locked due to failed attempts."""


async def verify_and_redeem_pin(
    conn: asyncpg.Connection,
    pin: str,
    *,
    source_hint: str,
    lockout_scope: str | None = None,
) -> dict[str, Any] | None:
    """Verify a PIN against both tables. On success, marks as collected."""
    if not pin or len(pin) < 4:
        return None

    pin_last4 = pin[-4:]
    scope = lockout_scope or f"{source_hint}:{pin_last4}"

    lock_row = await conn.fetchrow(
        """SELECT failed_attempts,
                  (locked_until IS NOT NULL AND locked_until > now()) AS is_locked
           FROM pin_lockouts
           WHERE scope_key = $1""",
        scope,
    )
    if lock_row and lock_row["is_locked"]:
        raise PinLockedError("Too many invalid PIN attempts; locker verification temporarily locked")

    # 1. Try partner vouchers (retailer/hospital)
    voucher_rows = await conn.fetch(
        """SELECT id, request_id, pin_hash
           FROM vouchers
           WHERE pin_last4 = $1 AND status = 'active'""",
        pin_last4,
    )
    for v in voucher_rows:
        if bcrypt.checkpw(pin.encode(), v["pin_hash"].encode()):
            async with conn.transaction():
                await conn.execute("DELETE FROM pin_lockouts WHERE scope_key = $1", scope)
                await conn.execute(
                    "UPDATE vouchers SET status = 'redeemed' WHERE id = $1",
                    v["id"],
                )
                await conn.execute(
                    "UPDATE requests SET status = 'collected', updated_at = now() WHERE id = $1",
                    v["request_id"],
                )
                await conn.execute(
                    """INSERT INTO voucher_redemptions
                       (voucher_id, partner_name, amount_pence, status)
                       VALUES ($1, $2, 0, 'success')""",
                    v["id"], f"Redemption-{source_hint}",
                )
            logger.info(
                "PIN redeemed via %s: voucher %s -> request %s",
                source_hint, v["id"], v["request_id"],
            )
            return {"request_id": str(v["request_id"]), "source": "voucher"}

    # 2. Try swap requests (locker pickups)
    swap_rows = await conn.fetch(
        """SELECT id, metadata->>'pin_hash' AS pin_hash
           FROM requests
           WHERE pin_last4 = $1
             AND type = 'swap'
             AND status IN ('reserved', 'verified', 'submitted_to_partner', 'voucher_issued')""",
        pin_last4,
    )
    for r in swap_rows:
        stored_hash = r["pin_hash"]
        if not stored_hash:
            continue
        if bcrypt.checkpw(pin.encode(), stored_hash.encode()):
            async with conn.transaction():
                await conn.execute("DELETE FROM pin_lockouts WHERE scope_key = $1", scope)
                await conn.execute(
                    "UPDATE requests SET status = 'collected', updated_at = now() WHERE id = $1",
                    r["id"],
                )
            logger.info(
                "PIN redeemed via %s: swap request %s",
                source_hint, r["id"],
            )
            return {"request_id": str(r["id"]), "source": "swap"}

    # Atomically increment failed_attempts in SQL and lock at threshold
    updated = await conn.fetchrow(
        """INSERT INTO pin_lockouts (scope_key, failed_attempts, locked_until, updated_at)
           VALUES (
               $1,
               1,
               CASE WHEN 1 >= $2 THEN now() + make_interval(mins => $3) ELSE NULL END,
               now()
           )
           ON CONFLICT (scope_key) DO UPDATE
             SET failed_attempts = CASE
                     WHEN pin_lockouts.locked_until IS NOT NULL AND pin_lockouts.locked_until <= now() THEN 1
                     ELSE pin_lockouts.failed_attempts + 1
                 END,
                 locked_until = CASE
                     WHEN (
                         CASE
                             WHEN pin_lockouts.locked_until IS NOT NULL AND pin_lockouts.locked_until <= now() THEN 1
                             ELSE pin_lockouts.failed_attempts + 1
                         END
                     ) >= $2 THEN now() + make_interval(mins => $3)
                     ELSE NULL
                 END,
                 updated_at = now()
           RETURNING (locked_until IS NOT NULL AND locked_until > now()) AS is_locked""",
        scope, MAX_PIN_FAILURES, LOCKOUT_MINUTES,
    )
    if updated and updated["is_locked"]:
        raise PinLockedError("Too many invalid PIN attempts; locker verification temporarily locked")

    return None

"""Unified PIN verification -- locker-scoped and non-blocking bcrypt."""

import logging
from typing import Any

import asyncpg

from mtc.passwords import verify_secret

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
    locker_id: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any] | None:
    """Verify a PIN against vouchers and locker-scoped swap requests."""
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
        raise PinLockedError(
            "Too many invalid PIN attempts; locker verification temporarily locked"
        )

    # 1. Try partner vouchers (only when not a physical locker-only callback)
    if locker_id is None:
        voucher_rows = await conn.fetch(
            """SELECT id, request_id, pin_hash
               FROM vouchers
               WHERE pin_last4 = $1 AND status = 'active'""",
            pin_last4,
        )
        for v in voucher_rows:
            if await verify_secret(pin, v["pin_hash"]):
                async with conn.transaction():
                    await conn.execute(
                        "DELETE FROM pin_lockouts WHERE scope_key = $1", scope
                    )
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
                        v["id"],
                        f"Redemption-{source_hint}",
                    )
                return {"request_id": str(v["request_id"]), "source": "voucher"}

    # 2. Try swap requests scoped by locker_id / location (and optional request_id)
    if locker_id and request_id:
        swap_rows = await conn.fetch(
            """SELECT id, metadata->>'pin_hash' AS pin_hash
               FROM requests
               WHERE id = $1::uuid
                 AND pin_last4 = $2
                 AND type = 'swap'
                 AND status IN ('reserved', 'verified', 'submitted_to_partner', 'voucher_issued')
                 AND (
                     lower(COALESCE(metadata->>'locker_id', '')) = lower($3)
                     OR lower(COALESCE(metadata->>'location', '')) LIKE '%' || lower($3) || '%'
                 )""",
            request_id,
            pin_last4,
            locker_id.strip(),
        )
    elif locker_id:
        swap_rows = await conn.fetch(
            """SELECT id, metadata->>'pin_hash' AS pin_hash
               FROM requests
               WHERE pin_last4 = $1
                 AND type = 'swap'
                 AND status IN ('reserved', 'verified', 'submitted_to_partner', 'voucher_issued')
                 AND (
                     lower(COALESCE(metadata->>'locker_id', '')) = lower($2)
                     OR lower(COALESCE(metadata->>'location', '')) LIKE '%' || lower($2) || '%'
                 )""",
            pin_last4,
            locker_id.strip(),
        )
    else:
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
        if await verify_secret(pin, stored_hash):
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM pin_lockouts WHERE scope_key = $1", scope
                )
                await conn.execute(
                    "UPDATE requests SET status = 'collected', updated_at = now() WHERE id = $1",
                    r["id"],
                )
            return {"request_id": str(r["id"]), "source": "swap"}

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
        scope,
        MAX_PIN_FAILURES,
        LOCKOUT_MINUTES,
    )
    if updated and updated["is_locked"]:
        raise PinLockedError(
            "Too many invalid PIN attempts; locker verification temporarily locked"
        )

    return None


async def verify_and_collect_own_swap(
    conn: asyncpg.Connection,
    pin: str,
    *,
    requester_token: str,
    source_hint: str,
) -> dict[str, Any] | None:
    """Verify PIN against the requester's OWN swap requests only.

    Used by WhatsApp/SMS COLLECT commands. NEVER touches the vouchers
    table - partner voucher redemption stays on /partner/redeem and the
    locker callback, which pass locker_id/request_id scoping.

    Lockout is per-sender (per requester_token), so cycling through
    different last-4 digits cannot bypass it.
    """
    if not pin or len(pin) < 4:
        return None

    pin_last4 = pin[-4:]
    scope = f"{source_hint}:requester:{requester_token[:16]}"

    lock_row = await conn.fetchrow(
        """SELECT (locked_until IS NOT NULL AND locked_until > now()) AS is_locked
           FROM pin_lockouts WHERE scope_key = $1""",
        scope,
    )
    if lock_row and lock_row["is_locked"]:
        raise PinLockedError("Too many invalid PIN attempts; temporarily locked")

    swap_rows = await conn.fetch(
        """SELECT id, metadata->>'pin_hash' AS pin_hash
           FROM requests
           WHERE token_hash = $1
             AND pin_last4 = $2
             AND type = 'swap'
             AND status IN ('reserved', 'verified', 'submitted_to_partner', 'voucher_issued')""",
        requester_token, pin_last4,
    )

    for r in swap_rows:
        stored_hash = r["pin_hash"]
        if not stored_hash:
            continue
        if await verify_secret(pin, stored_hash):
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM pin_lockouts WHERE scope_key = $1", scope
                )
                await conn.execute(
                    "UPDATE requests SET status = 'collected', updated_at = now() WHERE id = $1",
                    r["id"],
                )
            return {"request_id": str(r["id"]), "source": "own_swap"}

    updated = await conn.fetchrow(
        """INSERT INTO pin_lockouts (scope_key, failed_attempts, locked_until, updated_at)
           VALUES (
               $1, 1,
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
        raise PinLockedError("Too many invalid PIN attempts; temporarily locked")

    return None

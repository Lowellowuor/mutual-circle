"""Swap request creation — includes PIN, QR, and household-aware bundle sizing."""

import json
import logging
import secrets
from datetime import UTC, datetime

import asyncpg

from mtc.passwords import hash_secret

logger = logging.getLogger(__name__)
from mtc.config import settings
from mtc.db.rls import requester_rls_scope
from mtc.notifications.service import notify
from mtc.requests_.pickups import hold_pin
from mtc.requests_.tiers import assign_tier, initial_status


class SwapCooldownError(Exception):
    """Requester already claimed or requested a swap bundle within the cooldown window."""

    def __init__(self, retry_after_days: int = 7):
        super().__init__(f"Swap bundle cooldown active ({retry_after_days}d)")
        self.retry_after_days = retry_after_days


async def check_swap_cooldown(
    conn: asyncpg.Connection, token_hash: str, cooldown_days: int = 7
) -> None:
    async with requester_rls_scope(conn, token_hash):
        recent = await conn.fetchval(
            """SELECT COUNT(*) FROM requests
               WHERE token_hash = $1 AND type = 'swap'
                 AND status NOT IN ('withdrawn', 'rejected')
                 AND created_at >= now() - make_interval(days => $2)""",
            token_hash,
            cooldown_days,
        )
    if int(recent or 0) > 0:
        raise SwapCooldownError(cooldown_days)


def _bundle_size_for_household(size: int | None) -> str:
    """Map household size to bundle variant.

    Provisional thresholds — subject to sociologist review. Each bundle is
    designed as roughly one week of staples for that household size.
    """
    if size is None or size <= 1:
        return "small"
    if size <= 3:
        return "standard"
    if size <= 6:
        return "large"
    return "family"


async def create_swap(
    conn: asyncpg.Connection,
    *,
    token_hash: str,
    bundle_category: str,
    locker_location: str,
    household_size: int | None = None,
    phone: str | None = None,
    locker_id: str | None = None,
) -> dict:
    tier = assign_tier("swap_bundle", 0)
    status = initial_status(tier)

    pin = f"{secrets.randbelow(1000000):06d}"
    if settings.environment == "development":
        logger.info("🔑 [DEV] Generated Swap PIN for %s: %s", locker_location, pin)
    pin_hash = await hash_secret(pin)
    qr_payload = (
        f"MTC-LK-{locker_location[:3].upper()}-{int(datetime.now(UTC).timestamp())}"
    )
    bundle_variant = _bundle_size_for_household(household_size)

    metadata = {
        "bundle": bundle_category,
        "location": locker_location,
        "pin_hash": pin_hash,
        "qr": qr_payload,
        "household_size": household_size,
        "bundle_variant": bundle_variant,
    }
    if locker_id:
        metadata["locker_id"] = locker_id

    async with conn.transaction():
        # P0 #3: serialize concurrent swap creations for this requester.
        # Without the advisory lock, N parallel requests all pass
        # check_swap_cooldown before any INSERT commits (TOCTOU race).
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext('swap_create:' || $1))",
            token_hash,
        )
        # Authoritative cooldown check INSIDE the lock
        async with requester_rls_scope(conn, token_hash):
            recent = await conn.fetchval(
                """SELECT COUNT(*) FROM requests
                   WHERE token_hash = $1 AND type = 'swap'
                     AND status NOT IN ('withdrawn', 'rejected')
                     AND created_at >= now() - make_interval(days => 7)""",
                token_hash,
            )
        if int(recent or 0) > 0:
            raise SwapCooldownError(7)

        async with requester_rls_scope(conn, token_hash):
            row = await conn.fetchrow(
                """
                INSERT INTO requests (token_hash, type, category, metadata, tier, status, pin_last4)
                VALUES ($1, 'swap', 'swap_bundle', $2::jsonb, $3, $4, $5)
                RETURNING id, created_at, tier, status
                """,
                token_hash,
                json.dumps(metadata),
                tier,
                status,
                pin[-4:],
            )
            await hold_pin(conn, row["id"], pin)
    await notify(
        conn,
        token_hash,
        str(row["id"]),
        "swap_submitted",
        {"location": locker_location, "pin": pin},
        phone=phone,
        as_requester=True,
    )

    return {
        "id": str(row["id"]),
        "type": "swap",
        "bundle_category": bundle_category,
        "locker_location": locker_location,
        "bundle_variant": bundle_variant,
        "household_size": household_size,
        "pin": pin,
        "qr_payload": qr_payload,
        "tier": row["tier"],
        "status": row["status"],
        "created_at": row["created_at"].isoformat(),
    }

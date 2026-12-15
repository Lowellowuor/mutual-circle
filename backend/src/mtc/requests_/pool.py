"""Pool request creation.

The Pool is object-level: the requester supplies a raw meter / admission /
invoice number under the legacy `hashed_object_id` field name, and the
server hashes it with a keyed HMAC (R.U.T.H 4.7) before storage. The
response echoes the raw value back so the requester can confirm what
they submitted; partners see only the stored hash when querying the
requests table.

Tier assignment depends on the amount and category — see
mtc.requests_.tiers.
"""

import hashlib
import hmac
import json

import asyncpg

from mtc.config import settings
from mtc.db.rls import requester_rls_scope, system_rls_scope
from mtc.notifications.service import notify
from mtc.requests_.tiers import assign_tier, initial_status

MANY_BILLS_FLAG_TITLE = "Many different bills from one requester"


class BillCooldownError(Exception):
    """Object/meter already has a pool request within the cooldown window."""

    def __init__(self, cooldown_days: int = 30):
        super().__init__(f"Bill/object cooldown active ({cooldown_days}d)")
        self.cooldown_days = cooldown_days


def validate_bill_plausibility(
    category: str, raw_object_id: str, amount_pence: int
) -> None:
    cleaned = raw_object_id.strip()
    if not cleaned:
        raise ValueError("Object identifier cannot be blank")
    if category == "utility" and amount_pence > 25_000_000:
        raise ValueError("Utility request exceeds single-bill plausibility cap")


async def enforce_bill_fairness(
    conn: asyncpg.Connection,
    *,
    token_hash: str,
    object_id_hash: str,
    cooldown_days: int = 30,
) -> None:
    # The cooldown is per bill, not per requester, so it must count requests
    # from everyone. Under the requester scope a second person could claim the
    # same bill. Only a count leaves the system scope.
    async with system_rls_scope(conn):
        existing = await conn.fetchval(
            """SELECT COUNT(*) FROM requests
               WHERE type = 'pool' AND hashed_object_id = $1
                 AND status NOT IN ('withdrawn', 'rejected')
                 AND created_at >= now() - make_interval(days => $2)""",
            object_id_hash,
            cooldown_days,
        )
    if int(existing or 0) > 0:
        raise BillCooldownError(cooldown_days)

    async with requester_rls_scope(conn, token_hash):
        distinct_objects = await conn.fetchval(
            """SELECT COUNT(DISTINCT hashed_object_id) FROM requests
               WHERE token_hash = $1 AND type = 'pool'
                 AND created_at >= now() - make_interval(days => $2)""",
            token_hash,
            cooldown_days,
        )
    if int(distinct_objects or 0) >= 3:
        # Flag for the audit team, but let the request through. One pending flag
        # per requester is enough; a new one is raised only after it is reviewed.
        await conn.execute(
            """INSERT INTO risk_flags (target_hash, severity, title, description)
               SELECT $1::text, 'elevated', $2::text, $3::text
               WHERE NOT EXISTS (
                   SELECT 1 FROM risk_flags
                   WHERE target_hash = $1 AND title = $2 AND status = 'pending'
               )""",
            token_hash,
            MANY_BILLS_FLAG_TITLE,
            f"Token submitted {int(distinct_objects) + 1} distinct pool objects in {cooldown_days}d",
        )


def _hash_object_id(raw: str) -> str:
    """Keyed HMAC of a raw meter / admission / invoice number.

    R.U.T.H 4.7: object IDs can themselves identify a household or
    student. Use a keyed HMAC (not plain hash) so small input spaces
    can't be brute-forced. The key comes from LEDGER_HMAC_KEY.
    """
    if not settings.ledger_hmac_key or len(settings.ledger_hmac_key) < 32:
        raise RuntimeError(
            "LEDGER_HMAC_KEY must be set to 32+ characters per R.U.T.H 4.7. "
            "Add it to backend/.env and restart the server."
        )
    return hmac.new(
        settings.ledger_hmac_key.encode(),
        raw.encode(),
        hashlib.sha256,
    ).hexdigest()


async def create_pool(
    conn: asyncpg.Connection,
    *,
    token_hash: str,
    category: str,
    hashed_object_id: str,
    amount_pence: int,
    phone: str | None = None,
    institution: str | None = None,
) -> dict:
    # Compute the keyed hash before storage (R.U.T.H 4.7). The param
    # name `hashed_object_id` is legacy — the client sends the raw
    # value under this field for wire compatibility.
    validate_bill_plausibility(category, hashed_object_id, amount_pence)
    object_id_hash = _hash_object_id(hashed_object_id)
    tier = assign_tier(category, amount_pence)  # type: ignore[arg-type]
    status = initial_status(tier)
    # R.U.T.H 4.7: the DB column `hashed_object_id` stores the keyed
    # HMAC hash (privacy). The raw value the requester typed is stored
    # in metadata.raw_object_id so they can still see what they submitted
    # in their own requests list (they cannot verify a 64-char hash
    # against a physical bill). Partners never read metadata — they
    # only see hashed_object_id, so the raw value stays requester-only.
    metadata = {"raw_object_id": hashed_object_id}
    if institution:
        metadata["institution"] = institution
    async with conn.transaction():
        # P0 #3: serialize concurrent pool creations for the same object.
        # Without the advisory lock, N parallel requests all pass
        # enforce_bill_fairness before any INSERT commits (TOCTOU race).
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext('pool_create:' || $1))",
            object_id_hash,
        )
        # Authoritative cooldown check INSIDE the lock
        await enforce_bill_fairness(
            conn, token_hash=token_hash, object_id_hash=object_id_hash
        )

        async with requester_rls_scope(conn, token_hash):
            row = await conn.fetchrow(
                """
                INSERT INTO requests (token_hash, type, category, amount_pence, hashed_object_id, metadata, tier, status)
                VALUES ($1, 'pool', $2, $3, $4, $5::jsonb, $6, $7)
                RETURNING id, created_at, tier, status
                """,
                token_hash,
                category,
                amount_pence,
                object_id_hash,
                json.dumps(metadata),
                tier,
                status,
            )
    pool_template = "pool_pending" if status == "pending_check" else "pool_submitted"
    await notify(
        conn,
        token_hash,
        str(row["id"]),
        pool_template,
        {"ref": hashed_object_id},
        phone=phone,
        as_requester=True,
    )

    return {
        "id": str(row["id"]),
        "type": "pool",
        "category": category,
        "hashed_object_id": object_id_hash,  # the actual hash (DB value)
        "object_id_display": hashed_object_id,  # the raw value (requester display)
        "institution": institution,
        "amount_pence": amount_pence,
        "tier": row["tier"],
        "status": row["status"],
        "created_at": row["created_at"].isoformat(),
    }

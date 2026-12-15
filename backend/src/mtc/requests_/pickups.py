"""Lockers, and the bundles waiting in them.

A bundle is held for HOLD_DAYS. After that the request is withdrawn, so its PIN
stops working and the person can ask again.
"""

import json
import logging
from datetime import UTC, datetime, timedelta

import asyncpg

from mtc.crypto import decrypt_phone, encrypt_phone
from mtc.db.rls import requester_rls_scope
from mtc.notifications.service import notify

logger = logging.getLogger(__name__)

HOLD_DAYS = 7
WAITING_STATUSES = ("reserved", "verified")


async def list_lockers(conn: asyncpg.Connection) -> list[dict]:
    rows = await conn.fetch(
        "SELECT id, name, area, address, hours FROM lockers WHERE active ORDER BY name"
    )
    return [dict(r) for r in rows]


async def get_locker(conn: asyncpg.Connection, locker_id: str) -> dict | None:
    row = await conn.fetchrow(
        """SELECT id, name, area, address, hours FROM lockers
           WHERE id = $1 AND active""",
        locker_id,
    )
    return dict(row) if row else None


async def hold_pin(conn: asyncpg.Connection, request_id: object, pin: str) -> None:
    """Keep the PIN readable for its owner. Call inside the requester's RLS scope."""
    await conn.execute(
        """INSERT INTO pickup_pins (request_id, pin_encrypted, expires_at)
           VALUES ($1, $2, $3)""",
        request_id,
        encrypt_phone(pin),
        datetime.now(UTC) + timedelta(days=HOLD_DAYS),
    )


async def list_pickups(conn: asyncpg.Connection, *, token_hash: str) -> list[dict]:
    """Bundles waiting for this person, then the ones collected in the last month."""
    async with requester_rls_scope(conn, token_hash):
        rows = await conn.fetch(
            """SELECT r.id, r.metadata, r.status, r.updated_at,
                      p.pin_encrypted, p.expires_at
               FROM requests r
               LEFT JOIN pickup_pins p ON p.request_id = r.id
               WHERE r.token_hash = $1 AND r.type = 'swap'
                 AND ((r.status = ANY($2::text[]) AND p.expires_at > now())
                      OR (r.status = 'collected'
                          AND r.updated_at > now() - interval '30 days'))
               ORDER BY r.status = 'collected', r.created_at DESC LIMIT 20""",
            token_hash,
            list(WAITING_STATUSES),
        )
    lockers = {
        key: row
        for row in await conn.fetch(
            "SELECT id, name, area, address, hours FROM lockers"
        )
        for key in (row["id"], row["name"])
    }
    pickups = []
    for r in rows:
        meta = json.loads(r["metadata"]) if isinstance(r["metadata"], str) else r["metadata"]
        location = str(meta.get("location") or "")
        locker = lockers.get(meta.get("locker_id")) or lockers.get(location)
        collected = r["status"] == "collected"
        pickups.append(
            {
                "id": str(r["id"]),
                "request_id": str(r["id"]),
                "locker": dict(locker)
                if locker
                else {
                    "id": "",
                    "name": location,
                    "area": "",
                    "address": location,
                    "hours": "",
                },
                "bundle": meta.get("bundle") or "",
                # A used PIN opens nothing, so it is not shown again.
                "pin": None if collected else decrypt_phone(r["pin_encrypted"]),
                "qr_payload": meta.get("qr") or "",
                "expires_at": (r["expires_at"] or r["updated_at"]).isoformat(),
                "collected": collected,
            }
        )
    return pickups


async def release_expired_pickups(conn: asyncpg.Connection) -> int:
    """Worker job: withdraw bundles nobody collected, and drop PINs that are done."""
    rows = await conn.fetch(
        """UPDATE requests r SET status = 'withdrawn', updated_at = now()
           FROM pickup_pins p
           WHERE p.request_id = r.id AND p.expires_at <= now()
             AND r.status = ANY($1::text[])
           RETURNING r.id, r.token_hash, r.metadata->>'location' AS location""",
        list(WAITING_STATUSES),
    )
    await conn.execute(
        """DELETE FROM pickup_pins p USING requests r
           WHERE r.id = p.request_id AND r.status IN ('collected', 'withdrawn', 'rejected')"""
    )
    for r in rows:
        phone = None
        encrypted = await conn.fetchval(
            "SELECT phone_encrypted FROM requesters WHERE token_hash = $1",
            r["token_hash"],
        )
        if encrypted:
            try:
                phone = decrypt_phone(encrypted)
            except ValueError:
                logger.error("Pickup expiry: phone could not be decrypted")
        await notify(
            conn,
            r["token_hash"],
            str(r["id"]),
            "pickup_expired",
            {"location": r["location"] or "the locker"},
            phone=phone,
        )
    return len(rows)

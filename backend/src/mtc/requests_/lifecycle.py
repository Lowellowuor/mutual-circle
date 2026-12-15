"""Request lifecycle helpers — withdraw, list.

Enforces transitions:
  - withdraw: allowed only from 'verified' or 'pending_check'
  - dispatch: allowed only from 'verified' (implemented in Day 4)
  - everything else: read-only
"""

import json

import asyncpg

from mtc.db.rls import requester_rls_scope, system_rls_scope
from mtc.notifications.service import notify


class WithdrawNotAllowed(Exception):
    def __init__(self, current_status: str):
        super().__init__(f"Cannot withdraw from status '{current_status}'")
        self.current_status = current_status


async def request_exists(conn: asyncpg.Connection, request_id: str) -> bool:
    """True if any requester owns this id.

    Under RLS another requester's row looks the same as a missing one. Callers
    use this only to keep answering 403 rather than 404; no row data is read.
    """
    async with system_rls_scope(conn):
        return bool(
            await conn.fetchval("SELECT 1 FROM requests WHERE id = $1", request_id)
        )


async def withdraw_request(
    conn: asyncpg.Connection,
    *,
    request_id: str,
    token_hash: str,
) -> dict:
    updated = None
    async with requester_rls_scope(conn, token_hash):
        row = await conn.fetchrow(
            "SELECT id, status FROM requests WHERE id = $1 AND token_hash = $2",
            request_id,
            token_hash,
        )
        if row is not None:
            if row["status"] not in ("verified", "pending_check", "pending_evidence"):
                raise WithdrawNotAllowed(row["status"])
            updated = await conn.fetchrow(
                """
                UPDATE requests
                SET status = 'withdrawn', updated_at = now()
                WHERE id = $1 AND token_hash = $2
                RETURNING id, status, updated_at
                """,
                request_id,
                token_hash,
            )
    if updated is None:
        if await request_exists(conn, request_id):
            raise PermissionError("Token does not own this request")
        raise LookupError(f"Request not found: {request_id}")
    await notify(
        conn,
        token_hash,
        request_id,
        "withdrawn",
        {"ref": row["id"]},
        as_requester=True,
    )

    return {
        "id": str(updated["id"]),
        "status": updated["status"],
        "updated_at": updated["updated_at"].isoformat(),
    }


# Never sent to a client: one can be used to guess the locker PIN.
_PRIVATE_METADATA = ("pin", "pin_hash")

_REQUEST_COLUMNS = """r.id, r.type, r.category, r.amount_pence, r.hashed_object_id,
                   r.metadata, r.tier, r.status, r.created_at, p.expires_at AS pin_until"""


def _metadata(value: object) -> dict:
    """Metadata as a dict. Old rows may hold a JSON string or something else."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


async def _requests(
    conn: asyncpg.Connection, token_hash: str, where: str, *args: object
) -> list[dict]:
    """The requester's own requests as the API returns them. `where` is fixed SQL."""
    async with requester_rls_scope(conn, token_hash):
        rows = await conn.fetch(
            f"""SELECT {_REQUEST_COLUMNS}
                FROM requests r LEFT JOIN pickup_pins p ON p.request_id = r.id
                WHERE r.token_hash = $1 {where}""",
            token_hash,
            *args,
        )
        ids = [r["id"] for r in rows]
        history = await conn.fetch(
            """SELECT request_id, status, changed_at FROM request_status_history
               WHERE request_id = ANY($1::uuid[]) ORDER BY id""",
            ids,
        )
    # institutional_payments has no row security: ask only for the ids that the
    # requester scope above returned.
    tokens = {
        r["request_id"]: r["kplc_token"]
        for r in await conn.fetch(
            """SELECT request_id, kplc_token FROM institutional_payments
               WHERE request_id = ANY($1::uuid[]) AND status = 'paid'""",
            [r["id"] for r in rows if r["category"] == "utility"],
        )
    }

    result = []
    for r in rows:
        meta = _metadata(r["metadata"])
        waiting = r["pin_until"] is not None and r["status"] in ("reserved", "verified")
        result.append(
            {
                "id": str(r["id"]),
                "type": r["type"],
                "category": r["category"],
                "amount_pence": r["amount_pence"],
                "hashed_object_id": r["hashed_object_id"],
                # What the requester typed. Missing on rows from before it was kept.
                "object_id_display": meta.get("raw_object_id"),
                "institution": meta.get("institution"),
                "metadata": {
                    k: v for k, v in meta.items() if k not in _PRIVATE_METADATA
                },
                "tier": r["tier"],
                "status": r["status"],
                "decline_reason": meta.get("decline_reason"),
                "kplc_token": tokens.get(r["id"]),
                "pickup_id": str(r["id"]) if waiting else None,
                "timeline": [
                    {"status": h["status"], "at": h["changed_at"].isoformat()}
                    for h in history
                    if h["request_id"] == r["id"]
                ],
                "created_at": r["created_at"].isoformat(),
            }
        )
    return result


async def list_requests(
    conn: asyncpg.Connection,
    *,
    token_hash: str,
    limit: int = 30,
) -> list[dict]:
    return await _requests(
        conn, token_hash, "ORDER BY r.created_at DESC LIMIT $2", limit
    )


async def get_request(
    conn: asyncpg.Connection, *, token_hash: str, request_id: object
) -> dict | None:
    """One of the requester's own requests, or None."""
    rows = await _requests(conn, token_hash, "AND r.id = $2", request_id)
    return rows[0] if rows else None


async def helped_total(conn: asyncpg.Connection, *, token_hash: str) -> dict:
    """Sum over ALL the requester's paid or fulfilled requests, not just recent ones."""
    async with requester_rls_scope(conn, token_hash):
        row = await conn.fetchrow(
            """SELECT COALESCE(SUM(amount_pence), 0)::bigint AS total, COUNT(*) AS n
               FROM requests
               WHERE token_hash = $1 AND status IN ('fulfilled', 'collected')""",
            token_hash,
        )
    return {"helped_total_pence": int(row["total"]), "request_count": int(row["n"])}

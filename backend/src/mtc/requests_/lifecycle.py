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


async def list_requests(
    conn: asyncpg.Connection,
    *,
    token_hash: str,
    limit: int = 30,
) -> list[dict]:
    async with requester_rls_scope(conn, token_hash):
        rows = await conn.fetch(
            """
            SELECT id, type, category, amount_pence, hashed_object_id, metadata,
                   tier, status, created_at
            FROM requests
            WHERE token_hash = $1
            ORDER BY created_at DESC
            LIMIT $2
            """,
            token_hash,
            limit,
        )

    def _display_ref(r) -> str | None:
        """The raw value the requester typed (for their own reference).
        Stored in metadata.raw_object_id at creation. Absent on legacy rows
        created before that field existed — in which case the frontend
        falls back to hashed_object_id (the hash).
        """
        meta = r["metadata"]
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except Exception:
                return None
        if isinstance(meta, dict):
            return meta.get("raw_object_id")
        return None

    return [
        {
            "id": str(r["id"]),
            "type": r["type"],
            "category": r["category"],
            "amount_pence": r["amount_pence"],
            "hashed_object_id": r["hashed_object_id"],
            "object_id_display": _display_ref(r),
            "metadata": r["metadata"],
            "tier": r["tier"],
            "status": r["status"],
            "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]

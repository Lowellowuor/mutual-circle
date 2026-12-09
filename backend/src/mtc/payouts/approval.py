"""Payout approval state machine."""
import json
import logging

import asyncpg

logger = logging.getLogger(__name__)

class ApprovalError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason

async def request_approval(
    conn: asyncpg.Connection,
    *,
    request_id: str,
    requested_by: str,
    metadata: dict | None = None,
) -> dict:
    req = await conn.fetchrow("SELECT id, status, amount_pence FROM requests WHERE id = $1", request_id)
    if req is None:
        raise LookupError(f"Request not found: {request_id}")
    if req["status"] != "verified":
        raise ApprovalError(f"Request must be 'verified', got '{req['status']}'")

    recipient = (metadata or {}).get("institution_id", "")
    amount = req["amount_pence"]

    try:
        row = await conn.fetchrow(
            """INSERT INTO payout_approvals (request_id, requested_by, amount_pence, recipient, metadata)
               VALUES ($1, $2, $3, $4, $5::jsonb)
               RETURNING id, request_id, requested_by, requested_at, status""",
            request_id, requested_by, amount, recipient, json.dumps(metadata or {}),
        )
    except asyncpg.UniqueViolationError:
        raise ApprovalError("An active approval request already exists for this payout")

    return {
        "id": str(row["id"]),
        "request_id": str(row["request_id"]),
        "requested_by": row["requested_by"],
        "requested_at": row["requested_at"].isoformat(),
        "status": row["status"],
    }

async def approve(conn: asyncpg.Connection, *, request_id: str, approver_staff_id: str) -> dict:
    async with conn.transaction():
        row = await conn.fetchrow("""SELECT * FROM payout_approvals WHERE request_id = $1 AND status = 'pending' FOR UPDATE""", request_id)
        if row is None:
            raise ApprovalError("No pending approval exists for this payout")
        if row["requested_by"].strip().upper() == approver_staff_id.strip().upper():
            raise ApprovalError("Self-approval forbidden: approver must differ from requester")

        updated = await conn.fetchrow(
            """UPDATE payout_approvals SET status = 'approved', approved_by = $2, approved_at = now()
               WHERE id = $1 RETURNING id, request_id, requested_by, approved_by, approved_at, status""",
            row["id"], approver_staff_id,
        )

    return {
        "id": str(updated["id"]),
        "request_id": str(updated["request_id"]),
        "requested_by": updated["requested_by"],
        "approved_by": updated["approved_by"],
        "approved_at": updated["approved_at"].isoformat(),
        "status": updated["status"],
    }

async def reject(conn: asyncpg.Connection, *, request_id: str, rejector_staff_id: str, reason: str) -> dict:
    async with conn.transaction():
        row = await conn.fetchrow("""SELECT * FROM payout_approvals WHERE request_id = $1 AND status = 'pending' FOR UPDATE""", request_id)
        if row is None:
            raise ApprovalError("No pending approval exists")
        updated = await conn.fetchrow(
            """UPDATE payout_approvals SET status = 'rejected', rejected_by = $2, rejected_at = now(), rejection_reason = $3
               WHERE id = $1 RETURNING id, request_id, status, rejection_reason""",
            row["id"], rejector_staff_id, reason,
        )
    return {"id": str(updated["id"]), "request_id": str(updated["request_id"]), "status": updated["status"]}

async def has_valid_approval(
    conn: asyncpg.Connection,
    request_id: str,
    staff_id: str,
    amount_pence: int | None = None,
    recipient: str | None = None,
) -> bool:
    """True if there's an approved record with approved_by == staff_id.

    If amount_pence or recipient are provided, they must match the approval
    record (unless the record has NULL for that field - legacy seeds).
    """
    row = await conn.fetchrow(
        """SELECT 1 FROM payout_approvals
           WHERE request_id = $1 AND status = 'approved' AND upper(approved_by) = upper($2)
             AND (amount_pence IS NULL OR $3::bigint IS NULL OR amount_pence = $3)
             AND (recipient IS NULL OR $4::text IS NULL OR recipient = $4)""",
        request_id, staff_id, amount_pence, recipient,
    )
    return row is not None


async def list_pending(conn: asyncpg.Connection) -> list[dict]:
    rows = await conn.fetch(
        """SELECT pa.id, pa.request_id, pa.requested_by, pa.requested_at,
                  pa.metadata, r.category, r.amount_pence, r.hashed_object_id
           FROM payout_approvals pa
           JOIN requests r ON r.id = pa.request_id
           WHERE pa.status = 'pending'
           ORDER BY pa.requested_at ASC"""
    )
    return [
        {
            "id": str(r["id"]),
            "request_id": str(r["request_id"]),
            "requested_by": r["requested_by"],
            "requested_at": r["requested_at"].isoformat(),
            "category": r["category"],
            "amount_pence": r["amount_pence"],
            "hashed_object_id": r["hashed_object_id"],
        }
        for r in rows
    ]


async def get_approval(conn: asyncpg.Connection, request_id: str) -> dict | None:
    row = await conn.fetchrow(
        """SELECT id, request_id, requested_by, requested_at,
                  approved_by, approved_at, rejected_by, rejected_at,
                  rejection_reason, status, metadata
           FROM payout_approvals WHERE request_id = $1""",
        request_id,
    )
    if row is None:
        return None
    return {k: (str(v) if hasattr(v, "isoformat") and v else v) for k, v in dict(row).items()}

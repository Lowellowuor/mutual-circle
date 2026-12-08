"""Payout approval state machine.

Two-party control: one staff member requests a payout, a different one
approves. dispatch_pool_request verifies the approval before moving money.

States:
    pending  -> approved  (approved_by set, dispatch fires)
    pending  -> rejected  (rejected_by set, no dispatch)

The UNIQUE constraint on request_id prevents double-requesting.
"""
import logging
from typing import Any

import asyncpg

logger = logging.getLogger(__name__)


class ApprovalError(Exception):
    """Raised on approval conflict (wrong state, self-approval, duplicate)."""
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


async def request_approval(
    conn: asyncpg.Connection,
    *,
    request_id: str,
    requested_by: str,
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Create a pending approval for a payout. One per request.

    Raises ApprovalError if the request doesn't exist, isn't verified,
    or already has an approval record.
    """
    req = await conn.fetchrow(
        "SELECT id, type, status FROM requests WHERE id = $1",
        request_id,
    )
    if req is None:
        raise LookupError(f"Request not found: {request_id}")
    if req["type"] != "pool":
        raise ApprovalError("Only pool requests require payout approval")
    if req["status"] != "verified":
        raise ApprovalError(f"Request must be 'verified' to request payout, got '{req['status']}'")

    import json
    try:
        row = await conn.fetchrow(
            """INSERT INTO payout_approvals (request_id, requested_by, metadata)
               VALUES ($1, $2, $3::jsonb)
               RETURNING id, request_id, requested_by, requested_at, status""",
            request_id, requested_by, json.dumps(metadata or {}),
        )
    except asyncpg.UniqueViolationError:
        raise ApprovalError("An approval request already exists for this payout")

    logger.info(
        "Payout approval requested: request=%s requested_by=%s",
        request_id, requested_by,
    )
    return {
        "id": str(row["id"]),
        "request_id": str(row["request_id"]),
        "requested_by": row["requested_by"],
        "requested_at": row["requested_at"].isoformat(),
        "status": row["status"],
    }


async def get_approval(conn: asyncpg.Connection, request_id: str) -> dict | None:
    """Return the approval record for a request, or None."""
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


async def approve(
    conn: asyncpg.Connection,
    *,
    request_id: str,
    approver_staff_id: str,
) -> dict:
    """Mark a pending approval as approved. Returns the row.

    Raises ApprovalError if:
      - no approval exists
      - approval is not pending
      - approver == requester (self-approval forbidden)
    """
    async with conn.transaction():
        row = await conn.fetchrow(
            """SELECT * FROM payout_approvals WHERE request_id = $1 FOR UPDATE""",
            request_id,
        )
        if row is None:
            raise ApprovalError("No approval request exists for this payout")
        if row["status"] != "pending":
            raise ApprovalError(f"Approval is not pending (status={row['status']})")
        if row["requested_by"].strip().upper() == approver_staff_id.strip().upper():
            raise ApprovalError("Self-approval forbidden: approver must differ from requester")

        updated = await conn.fetchrow(
            """UPDATE payout_approvals
               SET status = 'approved', approved_by = $2, approved_at = now()
               WHERE request_id = $1
               RETURNING id, request_id, requested_by, approved_by, approved_at, status""",
            request_id, approver_staff_id,
        )

    logger.info(
        "Payout approved: request=%s approved_by=%s (requested_by=%s)",
        request_id, approver_staff_id, row["requested_by"],
    )
    return {
        "id": str(updated["id"]),
        "request_id": str(updated["request_id"]),
        "requested_by": updated["requested_by"],
        "approved_by": updated["approved_by"],
        "approved_at": updated["approved_at"].isoformat(),
        "status": updated["status"],
    }


async def reject(
    conn: asyncpg.Connection,
    *,
    request_id: str,
    rejector_staff_id: str,
    reason: str,
) -> dict:
    """Reject a pending approval."""
    async with conn.transaction():
        row = await conn.fetchrow(
            """SELECT * FROM payout_approvals WHERE request_id = $1 FOR UPDATE""",
            request_id,
        )
        if row is None:
            raise ApprovalError("No approval request exists for this payout")
        if row["status"] != "pending":
            raise ApprovalError(f"Cannot reject: status is {row['status']}")

        updated = await conn.fetchrow(
            """UPDATE payout_approvals
               SET status = 'rejected', rejected_by = $2, rejected_at = now(),
                   rejection_reason = $3
               WHERE request_id = $1
               RETURNING id, request_id, status, rejection_reason""",
            request_id, rejector_staff_id, reason,
        )

    logger.info("Payout rejected: request=%s by=%s reason=%s", request_id, rejector_staff_id, reason[:80])
    return {
        "id": str(updated["id"]),
        "request_id": str(updated["request_id"]),
        "status": updated["status"],
        "rejection_reason": updated["rejection_reason"],
    }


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


async def has_valid_approval(
    conn: asyncpg.Connection, request_id: str, staff_id: str
) -> bool:
    """Return True if there is an approved record with approved_by == staff_id."""
    row = await conn.fetchrow(
        """SELECT 1 FROM payout_approvals
           WHERE request_id = $1
             AND status = 'approved'
             AND upper(approved_by) = upper($2)""",
        request_id, staff_id,
    )
    return row is not None

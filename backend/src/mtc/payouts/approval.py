"""Payout approval state machine.

Every payout and voucher, whatever the amount, needs two people: one asks, a
different one approves. Above
PAYOUT_SECOND_APPROVER_THRESHOLD_PENCE the approver must hold finance or admin.
The approval covers one recipient, one amount and one method. Anyone can ask again
with different details; that cancels the approval and starts over.
The rule is checked when approving and again when the money moves.
"""
import json
import logging
from collections.abc import Collection, Mapping
from typing import Any
from uuid import UUID

import asyncpg

from mtc.audit.log import append_audit
from mtc.config import settings
from mtc.payouts.recipient import (
    RecipientError,
    in_words,
    institution_recipient,
    shown,
    tidy,
    voucher_recipient,
)

logger = logging.getLogger(__name__)

class ApprovalError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason

# Any of these may approve; only the first two may approve a large payout.
SENIOR_APPROVERS = ("finance", "admin")
APPROVER_ROLES = (*SENIOR_APPROVERS, "fulfilment")
METHODS = ("settlement", "transfer", "kplc_token", "voucher")


def is_large(amount_pence: int | None) -> bool:
    return (amount_pence or 0) > settings.payout_second_approver_threshold_pence


def _same_person(a: str | None, b: str | None) -> bool:
    return (a or "").strip().upper() == (b or "").strip().upper()


def approving_role(amount_pence: int | None, roles: Collection[str]) -> str | None:
    """The role this person would approve with, or None if they may not."""
    allowed = SENIOR_APPROVERS if is_large(amount_pence) else APPROVER_ROLES
    return next((r for r in allowed if r in roles), None)


def can_approve(
    *, amount_pence: int | None, requested_by: str, staff_id: str, roles: Collection[str]
) -> bool:
    return (
        not _same_person(requested_by, staff_id)
        and approving_role(amount_pence, roles) is not None
    )


_REQUEST = """SELECT id, status, amount_pence, category, token_hash,
                     metadata->>'raw_object_id' AS reference
              FROM requests WHERE id = $1 FOR UPDATE"""


async def request_approval(
    conn: asyncpg.Connection,
    *,
    request_id: str,
    requested_by: str,
    method: str = "settlement",
    institution_id: str | None = None,
    partner_name: str | None = None,
    partner_type: str | None = None,
    note: str = "",
) -> dict:
    """Ask for a payout to one named recipient.

    Asking again with another recipient, amount or method cancels what was there,
    approved or not. Each version has its own id, and an approval names that id.
    """
    async with conn.transaction():
        req = await conn.fetchrow(_REQUEST, request_id)
        if req is None:
            raise LookupError(f"Request not found: {request_id}")
        if req["status"] != "verified":
            raise ApprovalError(f"Request must be 'verified', got '{req['status']}'")

        try:
            if method == "voucher":
                if institution_id:
                    raise RecipientError("A voucher names a shop or hospital, not an institution")
                recipient = voucher_recipient(partner_name, partner_type)
            else:
                if partner_name or partner_type:
                    raise RecipientError("Only a voucher names a shop or hospital this way")
                recipient = await institution_recipient(conn, req, method, institution_id)
        except RecipientError as exc:
            raise ApprovalError(exc.reason) from exc

        # The token can only reach the requester by phone. Say so now, not after
        # someone has already paid KPLC.
        if method == "kplc_token" and not await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM requesters WHERE token_hash = $1)",
            req["token_hash"],
        ):
            raise ApprovalError(
                "No phone number on file for this requester, so a token cannot be sent"
            )

        old = await conn.fetchrow(
            "SELECT * FROM payout_approvals WHERE request_id = $1 FOR UPDATE", request_id
        )
        if old and old["status"] == "rejected":
            raise ApprovalError("This payout was rejected, and that is final")
        if (
            old
            and old["status"] != "cancelled"
            and old["method"] == method
            and old["amount_pence"] == req["amount_pence"]
            and _details(old) == recipient
        ):
            raise ApprovalError("An active approval request already exists for this payout")
        if await conn.fetchval(
            """SELECT EXISTS (SELECT 1 FROM institutional_payments
               WHERE request_id = $1 AND transfer_unresolved_since IS NOT NULL)""",
            request_id,
        ):
            raise ApprovalError("The last transfer may still go through, so this cannot change yet")

        row = await conn.fetchrow(
            """INSERT INTO payout_approvals
                   (request_id, requested_by, amount_pence, recipient, recipient_details,
                    metadata, method)
               VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb, $7)
               ON CONFLICT (request_id) DO UPDATE SET
                   id = gen_random_uuid(), requested_at = now(), status = 'pending',
                   requested_by = EXCLUDED.requested_by, amount_pence = EXCLUDED.amount_pence,
                   recipient = EXCLUDED.recipient, recipient_details = EXCLUDED.recipient_details,
                   metadata = EXCLUDED.metadata, method = EXCLUDED.method,
                   approved_by = NULL, approved_at = NULL, approver_role = NULL,
                   cancelled_at = NULL, cancel_reason = NULL
               RETURNING id, request_id, requested_by, requested_at, status""",
            request_id,
            requested_by,
            req["amount_pence"],
            recipient["institution_id"] or "",
            json.dumps(recipient),
            json.dumps({"note": note}),
            method,
        )

    return {
        "id": str(row["id"]),
        "request_id": str(row["request_id"]),
        "requested_by": row["requested_by"],
        "requested_at": row["requested_at"].isoformat(),
        "status": row["status"],
        "method": method,
        "amount_pence": req["amount_pence"],
        "recipient": shown(recipient),
        "cancelled_earlier_approval": bool(old and old["status"] != "cancelled"),
    }


def _details(row: asyncpg.Record) -> dict[str, Any] | None:
    raw = row["recipient_details"]
    return json.loads(raw) if isinstance(raw, str) else raw


async def _still_true(
    conn: asyncpg.Connection, approval: asyncpg.Record, request: asyncpg.Record
) -> bool:
    """Is the approved recipient and amount still what would be paid today?"""
    details = _details(approval)
    if details is None or approval["amount_pence"] != request["amount_pence"]:
        return False
    if approval["method"] == "voucher":
        return True
    try:
        now = await institution_recipient(
            conn, request, approval["method"], details["institution_id"]
        )
    except RecipientError:
        return False
    return now == details


async def cancel_if_changed(
    conn: asyncpg.Connection,
    request_id: str,
    session: dict,
    *,
    given: Mapping[str, str | None] | None = None,
) -> None:
    """Cancel an approval that no longer matches, then refuse.

    ``given`` is the recipient named in the call that is about to pay. Naming a
    different one cancels too, if it comes from someone who could have paid.

    Call before opening the payment's own transaction: the cancellation has to
    outlive the refusal. The payment checks again under its own lock.
    """
    async with conn.transaction():
        req = await conn.fetchrow(_REQUEST, request_id)
        row = await conn.fetchrow(
            """SELECT * FROM payout_approvals
               WHERE request_id = $1 AND status IN ('pending', 'approved') FOR UPDATE""",
            request_id,
        )
        if req is None or row is None or req["status"] != "verified":
            return
        reason = None
        if not await _still_true(conn, row, req):
            reason = "The recipient or amount changed"
        elif row["status"] == "approved" and any(
            _same_person(row[who], session["staff_id"])
            for who in ("requested_by", "approved_by")
        ):
            details = _details(row) or {}
            if any(v is not None and tidy(v) != details[k] for k, v in (given or {}).items()):
                reason = "A different recipient was given when paying"
        if reason is None:
            return
        await conn.execute(
            """UPDATE payout_approvals
               SET status = 'cancelled', cancelled_at = now(), cancel_reason = $2
               WHERE id = $1""",
            row["id"],
            reason,
        )
        await append_audit(
            conn,
            actor_role=session["role"],
            actor_id=session["staff_id"],
            action=f"Payout approval for {request_id} cancelled: {reason}",
            target_hash=request_id,
        )
    raise ApprovalError(f"{reason}, so the approval was cancelled. Ask for a new one.")


async def approve(
    conn: asyncpg.Connection,
    *,
    request_id: str,
    approval_id: str,
    approver_staff_id: str,
    approver_roles: Collection[str] = ("fulfilment",),
) -> dict:
    """Approve the version of the payout the approver looked at, and no other."""
    async with conn.transaction():
        req = await conn.fetchrow(_REQUEST, request_id)
        row = await conn.fetchrow(
            """SELECT * FROM payout_approvals
               WHERE request_id = $1 AND status = 'pending' FOR UPDATE""",
            request_id,
        )
        if req is None or row is None:
            raise ApprovalError("No pending approval exists for this payout")
        if str(row["id"]) != approval_id:
            raise ApprovalError("This payout changed since you opened it. Check the new details.")
        if _same_person(row["requested_by"], approver_staff_id):
            raise ApprovalError("Self-approval forbidden: approver must differ from requester")
        role = approving_role(row["amount_pence"], approver_roles)
        if role is None:
            raise ApprovalError("A payout this large needs a finance or admin approver")
        if not await _still_true(conn, row, req):
            raise ApprovalError("The recipient or amount changed. Ask for a new approval.")

        updated = await conn.fetchrow(
            """UPDATE payout_approvals
               SET status = 'approved', approved_by = $2, approved_at = now(), approver_role = $3
               WHERE id = $1
               RETURNING id, request_id, requested_by, approved_by, approved_at, status""",
            row["id"], approver_staff_id, role,
        )

    return {
        "id": str(updated["id"]),
        "request_id": str(updated["request_id"]),
        "requested_by": updated["requested_by"],
        "approved_by": updated["approved_by"],
        "approved_at": updated["approved_at"].isoformat(),
        "status": updated["status"],
        "recipient": in_words(_details(row) or {}),
        "amount_pence": row["amount_pence"],
    }


async def reject(
    conn: asyncpg.Connection,
    *,
    request_id: str,
    approval_id: str,
    rejector_staff_id: str,
    reason: str,
) -> dict:
    async with conn.transaction():
        row = await conn.fetchrow(
            """SELECT id FROM payout_approvals
               WHERE request_id = $1 AND status = 'pending' FOR UPDATE""",
            request_id,
        )
        if row is None:
            raise ApprovalError("No pending approval exists")
        if str(row["id"]) != approval_id:
            raise ApprovalError("This payout changed since you opened it. Check the new details.")
        updated = await conn.fetchrow(
            """UPDATE payout_approvals
               SET status = 'rejected', rejected_by = $2, rejected_at = now(), rejection_reason = $3
               WHERE id = $1 RETURNING id, request_id, status, rejection_reason""",
            row["id"], rejector_staff_id, reason,
        )
    return {
        "id": str(updated["id"]),
        "request_id": str(updated["request_id"]),
        "status": updated["status"],
    }


async def approved_recipient(
    conn: asyncpg.Connection,
    request_id: str,
    staff_id: str,
    *,
    method: str,
    allow_requester: bool = False,
) -> dict[str, Any] | None:
    """Who this person may now pay, or None if they may not pay at all.

    Normally only the approver may. With allow_requester, the person who asked
    may too, once someone else has approved: they pay the bill and record the
    reference. An approval given by the person who asked never counts.

    Call inside the payment's transaction, and pay exactly what this returns.
    """
    req = await conn.fetchrow(_REQUEST, request_id)
    row = await conn.fetchrow(
        """SELECT * FROM payout_approvals
           WHERE request_id = $1 AND status = 'approved' FOR UPDATE""",
        request_id,
    )
    if req is None or row is None or row["method"] != method:
        return None
    if _same_person(row["requested_by"], row["approved_by"]):
        return None
    if is_large(row["amount_pence"]) and row["approver_role"] not in SENIOR_APPROVERS:
        return None
    if not _same_person(row["approved_by"], staff_id) and not (
        allow_requester and _same_person(row["requested_by"], staff_id)
    ):
        return None
    return _details(row) if await _still_true(conn, row, req) else None


async def list_pending(conn: asyncpg.Connection) -> list[dict]:
    rows = await conn.fetch(
        """SELECT pa.id, pa.request_id, pa.requested_by, pa.requested_at, pa.method,
                  pa.metadata->>'note' AS note, pa.recipient_details,
                  COALESCE(a.display_name, pa.requested_by) AS requested_by_name,
                  r.category, COALESCE(pa.amount_pence, r.amount_pence) AS amount_pence,
                  r.hashed_object_id
           FROM payout_approvals pa
           JOIN requests r ON r.id = pa.request_id
           LEFT JOIN staff_accounts a ON a.id::text = pa.requested_by
           WHERE pa.status = 'pending'
           ORDER BY pa.requested_at ASC"""
    )
    return [
        {
            "id": str(r["id"]),
            "request_id": str(r["request_id"]),
            "requested_by": r["requested_by"],
            "requested_by_name": r["requested_by_name"],
            "requested_at": r["requested_at"].isoformat(),
            "method": r["method"],
            "note": r["note"],
            "recipient": shown(_details(r)),
            "category": r["category"],
            "amount_pence": r["amount_pence"],
            "needs_senior_approver": is_large(r["amount_pence"]),
            "hashed_object_id": r["hashed_object_id"],
        }
        for r in rows
    ]


async def list_unsent_transfers(conn: asyncpg.Connection, staff_id: str) -> list[dict]:
    """Transfers this person approved that did not go through and can be retried."""
    rows = await conn.fetch(
        """SELECT pa.request_id, pa.recipient_details, pa.approved_at, r.category, r.amount_pence
           FROM payout_approvals pa
           JOIN requests r ON r.id = pa.request_id
           WHERE pa.status = 'approved' AND pa.method = 'transfer'
             AND r.status = 'verified' AND pa.approved_by = $1
           ORDER BY pa.approved_at""",
        staff_id,
    )
    return [
        {
            "request_id": str(r["request_id"]),
            "recipient": shown(_details(r)),
            "category": r["category"],
            "amount_pence": r["amount_pence"],
            "approved_at": r["approved_at"].isoformat(),
        }
        for r in rows
    ]


async def get_approval(conn: asyncpg.Connection, request_id: str) -> dict | None:
    row = await conn.fetchrow(
        """SELECT p.id, p.request_id, p.requested_by, p.requested_at,
                  p.approved_by, p.approved_at, p.rejected_by, p.rejected_at,
                  p.rejection_reason, p.status, p.metadata, p.method, p.recipient_details,
                  p.amount_pence, p.approver_role, p.cancelled_at, p.cancel_reason,
                  COALESCE(asker.display_name, p.requested_by) AS requested_by_name,
                  COALESCE(decider.display_name, p.approved_by, p.rejected_by) AS decided_by_name
           FROM payout_approvals p
           LEFT JOIN staff_accounts asker ON asker.id::text = p.requested_by
           LEFT JOIN staff_accounts decider
             ON decider.id::text = COALESCE(p.approved_by, p.rejected_by)
           WHERE p.request_id = $1""",
        request_id,
    )
    if row is None:
        return None
    record = dict(row)
    del record["recipient_details"]
    record["recipient"] = shown(_details(row))
    return {
        k: (
            v.isoformat()
            if hasattr(v, "isoformat")
            else str(v)
            if isinstance(v, UUID)
            else v
        )
        for k, v in record.items()
    }

"""Staff console: what needs attention, requests and the ledger view."""

import json
from datetime import datetime
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from mtc.admin.evidence import EvidenceConflict, approve_evidence, reject_evidence
from mtc.admin.ocr import OcrConflict, complete_ocr, reject_ocr
from mtc.auth.deps import get_console_session, require_console_role
from mtc.config import settings
from mtc.db.main import get_conn
from mtc.ledger.reconcile import reconcile
from mtc.payouts import approval as approval_svc
from mtc.payouts.recipient import shown

router = APIRouter(prefix="/console", tags=["console-work"])
require_audit = require_console_role("audit")
require_request_reader = require_console_role("fulfilment", "audit")
require_ledger_reader = require_console_role("finance", "audit")

RequestStatus = Literal[
    "pending_evidence",
    "pending_check",
    "verified",
    "submitted_to_partner",
    "disbursing",
    "voucher_issued",
    "fulfilled",
    "collected",
    "rejected",
    "withdrawn",
    "reserved",
]


@router.get("/home")
async def home(
    session: dict = Depends(get_console_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Counts of what is waiting, limited to the roles this person holds."""
    roles = set(session["roles"])
    out: dict[str, dict] = {}
    if "audit" in roles:
        row = await conn.fetchrow(
            """SELECT
                 (SELECT count(*) FROM requests WHERE type = 'pool' AND status = 'pending_check') AS requests_to_check,
                 (SELECT count(*) FROM risk_flags WHERE status = 'pending') AS flags,
                 (SELECT count(*) FROM dedup_items) AS duplicates"""
        )
        out["audit"] = dict(row)
    if "fulfilment" in roles:
        row = await conn.fetchrow(
            """SELECT
                 (SELECT count(*) FROM requests r WHERE r.type = 'pool' AND r.status = 'verified'
                    AND NOT EXISTS (SELECT 1 FROM payout_approvals p WHERE p.request_id = r.id
                                      AND p.status <> 'cancelled')) AS ready_to_pay,
                 (SELECT count(*) FROM payout_approvals p JOIN requests r ON r.id = p.request_id
                    WHERE p.status = 'approved' AND r.status = 'verified') AS approved_to_finish,
                 (SELECT count(*) FROM locker_stock WHERE available <= low_stock_threshold) AS low_stock"""
        )
        out["fulfilment"] = dict(row)
    if roles & {"fulfilment", "finance", "admin"}:
        pending = await approval_svc.list_pending(conn)
        out["approvals"] = {
            "waiting": sum(
                approval_svc.can_approve(
                    amount_pence=p["amount_pence"],
                    requested_by=p["requested_by"],
                    staff_id=session["staff_id"],
                    roles=session["roles"],
                )
                for p in pending
            )
        }
    if "enrolment" in roles:
        row = await conn.fetchrow(
            """SELECT
                 (SELECT count(*) FROM requests WHERE created_at::date = CURRENT_DATE) AS requests_today,
                 (SELECT count(*) FROM rate_counters WHERE day = CURRENT_DATE
                    AND (request_count > 25 OR total_value_pence > 10000000)) AS rate_limit_hits"""
        )
        out["enrolment"] = dict(row)
    if "admin" in roles:
        row = await conn.fetchrow(
            """SELECT
                 (SELECT count(*) FROM staff_accounts WHERE status = 'invited') AS pending_invites,
                 (SELECT count(*) FROM staff_accounts WHERE status = 'suspended') AS suspended,
                 (SELECT count(*) FROM staff_accounts
                    WHERE status = 'active' AND 'admin' = ANY(roles)) AS active_admins"""
        )
        out["admin"] = dict(row)
    return out


# ── Requests ───────────────────────────────────────────────────────────────


@router.get("/requests")
async def list_requests(
    status: RequestStatus | None = None,
    type: Literal["pool", "swap"] | None = None,
    tier: int | None = Query(None, ge=1, le=4),
    category: str | None = Query(None, max_length=40),
    search: str | None = Query(None, max_length=80),
    before: datetime | None = None,
    limit: int = Query(50, ge=1, le=100),
    session: dict = Depends(require_request_reader),
    conn: asyncpg.Connection = Depends(get_conn),
):
    rows = await conn.fetch(
        """SELECT r.id, r.type, r.category, r.amount_pence, r.tier, r.status, r.created_at,
                  r.metadata->>'raw_object_id' AS reference,
                  r.evidence_photo_path IS NOT NULL AS has_evidence,
                  p.status AS approval_status, p.method AS approval_method,
                  p.recipient_details AS approval_recipient, p.cancel_reason,
                  COALESCE(p.requested_by = $7, FALSE) AS approval_is_mine
           FROM requests r
           LEFT JOIN payout_approvals p ON p.request_id = r.id
           WHERE ($1::text IS NULL OR r.status = $1)
             AND ($2::int IS NULL OR r.tier = $2)
             AND ($3::text IS NULL OR r.category = $3)
             AND ($4::text IS NULL OR r.id::text LIKE lower($4) || '%'
                  OR r.metadata->>'raw_object_id' ILIKE '%' || $4 || '%')
             AND ($5::timestamptz IS NULL OR r.created_at < $5)
             AND ($8::text IS NULL OR r.type = $8)
           ORDER BY r.created_at DESC
           LIMIT $6""",
        status,
        tier,
        category,
        (search or "").strip().replace("\\", "").replace("%", "").replace("_", r"\_") or None,
        before,
        limit + 1,
        session["staff_id"],
        type,
    )
    return {
        "requests": [
            {
                **dict(r),
                "id": str(r["id"]),
                "created_at": r["created_at"].isoformat(),
                "approval_recipient": shown(json.loads(r["approval_recipient"] or "null")),
            }
            for r in rows[:limit]
        ],
        "has_more": len(rows) > limit,
    }


@router.get("/requests/{request_id}")
async def request_detail(
    request_id: UUID,
    session: dict = Depends(require_request_reader),
    conn: asyncpg.Connection = Depends(get_conn),
):
    r = await conn.fetchrow(
        """SELECT id, type, category, amount_pence, tier, status, created_at, updated_at,
                  hashed_object_id, metadata->>'raw_object_id' AS reference,
                  evidence_photo_path IS NOT NULL AS has_evidence, evidence_submitted_at
           FROM requests WHERE id = $1""",
        request_id,
    )
    if r is None:
        raise HTTPException(404, "Request not found")
    # Entries name the request by id in the text or metadata, or by its object
    # hash. The hash alone can belong to an earlier request for the same bill,
    # so those are matched only from this request's creation onwards.
    history = await conn.fetch(
        """SELECT l.created_at, l.actor_role, l.action,
                  COALESCE(a.display_name, l.actor_id) AS actor_name
           FROM audit_log l
           LEFT JOIN staff_accounts a ON a.id::text = l.actor_id
           WHERE l.created_at >= $3
             AND (l.target_hash = $1 OR l.target_hash = $2
                  OR l.metadata->>'request_id' = $1 OR strpos(l.action, $1) > 0)
           ORDER BY l.created_at""",
        str(request_id),
        r["hashed_object_id"],
        r["created_at"],
    )
    payment = await conn.fetchrow(
        """SELECT p.status, p.bank_transaction_ref, p.paid_at, i.name AS institution
           FROM institutional_payments p
           LEFT JOIN institutions i ON i.id = p.institution_id
           WHERE p.request_id = $1""",
        request_id,
    )
    detail = dict(r)
    detail.pop("hashed_object_id")
    return {
        **detail,
        "id": str(r["id"]),
        "created_at": r["created_at"].isoformat(),
        "updated_at": r["updated_at"].isoformat(),
        "evidence_submitted_at": r["evidence_submitted_at"].isoformat()
        if r["evidence_submitted_at"]
        else None,
        "can_review": "audit" in session["roles"]
        and r["type"] == "pool"
        and r["status"] == "pending_check",
        "needs_second_approver": (r["amount_pence"] or 0)
        > settings.payout_second_approver_threshold_pence,
        "approval": await approval_svc.get_approval(conn, str(request_id)),
        "payment": {
            **dict(payment),
            "paid_at": payment["paid_at"].isoformat() if payment["paid_at"] else None,
        }
        if payment
        else None,
        "history": [
            {**dict(h), "created_at": h["created_at"].isoformat()} for h in history
        ],
    }


class RejectBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


async def _tier(conn: asyncpg.Connection, request_id: str) -> int:
    tier = await conn.fetchval("SELECT tier FROM requests WHERE id = $1", request_id)
    if tier is None:
        raise HTTPException(404, "Request not found")
    return tier


@router.post("/requests/{request_id}/approve")
async def approve_request(
    request_id: UUID,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Verify a request: photo evidence for Tier 2, bill check for Tier 3."""
    rid, staff_id = str(request_id), session["staff_id"]
    try:
        if await _tier(conn, rid) == 2:
            return await approve_evidence(conn, request_id=rid, staff_id=staff_id)
        return await complete_ocr(conn, request_id=rid, staff_id=staff_id)
    except (EvidenceConflict, OcrConflict) as exc:
        raise HTTPException(409, exc.reason) from exc


@router.post("/requests/{request_id}/reject")
async def reject_request(
    request_id: UUID,
    body: RejectBody,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    rid, staff_id = str(request_id), session["staff_id"]
    try:
        if await _tier(conn, rid) == 2:
            return await reject_evidence(
                conn, request_id=rid, staff_id=staff_id, reason=body.reason
            )
        return await reject_ocr(
            conn, request_id=rid, staff_id=staff_id, reason=body.reason
        )
    except (EvidenceConflict, OcrConflict) as exc:
        raise HTTPException(409, exc.reason) from exc


# ── Ledger (read-only) ─────────────────────────────────────────────────────


@router.get("/ledger")
async def ledger(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100_000),
    session: dict = Depends(require_ledger_reader),
    conn: asyncpg.Connection = Depends(get_conn),
):
    rows = await conn.fetch(
        """SELECT id, category, amount_pence, entry_hash, created_at
           FROM ledger_entries ORDER BY created_at DESC, id DESC LIMIT $1 OFFSET $2""",
        limit + 1,
        offset,
    )
    anchor = await conn.fetchrow(
        "SELECT entry_count, anchored_at FROM ledger_anchors ORDER BY id DESC LIMIT 1"
    )
    return {
        "reconciliation": await reconcile(conn),
        "entries": [
            {
                "id": str(r["id"]),
                "category": r["category"],
                "amount_pence": r["amount_pence"],
                "entry_hash_prefix": r["entry_hash"][:12],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows[:limit]
        ],
        "has_more": len(rows) > limit,
        "latest_anchor": {
            "entry_count": anchor["entry_count"],
            "anchored_at": anchor["anchored_at"].isoformat(),
        }
        if anchor
        else None,
    }

"""Payout approval endpoints: one person asks, a different one approves."""
import logging
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from mtc.admin.dispatch import DispatchConflict, dispatch_pool_request
from mtc.audit.log import append_audit
from mtc.auth.deps import require_any_role, require_role
from mtc.db.main import get_conn
from mtc.payouts import approval as approval_svc

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin/payouts", tags=["admin-payouts"])
require_fulfilment = require_role("fulfilment")
require_approver = require_any_role(*approval_svc.APPROVER_ROLES)


class RequestBody(BaseModel):
    """Who to pay is decided here, before anyone approves.

    A voucher names the shop or hospital with partner_name and partner_type.
    Everything else names a registered institution.
    """

    note: str = Field(default="", max_length=500)
    institution_id: UUID | None = None
    partner_name: str | None = Field(None, min_length=1, max_length=80)
    partner_type: Literal["retailer", "hospital"] | None = None
    # settlement  pay directly, recorded on approval (the default)
    # transfer    Paystack transfer, sent on approval
    # kplc_token  pay KPLC after approval, then record the token
    # voucher     issue a voucher after approval
    method: Literal["settlement", "transfer", "kplc_token", "voucher"] = "settlement"


class ApproveBody(BaseModel):
    # The id of the version the approver looked at. If the payout was changed
    # since, it has a new id and the approval is refused.
    approval_id: UUID


class RejectBody(ApproveBody):
    reason: str = Field(..., min_length=3, max_length=500)


async def _cancel_if_changed(
    conn: asyncpg.Connection, request_id: str, session: dict
) -> None:
    try:
        await approval_svc.cancel_if_changed(conn, request_id, session)
    except approval_svc.ApprovalError as exc:
        raise HTTPException(409, exc.reason) from exc


async def _approve(
    conn: asyncpg.Connection, request_id: str, approval_id: UUID, session: dict
) -> None:
    """Record the decision and its audit entry together."""
    async with conn.transaction():
        try:
            approved = await approval_svc.approve(
                conn,
                request_id=request_id,
                approval_id=str(approval_id),
                approver_staff_id=session["staff_id"],
                approver_roles=session["roles"],
            )
        except approval_svc.ApprovalError as exc:
            raise HTTPException(409, exc.reason) from exc
        await append_audit(
            conn,
            actor_role=session["role"],
            actor_id=session["staff_id"],
            action=f"Approved payout for {request_id}",
            target_hash=request_id,
            metadata={
                "recipient": approved["recipient"],
                "amount_pence": approved["amount_pence"],
            },
        )


@router.post("/{request_id}/request")
async def request_payout_approval(
    request_id: str,
    body: RequestBody,
    session: dict = Depends(require_fulfilment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Ask for a payout, or change one that has not been paid.

    A change of recipient, amount or method cancels any approval already given.
    """
    from mtc.routes.institutional import resolve_last_transfer

    await resolve_last_transfer(conn, request_id, session)
    try:
        async with conn.transaction():
            result = await approval_svc.request_approval(
                conn,
                request_id=request_id,
                requested_by=session["staff_id"],
                method=body.method,
                institution_id=str(body.institution_id) if body.institution_id else None,
                partner_name=body.partner_name,
                partner_type=body.partner_type,
                note=body.note,
            )
            await append_audit(
                conn,
                actor_role=session["role"],
                actor_id=session["staff_id"],
                action=f"Changed the payout for {request_id}; earlier approval cancelled"
                if result["cancelled_earlier_approval"]
                else f"Requested payout approval for {request_id}",
                target_hash=request_id,
                metadata={
                    "method": body.method,
                    "recipient": result["recipient"],
                    "amount_pence": result["amount_pence"],
                },
            )
    except LookupError as exc:
        raise HTTPException(404, "Request not found") from exc
    except approval_svc.ApprovalError as exc:
        raise HTTPException(409, exc.reason) from exc
    return result


@router.post("/{request_id}/approve")
async def approve_payout(
    request_id: str,
    body: ApproveBody,
    session: dict = Depends(require_approver),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Approve, then do whatever the payout's method calls for.

    A settlement is approved and recorded in one transaction, so a payout that
    cannot be recorded stays pending instead of being left half done.
    """
    record = await approval_svc.get_approval(conn, request_id)
    method = record["method"] if record else None
    if method == "transfer":
        return await approve_and_disburse(request_id, body, session, conn)
    await _cancel_if_changed(conn, request_id, session)
    if method in ("kplc_token", "voucher"):
        await _approve(conn, request_id, body.approval_id, session)
        return {"approval": "approved", "dispatch": None}

    try:
        async with conn.transaction():
            await _approve(conn, request_id, body.approval_id, session)
            dispatch = await dispatch_pool_request(
                conn,
                request_id=request_id,
                staff_id=session["staff_id"],
                actor_role=session["role"],
            )
    except DispatchConflict as exc:
        raise HTTPException(409, f"Not approved, dispatch failed: {exc.reason}") from exc
    except LookupError as exc:
        raise HTTPException(404, "Request not found") from exc
    return {"approval": "approved", "dispatch": dispatch}


@router.post("/{request_id}/approve-and-disburse")
async def approve_and_disburse(
    request_id: str,
    body: ApproveBody,
    session: dict = Depends(require_approver),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Approve and send by Paystack transfer to the institution that was named.

    The transfer is an outside call, so the approval is kept if it fails and the
    approver can retry with /admin/institutional-payments/{id}/disburse.
    """
    from mtc.routes.institutional import disburse_institutional_via_paystack

    record = await approval_svc.get_approval(conn, request_id)
    if record and record["method"] != "transfer":
        raise HTTPException(409, "This payout was not requested as a transfer")
    await _cancel_if_changed(conn, request_id, session)
    await _approve(conn, request_id, body.approval_id, session)
    try:
        result = await disburse_institutional_via_paystack(
            request_id=request_id,
            institution_id=None,
            session=session,
            conn=conn,
        )
    except HTTPException as exc:
        raise HTTPException(
            exc.status_code, f"Approved but disbursement failed: {exc.detail}"
        ) from exc
    return {"approval": "approved", "disbursement": result}


@router.post("/{request_id}/reject")
async def reject_payout(
    request_id: str,
    body: RejectBody,
    session: dict = Depends(require_approver),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        async with conn.transaction():
            result = await approval_svc.reject(
                conn,
                request_id=request_id,
                approval_id=str(body.approval_id),
                rejector_staff_id=session["staff_id"],
                reason=body.reason,
            )
            await append_audit(
                conn,
                actor_role=session["role"],
                actor_id=session["staff_id"],
                action=f"Rejected payout for {request_id}: {body.reason}",
                target_hash=request_id,
            )
    except approval_svc.ApprovalError as exc:
        raise HTTPException(409, exc.reason) from exc
    return result


@router.get("/pending")
async def list_pending_payouts(
    session: dict = Depends(require_approver),
    conn: asyncpg.Connection = Depends(get_conn),
):
    pending = await approval_svc.list_pending(conn)
    return {
        "pending": [
            {
                **p,
                "can_approve": approval_svc.can_approve(
                    amount_pence=p["amount_pence"],
                    requested_by=p["requested_by"],
                    staff_id=session["staff_id"],
                    roles=session["roles"],
                ),
                "is_mine": p["requested_by"] == session["staff_id"],
            }
            for p in pending
        ],
        "unsent_transfers": await approval_svc.list_unsent_transfers(
            conn, session["staff_id"]
        ),
    }


@router.get("/{request_id}")
async def get_payout_approval(
    request_id: str,
    session: dict = Depends(require_approver),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await approval_svc.get_approval(conn, request_id)
    if row is None:
        raise HTTPException(404, "No approval record for this request")
    return row

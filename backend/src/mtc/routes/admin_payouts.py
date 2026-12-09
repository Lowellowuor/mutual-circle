"""Payout approval endpoints."""
import logging

import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from mtc.audit.log import append_audit
from mtc.auth.deps import require_role
from mtc.db.main import get_conn
from mtc.payouts import approval as approval_svc

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin/payouts", tags=["admin-payouts"])
require_fulfilment = require_role("fulfilment")

class RequestBody(BaseModel):
    note: str = Field(default="", max_length=500)
    institution_id: str | None = None

class RejectBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)

@router.post("/{request_id}/request")
async def request_payout_approval(request_id: str, body: RequestBody, session: dict = Depends(require_fulfilment), conn: asyncpg.Connection = Depends(get_conn)):
    try:
        result = await approval_svc.request_approval(
            conn, request_id=request_id, requested_by=session["staff_id"],
            metadata={"note": body.note, "institution_id": body.institution_id or ""},
        )
    except LookupError: raise HTTPException(404, "Request not found")
    except approval_svc.ApprovalError as exc: raise HTTPException(409, exc.reason)

    await append_audit(conn, actor_role="fulfilment", actor_id=session["staff_id"],
        action=f"Requested payout approval for {request_id}", target_hash=request_id)
    return result

@router.post("/{request_id}/approve")
async def approve_payout(request_id: str, session: dict = Depends(require_fulfilment), conn: asyncpg.Connection = Depends(get_conn)):
    from mtc.admin.dispatch import DispatchConflict, dispatch_pool_request
    try:
        await approval_svc.approve(conn, request_id=request_id, approver_staff_id=session["staff_id"])
    except approval_svc.ApprovalError as exc: raise HTTPException(409, exc.reason)

    try:
        dispatch = await dispatch_pool_request(conn, request_id=request_id, staff_id=session["staff_id"])
    except DispatchConflict as exc: raise HTTPException(409, f"Approval recorded but dispatch failed: {exc.reason}")
    except Exception: raise HTTPException(500, "Approval recorded but dispatch failed")

    return {"approval": "approved", "dispatch": dispatch}

@router.post("/{request_id}/approve-and-disburse")
async def approve_and_disburse(request_id: str, session: dict = Depends(require_fulfilment), conn: asyncpg.Connection = Depends(get_conn)):
    from mtc.routes.institutional import disburse_institutional_via_paystack
    try:
        await approval_svc.approve(conn, request_id=request_id, approver_staff_id=session["staff_id"])
    except approval_svc.ApprovalError as exc: raise HTTPException(409, exc.reason)

    try:
        res = await disburse_institutional_via_paystack(request_id=request_id, session=session, conn=conn)
    except Exception as exc:
        raise HTTPException(500, f"Approved but disbursement failed: {exc}")

    return {"approval": "approved", "disbursement": res}

@router.post("/{request_id}/reject")
async def reject_payout(request_id: str, body: RejectBody, session: dict = Depends(require_fulfilment), conn: asyncpg.Connection = Depends(get_conn)):
    try: result = await approval_svc.reject(conn, request_id=request_id, rejector_staff_id=session["staff_id"], reason=body.reason)
    except approval_svc.ApprovalError as exc: raise HTTPException(409, exc.reason)
    return result


@router.get("/pending")
async def list_pending_payouts(
    session: dict = Depends(require_fulfilment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return {"pending": await approval_svc.list_pending(conn)}


@router.get("/{request_id}")
async def get_payout_approval(
    request_id: str,
    session: dict = Depends(require_fulfilment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await approval_svc.get_approval(conn, request_id)
    if row is None:
        raise HTTPException(404, "No approval record for this request")
    return row

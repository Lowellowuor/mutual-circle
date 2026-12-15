"""Audit role endpoints — OCR, flags, log, CSV export."""

from datetime import datetime
from pathlib import Path

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from mtc.admin.evidence import (
    EvidenceConflict,
    approve_evidence,
    list_evidence_queue,
    reject_evidence,
)
from mtc.admin.export import export_audit_csv
from mtc.admin.flags import (
    FlagConflict,
    clear_false_positive,
    list_flags,
    route_to_tier4,
)
from mtc.admin.ocr import OcrConflict, complete_ocr, list_ocr_queue
from mtc.audit.log import append_audit, list_audit
from mtc.auth.deps import require_role
from mtc.config import settings
from mtc.db.main import get_conn
from mtc.ledger.reconcile import reconcile
from mtc.storage.evidence import load_decrypted_evidence

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_EVIDENCE_DIR = _BACKEND_ROOT / settings.evidence_storage_dir

router = APIRouter(prefix="/audit", tags=["audit"])
require_audit = require_role("audit")


@router.get("/ocr-queue")
async def ocr_queue(
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return {"requests": await list_ocr_queue(conn)}


@router.post("/ocr/{request_id}/complete")
async def complete_ocr_route(
    request_id: str,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        return await complete_ocr(
            conn, request_id=request_id, staff_id=session["staff_id"]
        )
    except LookupError:
        raise HTTPException(404, "Request not found")
    except OcrConflict as e:
        raise HTTPException(409, detail=e.reason)


@router.get("/flags")
async def flags(
    status: str | None = None,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return {"flags": await list_flags(conn, status=status)}


@router.post("/flags/{flag_id}/route-tier4")
async def route_flag(
    flag_id: str,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        return await route_to_tier4(conn, flag_id=flag_id, staff_id=session["staff_id"])
    except LookupError:
        raise HTTPException(404, "Flag not found")
    except FlagConflict as e:
        raise HTTPException(409, detail=e.reason)


class ClearFlagBody(BaseModel):
    note: str = Field(..., min_length=1, max_length=500)


@router.post("/flags/{flag_id}/clear")
async def clear_flag(
    flag_id: str,
    body: ClearFlagBody,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        return await clear_false_positive(
            conn,
            flag_id=flag_id,
            staff_id=session["staff_id"],
            note=body.note,
        )
    except LookupError:
        raise HTTPException(404, "Flag not found")
    except FlagConflict as e:
        raise HTTPException(409, detail=e.reason)


@router.get("/log")
async def log(
    limit: int = Query(100, ge=1, le=1000),
    before: datetime | None = None,
    actor_role: str | None = Query(None, max_length=20),
    search: str | None = Query(None, max_length=80),
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return {
        "entries": await list_audit(
            conn, limit=limit, before=before, actor_role=actor_role, search=search or None
        )
    }


@router.get("/export.csv")
async def export_csv(
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    csv_text = await export_audit_csv(conn, staff_id=session["staff_id"])
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="mutual-circle-audit-log.csv"'
        },
    )


# ═══════════════════════════════════════════════════════════════════════════
# Tier 2 photo evidence review (R.U.T.H 4.3 fallback path)
# ═══════════════════════════════════════════════════════════════════════════


@router.get("/evidence-queue")
async def evidence_queue_route(
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return {"requests": await list_evidence_queue(conn)}


@router.get("/evidence/{request_id}/photo")
async def evidence_photo_route(
    request_id: str,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await conn.fetchrow(
        "SELECT evidence_photo_path FROM requests WHERE id = $1",
        request_id,
    )
    if row is None:
        raise HTTPException(404, "Request not found")
    if not row["evidence_photo_path"]:
        raise HTTPException(404, "No evidence photo for this request")
    try:
        data, media_type = load_decrypted_evidence(row["evidence_photo_path"])
    except FileNotFoundError:
        raise HTTPException(404, "Evidence file missing on disk")
    await append_audit(
        conn,
        actor_role=session["role"],
        actor_id=session["staff_id"],
        action=f"Viewed evidence for {request_id}",
        target_hash=request_id,
    )
    return Response(content=data, media_type=media_type)


@router.post("/evidence/{request_id}/approve")
async def evidence_approve_route(
    request_id: str,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        return await approve_evidence(
            conn,
            request_id=request_id,
            staff_id=session["staff_id"],
        )
    except LookupError:
        raise HTTPException(404, "Request not found")
    except EvidenceConflict as e:
        raise HTTPException(409, detail=e.reason)


class RejectEvidenceBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


@router.post("/evidence/{request_id}/reject")
async def evidence_reject_route(
    request_id: str,
    body: RejectEvidenceBody,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        return await reject_evidence(
            conn,
            request_id=request_id,
            staff_id=session["staff_id"],
            reason=body.reason,
        )
    except LookupError:
        raise HTTPException(404, "Request not found")
    except EvidenceConflict as e:
        raise HTTPException(409, detail=e.reason)


@router.get("/reconcile")
async def reconcile_endpoint(
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Double-entry ledger reconciliation report.

    Returns the accounting identity check: SUM(postings) == 0 and the
    derived cash position. reconciled=True means the ledger is sound.
    """
    return await reconcile(conn)

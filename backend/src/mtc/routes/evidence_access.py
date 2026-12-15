"""Signed URL endpoint for S3-stored evidence. Audit role only."""
import logging

import asyncpg
from fastapi import APIRouter, Depends, HTTPException

from mtc.audit.log import append_audit
from mtc.auth.deps import require_role
from mtc.config import settings
from mtc.db.main import get_conn
from mtc.storage.backends import get_backend

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/audit/evidence", tags=["audit-evidence"])
require_audit = require_role("audit")


@router.get("/{request_id}/signed-url")
async def get_evidence_signed_url(
    request_id: str,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Mint a short-lived URL for viewing evidence stored in S3.

    Returns 404 if the request has no evidence, or if evidence is stored
    locally (legacy path - use the existing local viewer instead).
    Returns 500 if the storage backend is misconfigured.
    """
    row = await conn.fetchrow(
        "SELECT evidence_storage_key, evidence_photo_path "
        "FROM requests WHERE id = $1",
        request_id,
    )
    if row is None:
        raise HTTPException(404, "Request not found")

    if not row["evidence_storage_key"]:
        if row["evidence_photo_path"]:
            raise HTTPException(
                404,
                "Evidence is stored locally (legacy). Use the existing "
                "admin evidence viewer, not the signed-URL endpoint.",
            )
        raise HTTPException(404, "No evidence uploaded for this request")

    try:
        backend = get_backend()
        url = backend.signed_url(
            row["evidence_storage_key"],
            expires_in=settings.evidence_signed_url_ttl,
        )
    except RuntimeError as exc:
        logger.error("Signed URL failed for %s: %s", request_id, exc)
        raise HTTPException(500, f"Storage not configured: {exc}")

    logger.info(
        "Signed URL issued for request=%s by=%s ttl=%ds",
        request_id, session.get("staff_id"), settings.evidence_signed_url_ttl,
    )
    await append_audit(
        conn,
        actor_role=session["role"],
        actor_id=session["staff_id"],
        action=f"Opened evidence link for {request_id}",
        target_hash=request_id,
    )
    return {
        "request_id": request_id,
        "signed_url": url,
        "expires_in_seconds": settings.evidence_signed_url_ttl,
    }
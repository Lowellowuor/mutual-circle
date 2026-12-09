"""Finance reconciliation and refund handling."""
import csv
import io
import logging

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from mtc.auth.deps import require_role
from mtc.db.main import get_conn

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["admin-finance"])
require_audit = require_role("audit")

class RefundBody(BaseModel):
    reference: str

@router.get("/reconcile/export")
async def export_reconciliation(
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    rows = await conn.fetch("SELECT * FROM ledger_postings ORDER BY created_at ASC")
    
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "entry_id", "account_code", "amount_pence", "created_at"])
    
    for r in rows:
        writer.writerow([
            str(r["id"]), str(r["entry_id"]), 
            r["account_code"], r["amount_pence"], 
            r["created_at"].isoformat()
        ])
        
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="reconciliation.csv"'},
    )

@router.post("/payments/refund")
async def process_refund(
    body: RefundBody,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    payment = await conn.fetchrow(
        "SELECT * FROM paystack_payments WHERE reference = $1 AND status = 'paid'", 
        body.reference
    )
    if not payment:
        raise HTTPException(404, "Paid payment not found for this reference")
        
    # Safe guard: Refunds require complex double-entry reversals.
    # We block automated execution until the reversal logic is thoroughly tested.
    logger.warning("Refund requested for %s by %s. Manual processing required.", 
                   body.reference, session.get("staff_id"))
    raise HTTPException(
        501, 
        "Refund validated, but ledger reversal must be handled manually by engineering for now."
    )

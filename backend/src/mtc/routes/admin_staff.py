"""Legacy ID + PIN staff records. Development and test only.

Real accounts are managed by an admin through routes/console_staff.py.
"""
import logging

import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from mtc.audit.log import append_audit
from mtc.auth import staff_db
from mtc.auth.deps import require_role
from mtc.auth.staff import hash_pin, require_legacy_logins
from mtc.db.main import get_conn

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/admin/staff",
    tags=["admin-staff"],
    dependencies=[Depends(require_legacy_logins)],
)
require_audit = require_role("audit")

class CreateStaffBody(BaseModel):
    staff_id: str = Field(..., min_length=3, max_length=50)
    name: str = Field(..., min_length=2, max_length=100)
    role: str = Field(..., pattern="^(enrolment|fulfilment|audit)$")
    pin: str = Field(..., min_length=4, max_length=10)

class UpdateStaffBody(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=100)
    pin: str | None = Field(None, min_length=4, max_length=10)
    active: bool | None = None

@router.get("")
async def list_staff(
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    rows = await staff_db.list_staff(conn)
    return {
        "staff": [
            {
                "id": str(r["id"]),
                "staff_id": r["staff_id"],
                "name": r["name"],
                "role": r["role"],
                "active": r["active"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]
    }

@router.post("")
async def create_staff(
    body: CreateStaffBody,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    existing = await staff_db.get_staff_by_id(conn, body.staff_id)
    if existing:
        raise HTTPException(409, "Staff ID already exists")
    row = await staff_db.create_staff(
        conn, 
        staff_id=body.staff_id, 
        name=body.name, 
        role=body.role, 
        pin_hash=hash_pin(body.pin)
    )
    await append_audit(
        conn,
        actor_role=session["role"],
        actor_id=session["staff_id"],
        action=f"Created legacy staff record {row['staff_id']}",
    )
    logger.info(f"Staff created: {row['staff_id']} by {session['staff_id']}")
    return {"id": str(row["id"]), "staff_id": row["staff_id"]}

@router.patch("/{staff_id}")
async def update_staff(
    staff_id: str,
    body: UpdateStaffBody,
    session: dict = Depends(require_audit),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await staff_db.get_staff_by_id(conn, staff_id)
    if not row:
        raise HTTPException(404, "Staff not found")
    
    pin_hash = hash_pin(body.pin) if body.pin else None
    
    await staff_db.update_staff(
        conn,
        id=str(row["id"]),
        name=body.name,
        pin_hash=pin_hash,
        active=body.active,
    )
    await append_audit(
        conn,
        actor_role=session["role"],
        actor_id=session["staff_id"],
        action=f"Updated legacy staff record {row['staff_id']}",
    )
    logger.warning(f"Staff updated: {staff_id} by {session['staff_id']}")
    return {"status": "updated"}

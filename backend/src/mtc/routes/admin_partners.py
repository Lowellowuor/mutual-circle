"""Partner onboarding and key management. Enrolment role.

Partners authenticate via v2 HMAC (X-Partner-Id, X-Key-Id, X-Timestamp,
X-Nonce, X-Signature). Keys are issued by `issue_partner_key()` in
mtc.auth.partner_signing and stored in the `partner_keys` table.

Rotation model:
    - Rotate issues a new key.
    - Old keys get a 7-day grace expiry (expires_at = now() + 7 days).
    - Partner has 7 days to switch. After that, old keys auto-reject.

Revoke model:
    - Partner row: active = false (blocks new auth via partner_active check)
    - All keys: revoked_at = now() (immediate rejection)

This is the safe pattern: rotation degrades gracefully, revocation is
instant and total.
"""
import logging
import secrets

import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from mtc.audit.log import append_audit
from mtc.auth.deps import require_role
from mtc.auth.partner_signing import issue_partner_key
from mtc.db.main import get_conn

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin/partners", tags=["admin-partners"])
require_enrolment = require_role("enrolment")

ROTATION_GRACE_DAYS = 7


class CreatePartnerBody(BaseModel):
    partner_id: str = Field(..., min_length=2, max_length=40, pattern=r"^[A-Z0-9_-]+$")
    name: str = Field(..., min_length=2, max_length=100)
    type: str = Field(..., pattern="^(retail|locker|institution)$")
    contact_email: str | None = Field(None, max_length=254)


class UpdatePartnerBody(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=100)
    contact_email: str | None = Field(None, max_length=254)
    active: bool | None = None


@router.get("")
async def list_partners(
    session: dict = Depends(require_enrolment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """List all partners with key status."""
    rows = await conn.fetch(
        """SELECT p.id, p.name, p.type, p.contact_email, p.active, p.created_at,
                  COUNT(DISTINCT pk.key_id) FILTER (
                      WHERE pk.active AND pk.revoked_at IS NULL
                  ) AS active_keys,
                  MAX(pk.created_at) AS newest_key_at
           FROM partners p
           LEFT JOIN partner_keys pk ON pk.partner_id = p.id
           GROUP BY p.id, p.name, p.type, p.contact_email, p.active, p.created_at
           ORDER BY p.created_at DESC"""
    )
    return {
        "partners": [
            {
                "id": r["id"],
                "name": r["name"],
                "type": r["type"],
                "contact_email": r["contact_email"],
                "active": r["active"],
                "created_at": r["created_at"].isoformat(),
                "active_keys": int(r["active_keys"] or 0),
                "newest_key_at": r["newest_key_at"].isoformat() if r["newest_key_at"] else None,
            }
            for r in rows
        ]
    }


@router.post("")
async def create_partner(
    body: CreatePartnerBody,
    session: dict = Depends(require_enrolment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Create a partner and issue their first v2 HMAC key.

    The returned secret_material is shown ONCE and cannot be retrieved again.
    """
    async with conn.transaction():
        existing = await conn.fetchrow("SELECT id FROM partners WHERE id = $1", body.partner_id)
        if existing:
            raise HTTPException(409, f"Partner '{body.partner_id}' already exists")

        # api_key is legacy-only; populated to satisfy NOT NULL constraint.
        # v2 HMAC partners never use it.
        legacy_placeholder = f"legacy-{secrets.token_hex(16)}"

        await conn.execute(
            """INSERT INTO partners (id, name, type, contact_email, api_key, active)
               VALUES ($1, $2, $3, $4, $5, TRUE)""",
            body.partner_id, body.name, body.type, body.contact_email, legacy_placeholder,
        )

        key_id, secret_material = await issue_partner_key(conn, partner_id=body.partner_id)

    await append_audit(
        conn,
        actor_role="enrolment",
        actor_id=session["staff_id"],
        action=f"Created partner '{body.partner_id}' with key {key_id}",
        target_hash=body.partner_id,
        metadata={"type": body.type, "key_id": key_id},
    )
    logger.info(
        "Partner created: %s (%s) by %s, key=%s",
        body.partner_id, body.type, session["staff_id"], key_id,
    )

    return {
        "partner_id": body.partner_id,
        "name": body.name,
        "type": body.type,
        "key_id": key_id,
        "secret_material": secret_material,
        "warning": "Store secret_material securely. It cannot be retrieved again.",
    }


@router.patch("/{partner_id}")
async def update_partner(
    partner_id: str,
    body: UpdatePartnerBody,
    session: dict = Depends(require_enrolment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await conn.fetchrow("SELECT id FROM partners WHERE id = $1", partner_id)
    if row is None:
        raise HTTPException(404, "Partner not found")

    sets = []
    args: list[str | bool] = [partner_id]
    i = 2
    if body.name is not None:
        sets.append(f"name = ${i}")
        args.append(body.name)
        i += 1
    if body.contact_email is not None:
        sets.append(f"contact_email = ${i}")
        args.append(body.contact_email)
        i += 1
    if body.active is not None:
        sets.append(f"active = ${i}")
        args.append(body.active)
        i += 1

    if not sets:
        raise HTTPException(400, "No fields to update")

    await conn.execute(
        f"UPDATE partners SET {', '.join(sets)} WHERE id = $1", *args
    )
    await append_audit(
        conn, actor_role="enrolment", actor_id=session["staff_id"],
        action=f"Updated partner '{partner_id}'", target_hash=partner_id,
        metadata={k: v for k, v in body.model_dump().items() if v is not None},
    )
    return {"partner_id": partner_id, "updated": True}


@router.post("/{partner_id}/rotate")
async def rotate_partner_key(
    partner_id: str,
    session: dict = Depends(require_enrolment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Issue a new key and set old keys to expire in ROTATION_GRACE_DAYS days.

    Old keys continue to work during the grace window so the partner can
    deploy the new key without downtime. After the window, old keys auto-reject.
    """
    row = await conn.fetchrow(
        "SELECT id, active FROM partners WHERE id = $1", partner_id
    )
    if row is None:
        raise HTTPException(404, "Partner not found")
    if not row["active"]:
        raise HTTPException(409, "Cannot rotate keys for an inactive partner")

    async with conn.transaction():
        # Issue new key first
        key_id, secret_material = await issue_partner_key(conn, partner_id=partner_id)

        # Set old keys (not the new one, not already-revoked) to expire in grace period
        await conn.execute(
            """UPDATE partner_keys
               SET expires_at = now() + make_interval(days => $3)
               WHERE partner_id = $1
                 AND key_id != $2
                 AND revoked_at IS NULL
                 AND (expires_at IS NULL OR expires_at > now() + make_interval(days => $3))""",
            partner_id, key_id, ROTATION_GRACE_DAYS,
        )

    await append_audit(
        conn, actor_role="enrolment", actor_id=session["staff_id"],
        action=f"Rotated key for partner '{partner_id}' -> {key_id}",
        target_hash=partner_id,
        metadata={"new_key_id": key_id, "grace_days": ROTATION_GRACE_DAYS},
    )
    logger.warning(
        "Partner key rotated: %s by %s new_key=%s",
        partner_id, session["staff_id"], key_id,
    )

    return {
        "partner_id": partner_id,
        "new_key_id": key_id,
        "new_secret_material": secret_material,
        "old_keys_grace_days": ROTATION_GRACE_DAYS,
        "warning": "Store new_secret_material securely. Old keys expire in grace_days.",
    }


@router.post("/{partner_id}/revoke")
async def revoke_partner(
    partner_id: str,
    session: dict = Depends(require_enrolment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Deactivate a partner and revoke all their keys immediately."""
    row = await conn.fetchrow(
        "SELECT id, name, active FROM partners WHERE id = $1", partner_id
    )
    if row is None:
        raise HTTPException(404, "Partner not found")

    async with conn.transaction():
        await conn.execute(
            "UPDATE partners SET active = FALSE WHERE id = $1", partner_id
        )
        keys_revoked = await conn.fetchval(
            """WITH r AS (
                 UPDATE partner_keys
                 SET revoked_at = now(), active = FALSE
                 WHERE partner_id = $1 AND revoked_at IS NULL
                 RETURNING 1
               ) SELECT COUNT(*) FROM r""",
            partner_id,
        )

    await append_audit(
        conn, actor_role="enrolment", actor_id=session["staff_id"],
        action=f"Revoked partner '{partner_id}' (keys revoked: {keys_revoked})",
        target_hash=partner_id,
        metadata={"keys_revoked": int(keys_revoked or 0)},
    )
    logger.warning(
        "Partner revoked: %s by %s (keys_revoked=%d)",
        partner_id, session["staff_id"], int(keys_revoked or 0),
    )

    return {
        "partner_id": partner_id,
        "active": False,
        "keys_revoked": int(keys_revoked or 0),
    }


@router.get("/{partner_id}/keys")
async def list_partner_keys(
    partner_id: str,
    session: dict = Depends(require_enrolment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """List all keys for a partner. Secret material is NEVER returned."""
    row = await conn.fetchrow("SELECT id FROM partners WHERE id = $1", partner_id)
    if row is None:
        raise HTTPException(404, "Partner not found")

    rows = await conn.fetch(
        """SELECT key_id, active, created_at, expires_at, revoked_at
           FROM partner_keys WHERE partner_id = $1
           ORDER BY created_at DESC""",
        partner_id,
    )
    return {
        "partner_id": partner_id,
        "keys": [
            {
                "key_id": r["key_id"],
                "active": r["active"],
                "created_at": r["created_at"].isoformat(),
                "expires_at": r["expires_at"].isoformat() if r["expires_at"] else None,
                "revoked_at": r["revoked_at"].isoformat() if r["revoked_at"] else None,
            }
            for r in rows
        ],
    }

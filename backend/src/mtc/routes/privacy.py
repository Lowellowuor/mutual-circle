"""Kenya Data Protection Act (ODPC) subject-rights endpoints."""

import asyncpg
from fastapi import APIRouter, Depends, HTTPException

from mtc.audit.log import append_audit
from mtc.auth.erasure import erase_personal_rows, erase_photos, lock_for_erasure
from mtc.auth.requester import require_requester
from mtc.db.main import get_conn
from mtc.db.rls import requester_rls_scope, system_rls_scope

router = APIRouter(prefix="/privacy", tags=["privacy"])

_IN_FLIGHT_STATUSES = ("verified", "disbursing", "submitted_to_partner")


async def _require_token(x_token: str = Header(..., alias="X-Token")) -> str:
    if not is_valid_token_format(x_token):
        raise HTTPException(401, "Invalid token format")
    return x_token


@router.get("/export")
async def export_subject_data(
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """ODPC Right of Access: export all records associated with the requester's token."""
    household = await conn.fetchrow(
        "SELECT household_size, declared_at, updated_at FROM household_declarations WHERE token_hash = $1",
        token,
    )
    async with requester_rls_scope(conn, token):
        profile = await conn.fetchrow(
            """SELECT nickname, area, main_need, consented_at, registered_at
               FROM requester_profiles WHERE token_hash = $1""",
            token,
        )
        requests_rows = await conn.fetch(
            """SELECT id, type, category, amount_pence, tier, status, created_at, updated_at
               FROM requests WHERE token_hash = $1 ORDER BY created_at ASC""",
            token,
        )
        notif_rows = await conn.fetch(
            """SELECT id, request_id, template, content, status, created_at, sent_at
               FROM notifications WHERE token_hash = $1 ORDER BY created_at ASC""",
            token,
        )
        voucher_rows = await conn.fetch(
            """SELECT v.id, v.partner_name, v.partner_type, v.max_value_pence, v.status, v.expires_at, v.created_at
               FROM vouchers v
               JOIN requests r ON r.id = v.request_id
               WHERE r.token_hash = $1
               ORDER BY v.created_at ASC""",
            token,
        )

    return {
        "subject_token_hash": token,
        "profile": (
            {
                "nickname": profile["nickname"],
                "area": profile["area"],
                "main_need": profile["main_need"],
                "consented_at": profile["consented_at"].isoformat()
                if profile["consented_at"]
                else None,
                "registered_at": profile["registered_at"].isoformat()
                if profile["registered_at"]
                else None,
            }
            if profile
            else None
        ),
        "household": (
            {
                "household_size": household["household_size"],
                "declared_at": household["declared_at"].isoformat(),
                "updated_at": household["updated_at"].isoformat(),
            }
            if household
            else None
        ),
        "requests": [
            {
                "id": str(r["id"]),
                "type": r["type"],
                "category": r["category"],
                "amount_pence": r["amount_pence"],
                "tier": r["tier"],
                "status": r["status"],
                "created_at": r["created_at"].isoformat(),
                "updated_at": r["updated_at"].isoformat(),
            }
            for r in requests_rows
        ],
        "notifications": [
            {
                "id": str(n["id"]),
                "request_id": str(n["request_id"]) if n["request_id"] else None,
                "template": n["template"],
                "content": n["content"],
                "status": n["status"],
                "created_at": n["created_at"].isoformat(),
                "sent_at": n["sent_at"].isoformat() if n["sent_at"] else None,
            }
            for n in notif_rows
        ],
        "vouchers": [
            {
                "id": str(v["id"]),
                "partner_name": v["partner_name"],
                "partner_type": v["partner_type"],
                "max_value_pence": v["max_value_pence"],
                "status": v["status"],
                "expires_at": v["expires_at"].isoformat(),
                "created_at": v["created_at"].isoformat(),
            }
            for v in voucher_rows
        ],
    }


@router.post("/erase")
async def erase_subject_data(
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """ODPC Right to Erasure: purge mutable PII/notifications while preserving immutable ledger entries."""
    async with requester_rls_scope(conn, token):
        active_count = await conn.fetchval(
            """SELECT count(*) FROM requests
               WHERE token_hash = $1 AND status = ANY($2::text[])""",
            token,
            list(_IN_FLIGHT_STATUSES),
        )
    if active_count and int(active_count) > 0:
        raise HTTPException(
            409,
            "Cannot erase subject records while a verified or dispatched request is in flight",
        )

    async with conn.transaction():
        await lock_for_erasure(conn, token, _IN_FLIGHT_STATUSES)
        photos = await erase_personal_rows(conn, token)
        async with requester_rls_scope(conn, token):
            del_notifs = await conn.execute(
                "DELETE FROM notifications WHERE token_hash = $1", token
            )
        del_hh = await conn.execute(
            "DELETE FROM household_declarations WHERE token_hash = $1", token
        )
        del_mi = await conn.execute(
            "DELETE FROM match_interests WHERE token_hash = $1", token
        )

        # Anonymising moves the rows out of the requester's ownership, which the
        # requester policy forbids by design, so this one step is system work.
        async with system_rls_scope(conn):
            # The account paid is often the person's own meter or admission number.
            await conn.execute(
                """UPDATE payout_approvals
                   SET recipient_details = recipient_details || '{"account_number": null}'::jsonb
                   WHERE recipient_details IS NOT NULL
                     AND request_id IN (SELECT id FROM requests WHERE token_hash = $1)""",
                token,
            )
            anon_reqs = await conn.execute(
                """UPDATE requests
                   SET token_hash = 'REDACTED',
                       metadata = (metadata - 'raw_object_id' - 'evidence_path' - 'pin') || '{"erased": true}'::jsonb,
                       updated_at = now()
                   WHERE token_hash = $1""",
                token,
            )

        await append_audit(
            conn,
            actor_role="system",
            actor_id="odpc-subject-erasure",
            action="ODPC erasure completed",
            target_hash=token,
        )

    erase_photos(photos)
    return {
        "ok": True,
        "erased_notifications": int(del_notifs.split()[-1]),
        "erased_household": int(del_hh.split()[-1]),
        "erased_match_interests": int(del_mi.split()[-1]),
        "anonymized_requests": int(anon_reqs.split()[-1]),
    }

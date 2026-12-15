"""Requester routes — token-authenticated via X-Token header."""

import logging
import re
from pathlib import Path as FilePath
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, File, Header, HTTPException, Path, UploadFile
from pydantic import BaseModel, Field, model_validator

from mtc import idempotency
from mtc.auth.requester import require_requester
from mtc.config import settings
from mtc.db.main import get_conn
from mtc.db.rls import requester_rls_scope
from mtc.passwords import verify_secret
from mtc.rate_limit.counter import RateLimitExceeded, consume_quota
from mtc.requests_.lifecycle import (
    WithdrawNotAllowed,
    get_request,
    list_requests,
    request_exists,
    withdraw_request,
)
from mtc.requests_.pickups import get_locker
from mtc.requests_.pool import BillCooldownError, create_pool
from mtc.requests_.swap import SwapCooldownError, check_swap_cooldown, create_swap
from mtc.storage.evidence import (
    load_decrypted_evidence,
    read_and_validate_evidence,
    store_encrypted_evidence,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/requests", tags=["requests"])

# Anything that is not a UUID is a 422 here rather than a database error.
RequestId = Annotated[str, Path(pattern=r"^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$")]


async def _raise_not_owned(conn: asyncpg.Connection, request_id: str) -> None:
    """403 for another requester's request, 404 for one that does not exist."""
    if await request_exists(conn, request_id):
        raise HTTPException(403, "Not your request")
    raise HTTPException(404, "Request not found")


async def _mark_collected(
    conn: asyncpg.Connection, request_id: str, token: str
) -> None:
    """Collect the requester's own request and settle its pledge atomically."""
    async with conn.transaction():
        async with requester_rls_scope(conn, token):
            await conn.execute(
                "UPDATE requests SET status = 'collected', updated_at = now() "
                "WHERE id = $1 AND token_hash = $2",
                request_id,
                token,
            )
        await _settle_pledge_for_request(conn, request_id)


class SwapBody(BaseModel):
    bundle_category: str = Field(..., min_length=1, max_length=80)
    locker_location: str = Field(..., min_length=1, max_length=80)
    # Optional. A locker from GET /lockers; it then decides the location.
    locker_id: str | None = Field(None, min_length=1, max_length=40)
    # Optional. Who this bundle is for. Saved as the household size.
    household_size: int | None = Field(None, ge=1, le=20)


class PoolBody(BaseModel):
    category: str = Field(..., pattern="^(utility|school_fee|hospital_invoice)$")
    hashed_object_id: str = Field(..., min_length=3, max_length=64)
    amount_pence: int = Field(..., gt=0, le=100_000_000)
    # Optional. The school or hospital, as the requester wrote it.
    institution: str | None = Field(None, min_length=2, max_length=80)

    @model_validator(mode="after")
    def _validate_object_format(self):
        # R.U.T.H 4.3: object-level verification. Format check per
        # category so a client can't submit 'hello' as a meter number.
        # Real existence + unpaid + amount match is a downstream check
        # (spec 8 item 2 — external lookup unconfirmed; fallback is
        # photo + automated plausibility).
        patterns = {
            "utility": r"^\d{8,12}$",
            "school_fee": r"^(?=.*[A-Z0-9])[A-Z0-9/-]{3,20}$",
            "hospital_invoice": r"^(?=.*[A-Z0-9])[A-Z0-9/-]{3,20}$",
        }
        pattern = patterns[self.category]
        if not re.fullmatch(pattern, self.hashed_object_id):
            raise ValueError(
                f"Invalid object ID format for {self.category}. "
                f"Expected pattern: {pattern}"
            )
        return self


@router.post("/swap")
async def create_swap_route(
    body: SwapBody,
    token: str = Depends(require_requester),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    conn: asyncpg.Connection = Depends(get_conn),
):
    cached = await idempotency.check_or_claim(conn, idempotency_key, "swap", token)
    if cached is not None:
        return cached

    try:
        location = body.locker_location
        if body.locker_id:
            locker = await get_locker(conn, body.locker_id)
            if locker is None:
                raise HTTPException(422, "Choose a locker from the list")
            location = locker["name"]
        try:
            await consume_quota(conn, token_hash=token, value_pence=0)
        except RateLimitExceeded as e:
            raise HTTPException(
                429,
                detail={
                    "reason": e.reason,
                    "message": "You have reached today's limit. Try again tomorrow.",
                    "count": e.count,
                    "value_pence": e.value_pence,
                },
            )
        await check_swap_cooldown(conn, token, cooldown_days=7)
        if body.household_size:
            await set_household(
                HouseholdBody(household_size=body.household_size), token, conn
            )
        hh = await conn.fetchval(
            "SELECT household_size FROM household_declarations WHERE token_hash = $1",
            token,
        )
        response = await create_swap(
            conn,
            token_hash=token,
            bundle_category=body.bundle_category,
            locker_location=location,
            household_size=hh,
            locker_id=body.locker_id,
        )
        await idempotency.complete(conn, idempotency_key, "swap", token, response)
        return response
    except SwapCooldownError as e:
        await idempotency.release(conn, idempotency_key, "swap", token)
        raise HTTPException(
            429,
            detail={
                "reason": "swap_cooldown",
                "message": "You can ask for one bundle a week.",
                "retry_after_days": e.retry_after_days,
            },
        )
    except HTTPException:
        await idempotency.release(conn, idempotency_key, "swap", token)
        raise
    except Exception:
        await idempotency.release(conn, idempotency_key, "swap", token)
        raise


@router.post("/pool")
async def create_pool_route(
    body: PoolBody,
    token: str = Depends(require_requester),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    conn: asyncpg.Connection = Depends(get_conn),
):
    cached = await idempotency.check_or_claim(conn, idempotency_key, "pool", token)
    if cached is not None:
        return cached

    try:
        try:
            await consume_quota(conn, token_hash=token, value_pence=body.amount_pence)
        except RateLimitExceeded as e:
            raise HTTPException(
                429,
                detail={
                    "reason": e.reason,
                    "message": "You have reached today's limit. Try again tomorrow.",
                    "count": e.count,
                    "value_pence": e.value_pence,
                },
            )
        response = await create_pool(
            conn,
            token_hash=token,
            category=body.category,
            hashed_object_id=body.hashed_object_id,
            amount_pence=body.amount_pence,
            institution=(body.institution or "").strip() or None,
        )
        await idempotency.complete(conn, idempotency_key, "pool", token, response)
        return response
    except BillCooldownError as e:
        await idempotency.release(conn, idempotency_key, "pool", token)
        raise HTTPException(
            429,
            detail={
                "reason": "bill_object_cooldown",
                "message": "This bill was already sent in the last month.",
                "retry_after_days": e.cooldown_days,
            },
        )
    except ValueError as e:
        await idempotency.release(conn, idempotency_key, "pool", token)
        raise HTTPException(400, detail=str(e))
    except HTTPException:
        await idempotency.release(conn, idempotency_key, "pool", token)
        raise
    except Exception:
        await idempotency.release(conn, idempotency_key, "pool", token)
        raise


@router.get("/mine")
async def list_mine(
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return {"requests": await list_requests(conn, token_hash=token)}


@router.post("/{request_id}/withdraw")
async def withdraw_route(
    request_id: RequestId,
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        return await withdraw_request(conn, request_id=request_id, token_hash=token)
    except LookupError:
        raise HTTPException(404, "Request not found")
    except PermissionError:
        raise HTTPException(403, "Token does not own this request")
    except WithdrawNotAllowed as e:
        raise HTTPException(409, f"Cannot withdraw from status '{e.current_status}'")


@router.get("/vouchers/mine", tags=["vouchers"])
async def list_my_vouchers(
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    from mtc.vouchers.issue import list_vouchers_for_token

    return {"vouchers": await list_vouchers_for_token(conn, token_hash=token)}


class MatchInterestBody(BaseModel):
    opportunity_id: str = Field(..., min_length=1, max_length=50)
    title: str = Field(..., min_length=1, max_length=200)


@router.post("/match/{request_id}/interest")
async def express_interest(
    request_id: RequestId,
    body: MatchInterestBody,
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Express interest in an opportunity (The Match). Requires opt-in disclosure."""
    row = await conn.fetchrow(
        """INSERT INTO match_interests (opportunity_id, title, token_hash, status)
           VALUES ($1, $2, $3, 'pending') RETURNING id, created_at""",
        body.opportunity_id,
        body.title,
        token,
    )
    return {
        "id": str(row["id"]),
        "opportunity_id": body.opportunity_id,
        "title": body.title,
        "status": "pending",
        "created_at": row["created_at"].isoformat(),
    }


class HouseholdBody(BaseModel):
    household_size: int = Field(..., ge=1, le=20)


@router.post("/household")
async def set_household(
    body: HouseholdBody,
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await conn.fetchrow(
        """INSERT INTO household_declarations (token_hash, household_size)
           VALUES ($1, $2)
           ON CONFLICT (token_hash) DO UPDATE
           SET household_size = EXCLUDED.household_size,
               updated_at = now()
           RETURNING household_size, declared_at, updated_at""",
        token,
        body.household_size,
    )
    return {
        "household_size": row["household_size"],
        "declared_at": row["declared_at"].isoformat(),
        "updated_at": row["updated_at"].isoformat(),
    }


@router.get("/household")
async def get_household(
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await conn.fetchrow(
        "SELECT household_size, declared_at FROM household_declarations WHERE token_hash = $1",
        token,
    )
    if row is None:
        return {"household_size": None, "declared": False}
    return {
        "household_size": row["household_size"],
        "declared": True,
        "declared_at": row["declared_at"].isoformat(),
    }


from pydantic import BaseModel as _BaseModel


class CollectBody(_BaseModel):
    pin: str


@router.post("/{request_id}/collect")
async def collect_route(
    request_id: RequestId,
    body: CollectBody,
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Verify ownership + PIN, mark collected, notify, return."""
    import json as _json

    from mtc.notifications.service import notify

    async with requester_rls_scope(conn, token):
        req = await conn.fetchrow(
            "SELECT * FROM requests WHERE id = $1 AND token_hash = $2",
            request_id,
            token,
        )
    if req is None:
        await _raise_not_owned(conn, request_id)

    req_dict = dict(req)

    if req_dict["type"] != "swap":
        raise HTTPException(400, "Only swap requests can be collected")

    status = req_dict["status"]
    if status == "collected":
        raise HTTPException(409, "Already collected")
    if status in ("withdrawn", "rejected"):
        raise HTTPException(409, f"Cannot collect in status {status!r}")

    metadata = req_dict["metadata"]
    if isinstance(metadata, str):
        try:
            metadata = _json.loads(metadata)
        except Exception:
            metadata = {}
    if not isinstance(metadata, dict):
        raise HTTPException(500, "Metadata corrupted")
    stored_hash = metadata.get("pin_hash")
    stored_plain = metadata.get("pin")
    if not stored_hash and not stored_plain:
        raise HTTPException(500, "No PIN recorded on this request")
    if stored_hash:
        try:
            ok = await verify_secret(body.pin, stored_hash)
        except Exception:
            raise HTTPException(500, "PIN hash corrupted")
        if not ok:
            raise HTTPException(403, "Invalid PIN")
    elif stored_plain != body.pin:
        raise HTTPException(403, "Invalid PIN")

    await _mark_collected(conn, request_id, token)
    await notify(conn, token, request_id, "collected", as_requester=True)

    return {"id": request_id, "status": "collected"}


class CollectByPinBody(_BaseModel):
    pin: str


@router.post("/collect")
async def collect_by_pin_route(
    body: CollectByPinBody,
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Confirm collection using PIN only. Finds most recent matching swap."""
    import json as _json

    from mtc.notifications.service import notify

    async with requester_rls_scope(conn, token):
        rows = await conn.fetch(
            """SELECT id, metadata, status FROM requests
               WHERE token_hash = $1 AND type = 'swap'
               ORDER BY created_at DESC LIMIT 30""",
            token,
        )

    matching = None
    for r in rows:
        md = r["metadata"]
        if isinstance(md, str):
            try:
                md = _json.loads(md)
            except Exception:
                md = {}
        if not isinstance(md, dict):
            continue
        ph = md.get("pin_hash")
        pp = md.get("pin")
        matched = False
        if ph:
            try:
                matched = await verify_secret(body.pin, ph)
            except Exception:
                matched = False
        elif pp:
            matched = pp == body.pin
        if matched:
            matching = r
            break

    if matching is None:
        raise HTTPException(404, "No swap found with that PIN")

    status = matching["status"]
    if status == "collected":
        raise HTTPException(409, "Already collected")
    if status in ("withdrawn", "rejected"):
        raise HTTPException(409, f"Cannot collect in status '{status}'")

    await _mark_collected(conn, str(matching["id"]), token)
    await notify(conn, token, str(matching["id"]), "collected", as_requester=True)

    return {"id": str(matching["id"]), "status": "collected"}


async def _settle_pledge_for_request(conn: asyncpg.Connection, request_id: str) -> None:
    """After a request is collected, mark its linked pledge as settled.

    Payments review #8 defence-in-depth: if a service_credit pledge was
    matched before payment confirmed, do NOT settle it — that would hide
    a silent money loss. Log CRITICAL and leave the pledge in 'matched'
    for manual reconciliation. The match_pledge route blocks this at the
    front door, so this should only fire on legacy data or a bug.
    """
    pledge_id = await conn.fetchval(
        "SELECT pledge_id FROM requests WHERE id = $1",
        request_id,
    )
    if not pledge_id:
        return
    pledge = await conn.fetchrow(
        "SELECT type, status, payment_status FROM pledges WHERE id = $1",
        str(pledge_id),
    )
    if pledge is None:
        return
    if pledge["type"] == "service_credit" and pledge["payment_status"] != "paid":
        logger.critical(
            "PLEDGE_SETTLE_UNPAID: request=%s pledge=%s payment_status=%s. "
            "Not settling — pledge must be paid first. Manual review required.",
            request_id,
            pledge_id,
            pledge["payment_status"],
        )
        return
    await conn.execute(
        "UPDATE pledges SET status = 'settled' WHERE id = $1 AND status = 'matched'",
        str(pledge_id),
    )


# ═══════════════════════════════════════════════════════════════════════════
# Tier 2 photo evidence (R.U.T.H §4.3 fallback path)
# ═══════════════════════════════════════════════════════════════════════════

_ALLOWED_EVIDENCE_MIME = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "application/pdf": ".pdf",
}

# Storage root: backend/uploads/evidence
# Path math: this file → mtc/routes/requester.py → parent.parent.parent.parent → backend/
_BACKEND_ROOT = FilePath(__file__).resolve().parent.parent.parent.parent
_EVIDENCE_DIR = _BACKEND_ROOT / settings.evidence_storage_dir


@router.post("/pool/{request_id}/evidence")
async def upload_pool_evidence(
    request_id: RequestId,
    file: UploadFile = File(...),
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Upload bill photo evidence (streaming size cap + magic-byte check + encrypted at rest)."""
    async with requester_rls_scope(conn, token):
        row = await conn.fetchrow(
            "SELECT id, tier, status, type, evidence_photo_path FROM requests "
            "WHERE id = $1 AND token_hash = $2",
            request_id,
            token,
        )
    if row is None:
        await _raise_not_owned(conn, request_id)
    if row["type"] != "pool":
        raise HTTPException(400, "Only pool requests accept evidence")
    if row["tier"] not in (2, 3):
        raise HTTPException(400, "Only Tier 2 and Tier 3 requests take a bill photo")
    # Tier 2 waits for the photo. Tier 3 is already being checked by staff, who
    # need to see the bill, so its one photo is accepted during that check.
    tier3_first_photo = (
        row["tier"] == 3
        and row["status"] == "pending_check"
        and not row["evidence_photo_path"]
    )
    if row["status"] != "pending_evidence" and not tier3_first_photo:
        raise HTTPException(
            409,
            f"Request is in status '{row['status']}', not awaiting evidence",
        )

    data, ext, real_mime = await read_and_validate_evidence(file)
    filename = store_encrypted_evidence(request_id, ext, data)

    # S3 upload when configured. Local file stays; S3 is belt-and-suspenders.
    storage_key = None
    if settings.evidence_storage_backend.lower() == "s3":
        try:
            from mtc.storage.backends import get_backend, make_storage_key
            physical = _EVIDENCE_DIR / filename
            if physical.exists():
                backend = get_backend()
                storage_key = make_storage_key(request_id, ext)
                backend.upload(physical.read_bytes(), storage_key)
                logger.info("Evidence also uploaded to S3: %s", storage_key)
            else:
                logger.warning("Evidence file missing on disk: %s", physical)
        except Exception as exc:
            # Never fail the upload because S3 is down - local copy is intact
            logger.error("S3 upload failed for %s: %s", request_id, exc)

    async with requester_rls_scope(conn, token):
        await conn.execute(
            "UPDATE requests "
            "SET evidence_photo_path = $1, evidence_storage_key = $2, "
            "    evidence_submitted_at = now(), "
            "    status = 'pending_check', updated_at = now() "
            "WHERE id = $3 AND token_hash = $4",
            filename,
            storage_key,
            request_id,
            token,
        )

    logger.info(
        "Tier 2 evidence uploaded for request %s: %s (%d bytes, %s)",
        request_id,
        filename,
        len(data),
        real_mime,
    )

    return {
        "ok": True,
        "request_id": request_id,
        "status": "pending_check",
        "filename": filename,
    }


@router.get("/pool/{request_id}/evidence")
async def get_pool_evidence(
    request_id: RequestId,
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Serve the decrypted evidence photo back to the requester who uploaded it."""
    from fastapi.responses import Response

    async with requester_rls_scope(conn, token):
        row = await conn.fetchrow(
            "SELECT evidence_photo_path FROM requests WHERE id = $1 AND token_hash = $2",
            request_id,
            token,
        )
    if row is None:
        await _raise_not_owned(conn, request_id)
    if not row["evidence_photo_path"]:
        raise HTTPException(404, "No evidence uploaded for this request")

    try:
        data, media_type = load_decrypted_evidence(row["evidence_photo_path"])
    except FileNotFoundError:
        raise HTTPException(404, "Evidence file missing on disk")

    return Response(content=data, media_type=media_type)


# Declared last, so it never captures /mine, /household or /vouchers/mine.
@router.get("/{request_id}")
async def get_one(
    request_id: RequestId,
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """One of the requester's own requests, with its timeline."""
    found = await get_request(conn, token_hash=token, request_id=request_id)
    if found is None:
        # The same answer whether it is missing or someone else's.
        raise HTTPException(404, "Request not found")
    return found

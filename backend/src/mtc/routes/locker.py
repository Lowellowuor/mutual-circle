"""Locker Partner Webhook - Collection Callback (authenticated)."""
import logging

import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from mtc.auth.partner_signing import authenticate_partner_request
from mtc.db.main import get_conn
from mtc.vouchers.verify_pin import PinLockedError, verify_and_redeem_pin

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/locker", tags=["locker"])


class CollectionEvent(BaseModel):
    locker_id: str = Field(..., min_length=2, max_length=64)
    pin: str = Field(..., min_length=4, max_length=12)


@router.post("/collection-callback")
async def collection_callback(
    event: CollectionEvent,
    partner: dict = Depends(authenticate_partner_request),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Called by an authenticated locker partner API when a door is opened."""
    logger.info(
        "Partner %s locker %s reports collection with PIN ending in ...%s",
        partner["id"], event.locker_id, event.pin[-4:] if event.pin else "----",
    )

    try:
        result = await verify_and_redeem_pin(
            conn,
            event.pin,
            source_hint=f"locker:{partner['id']}:{event.locker_id}",
            lockout_scope=f"locker:{partner['id']}:{event.locker_id}",
        )
    except PinLockedError as exc:
        logger.warning(
            "Locker PIN locked for partner=%s locker=%s: %s",
            partner["id"], event.locker_id, exc,
        )
        raise HTTPException(429, str(exc))

    if not result:
        logger.warning(
            "Locker %s: invalid or expired PIN (ending ...%s)",
            event.locker_id, event.pin[-4:] if event.pin else "----",
        )
        raise HTTPException(404, "Invalid or expired PIN")

    logger.info(
        "Locker collection success: %s source=%s request=%s",
        event.locker_id, result["source"], result["request_id"],
    )
    return {"status": "success", **result}

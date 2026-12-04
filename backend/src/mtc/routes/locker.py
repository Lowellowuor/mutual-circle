"""Locker Partner Webhook - Collection Callback (authenticated & locker-scoped)."""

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
    pin: str = Field(..., min_length=6, max_length=12, pattern=r"^\d{6,12}$")
    request_id: str | None = Field(None, min_length=32, max_length=64)


@router.post("/collection-callback")
async def collection_callback(
    event: CollectionEvent,
    partner: dict = Depends(authenticate_partner_request),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Called by an authenticated locker partner API when a door is opened."""
    try:
        result = await verify_and_redeem_pin(
            conn,
            event.pin,
            source_hint=f"locker:{partner['id']}:{event.locker_id}",
            lockout_scope=f"locker:{partner['id']}:{event.locker_id}",
            locker_id=event.locker_id,
            request_id=event.request_id,
        )
    except PinLockedError as exc:
        raise HTTPException(429, str(exc))

    if not result:
        raise HTTPException(404, "Invalid or expired PIN for this locker")

    logger.info(
        "Locker collection success: locker=%s source=%s request=%s",
        event.locker_id,
        result["source"],
        result["request_id"],
    )
    return {"status": "success", **result}

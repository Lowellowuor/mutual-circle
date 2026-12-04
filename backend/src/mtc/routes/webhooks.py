"""Third-party webhooks — Chui lockers, etc."""

import hmac
import logging

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from mtc.config import settings
from mtc.db.main import get_conn

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])


class ChuiWebhookBody(BaseModel):
    pin_last4: str = Field(..., min_length=4, max_length=4)
    location: str = Field(..., min_length=2, max_length=100)
    locker_id: str | None = None


def verify_chui_secret(x_webhook_secret: str = Header(...)):
    """Verify the secret provided by Chui to prevent spoofing.

    Constant-time compare. In production the secret MUST be configured
    (enforced at startup by _validate_secrets); in development we fall
    back to a documented dev value so tests aren't blocked.
    """
    expected = settings.chui_webhook_secret
    if not expected:
        if settings.environment == "production":
            raise HTTPException(500, "Webhook secret not configured")
        expected = "dev-chui-secret"
    if not hmac.compare_digest(x_webhook_secret, expected):
        logger.warning("Chui webhook rejected: invalid secret")
        raise HTTPException(401, "Invalid webhook secret")
    return x_webhook_secret


@router.post("/chui")
async def chui_collection_webhook(
    body: ChuiWebhookBody,
    _secret: str = Depends(verify_chui_secret),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Chui calls this when a locker is opened.

    We match the last 4 digits of the PIN to a verified swap request,
    mark it collected, and send a confirmation SMS.
    """
    async with conn.transaction():
        req = await conn.fetchrow(
            """SELECT id, token_hash, type, metadata
               FROM requests
               WHERE pin_last4 = $1
                 AND type = 'swap'
                 AND status = 'verified'
                 AND (
                     COALESCE(metadata->>'location', '') = ''
                     OR lower(metadata->>'location') = lower($2)
                     OR ($3::text IS NOT NULL AND metadata->>'locker_id' = $3::text)
                 )
               ORDER BY created_at ASC
               LIMIT 1
               FOR UPDATE""",
            body.pin_last4,
            body.location.strip(),
            body.locker_id,
        )

        if not req:
            logger.error(
                "Chui webhook: no verified swap found for PIN ending %s at location=%s",
                body.pin_last4,
                body.location,
            )
            raise HTTPException(
                404, "No active swap request found for this PIN and location"
            )

        await conn.execute(
            "UPDATE requests SET status = 'collected', updated_at = now() WHERE id = $1 AND status = 'verified'",
            req["id"],
        )

    logger.info(
        "Chui webhook: request %s collected from locker %s at %s",
        req["id"],
        body.locker_id,
        body.location,
    )

    return {
        "ok": True,
        "request_id": str(req["id"]),
        "status": "collected",
    }

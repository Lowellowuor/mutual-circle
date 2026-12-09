"""Africa's Talking SMS Delivery Reports."""
import logging

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from mtc.config import settings
from mtc.crypto import hash_phone
from mtc.db.main import get_conn

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])

class DeliveryReportBody(BaseModel):
    id: str
    status: str
    phoneNumber: str | None = None
    networkCode: str | None = None
    failureReason: str | None = None
    retryCount: int | None = None

@router.post("/sms-delivery")
async def sms_delivery_webhook(
    body: DeliveryReportBody,
    x_at_webhook_secret: str = Header(None, alias="X-At-Webhook-Secret"),
    conn: asyncpg.Connection = Depends(get_conn),
):
    if settings.at_webhook_secret and x_at_webhook_secret != settings.at_webhook_secret:
        raise HTTPException(401, "Invalid webhook secret")
    
    phone_hash = hash_phone(body.phoneNumber) if body.phoneNumber else None
    
    await conn.execute(
        """INSERT INTO sms_delivery_logs 
           (message_id, phone_hash, status, network_code, failure_reason)
           VALUES ($1, $2, $3, $4, $5)""",
        body.id, phone_hash, body.status, body.networkCode, body.failureReason
    )
    logger.info("SMS Delivery Report: %s -> %s", body.id, body.status)
    return {"ok": True}

"""Africa's Talking SMS Delivery Reports."""
import logging

import asyncpg
from fastapi import APIRouter, Depends, Form

from mtc.crypto import hash_phone
from mtc.db.main import get_conn
from mtc.sms.webhook_guard import verify_at_webhook

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/webhooks", tags=["webhooks"], dependencies=[Depends(verify_at_webhook)]
)


@router.post("/sms-delivery")
async def sms_delivery_webhook(
    id: str = Form(...),
    status: str = Form(...),
    phoneNumber: str | None = Form(None),
    networkCode: str | None = Form(None),
    failureReason: str | None = Form(None),
    conn: asyncpg.Connection = Depends(get_conn),
):
    phone_hash = hash_phone(phoneNumber) if phoneNumber else None
    await conn.execute(
        """INSERT INTO sms_delivery_logs
           (message_id, phone_hash, status, network_code, failure_reason)
           VALUES ($1, $2, $3, $4, $5)""",
        id, phone_hash, status, networkCode, failureReason,
    )
    logger.info("SMS Delivery Report: %s -> %s", id, status)
    return {"ok": True}

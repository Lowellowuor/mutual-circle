"""Incoming WhatsApp messages via Twilio.

Stateless commands only in Phase C. Stateful menus remain on SMS until
Phase E unifies the state machine. The webhook is signature-verified,
deduplicated by Twilio MessageSid, and returns TwiML-compatible empty
responses (Twilio ignores the body if Content-Type is text/plain).

Deduplication: Twilio retries failed webhooks. We store MessageSid in
idempotency_keys with scope "twilio_inbound" to prevent double-processing.
"""
from __future__ import annotations

import logging

import asyncpg
from fastapi import APIRouter, Depends, Response

from mtc.crypto import encrypt_phone, hash_phone
from mtc.db.main import get_conn
from mtc.db.rls import requester_rls_scope
from mtc.sms.twilio_guard import verify_twilio_webhook
from mtc.tokens.hmac import resolve_requester_token

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])


def _empty_twiml() -> Response:
    """Twilio expects 200; empty body means 'no reply'."""
    return Response(content="", media_type="text/plain", status_code=200)


@router.post("/webhook")
async def whatsapp_inbound(
    params: dict = Depends(verify_twilio_webhook),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Receive an incoming WhatsApp message from Twilio."""
    message_sid = params.get("MessageSid", "")
    from_raw = params.get("From", "")
    body = (params.get("Body") or "").strip()
    message_type = params.get("MessageType", "text").lower()

    # Status callbacks arrive with MessageStatus and no Body — ignore
    if "MessageStatus" in params and not body:
        return _empty_twiml()

    if not message_sid or not from_raw:
        logger.warning("WhatsApp webhook: missing MessageSid or From")
        return _empty_twiml()

    # Strip whatsapp: prefix -> plain E.164
    phone = from_raw.replace("whatsapp:", "", 1)

    # Deduplicate by MessageSid
    claimed = await conn.fetchval(
        """INSERT INTO idempotency_keys (key, scope, caller_id)
           VALUES ($1, 'twilio_inbound', $2)
           ON CONFLICT (key) DO NOTHING
           RETURNING key""",
        # The phone is kept only as a hash here, like everywhere outside requesters.
        f"twilio:{message_sid}", hash_phone(phone),
    )
    if claimed is None:
        logger.info("WhatsApp webhook: duplicate MessageSid %s — ignored", message_sid)
        return _empty_twiml()

    token = await resolve_requester_token(conn, phone)
    await conn.execute(
        """INSERT INTO requesters (token_hash, phone_encrypted, phone_hash)
           VALUES ($1, $2, $3)
           ON CONFLICT (token_hash) DO UPDATE SET
               phone_encrypted = EXCLUDED.phone_encrypted,
               updated_at = now()""",
        token, encrypt_phone(phone), hash_phone(phone),
    )

    reply = await _handle_body(conn, token, body, message_type)
    logger.info(
        "WhatsApp inbound: sid=%s from=%s type=%s len=%d reply_len=%d",
        message_sid, "***" + phone[-3:], message_type, len(body), len(reply),
    )
    if reply:
        # Phase E will enqueue an outbox reply; for now return TwiML-free plain text
        return Response(content=reply, media_type="text/plain")
    return _empty_twiml()


async def _handle_body(conn, token: str, body: str, message_type: str) -> str:
    """Stateless commands. Returns reply text or empty string."""
    upper = body.upper()

    if upper in ("MENU", "HELP", "START", "HI", "HELLO"):
        return (
            "Mutual Circle: Reply STATUS to see your latest request, "
            "or COLLECT <PIN> to confirm pickup. Full menu is available on SMS."
        )

    if upper == "STATUS":
        async with requester_rls_scope(conn, token):
            row = await conn.fetchrow(
                "SELECT id, status, amount_pence FROM requests "
                "WHERE token_hash = $1 ORDER BY created_at DESC LIMIT 1",
                token,
            )
        if not row:
            return "Mutual Circle: You have no active requests."
        status_map = {
            "pending_check": "Under Review", "verified": "Verified",
            "disbursing": "Disbursing", "submitted_to_partner": "Sent to Partner",
            "voucher_issued": "Voucher Ready", "fulfilled": "Fulfilled",
            "collected": "Collected", "withdrawn": "Withdrawn",
        }
        readable = status_map.get(row["status"], row["status"])
        amount = f"KES {row['amount_pence'] // 100}" if row["amount_pence"] else "N/A (Swap)"
        return f"Mutual Circle: Ref {str(row['id'])[:8]} — {readable} — {amount}"

    if upper.startswith("COLLECT "):
        pin = body.split(" ", 1)[1].strip()
        from mtc.vouchers.verify_pin import (
            PinLockedError,
            verify_and_collect_own_swap,
        )
        try:
            result = await verify_and_collect_own_swap(
                conn, pin, requester_token=token, source_hint="whatsapp"
            )
        except PinLockedError:
            return "Mutual Circle: Too many invalid attempts. Try again later."
        if not result:
            return "Mutual Circle: Invalid or expired PIN."
        return "Mutual Circle: Collection confirmed. Thank you."

    if message_type in ("image", "document", "audio", "video"):
        return "Mutual Circle: Media received. For now, please upload evidence via the web portal."

    return (
        "Mutual Circle: Reply MENU for options, STATUS for your latest request, "
        "or COLLECT <PIN> to confirm pickup."
    )

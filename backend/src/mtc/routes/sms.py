"""SMS Webhook for Africa's Talking - Menu-Driven State Machine."""

import json
import logging
from typing import Any

import asyncpg
from fastapi import APIRouter, BackgroundTasks, Depends, Form
from fastapi.responses import Response

from mtc.config import settings
from mtc.crypto import encrypt_phone, hash_phone
from mtc.db.main import get_conn
from mtc.db.rls import requester_rls_scope
from mtc.money import kes_to_pence
from mtc.requests_.pool import create_pool
from mtc.requests_.swap import create_swap
from mtc.sms.service import send_sms
from mtc.sms.webhook_guard import mask_phone, verify_at_webhook
from mtc.tokens.hmac import resolve_requester_token

logger = logging.getLogger(__name__)

class SMSReplyResponse(Response):
    """Africa's Talking SMS callback expects the reply as plain text in
    the response body. The handler returns {"reply": str} — this unwraps
    it so AT forwards a clean message back to the sender."""

    media_type = "text/plain"

    def render(self, content: Any) -> bytes:
        if isinstance(content, dict) and "reply" in content:
            return str(content["reply"]).encode("utf-8")
        if isinstance(content, (bytes, memoryview)):
            return content
        return str(content).encode("utf-8")

router = APIRouter(
    prefix="/sms", tags=["sms"], dependencies=[Depends(verify_at_webhook)]
)


async def _handle_sms(from_: str, text: str, conn: asyncpg.Connection):
    logger.info("SMS received from %s (len=%d)", mask_phone(from_), len(text))

    token = await resolve_requester_token(conn, from_)
    await conn.execute(
        """
        INSERT INTO requesters (token_hash, phone_encrypted, phone_hash)
        VALUES ($1, $2, $3)
        ON CONFLICT (token_hash) DO UPDATE SET
            phone_encrypted = EXCLUDED.phone_encrypted,
            updated_at = now()
        """,
        token,
        encrypt_phone(from_),
        hash_phone(from_),
    )

    msg = text.strip()

    session = await conn.fetchrow(
        "SELECT * FROM sms_sessions WHERE token_hash = $1", token
    )

    if not session:
        step = "MENU"
        ctx: dict[str, Any] = {}
    else:
        step = session["current_step"]
        raw_ctx = session["context"]
        ctx = raw_ctx if isinstance(raw_ctx, dict) else json.loads(raw_ctx or "{}")

    async def save_state(new_step, new_ctx):
        await conn.execute(
            """INSERT INTO sms_sessions (token_hash, current_step, context, updated_at)
               VALUES ($1, $2, $3, now())
               ON CONFLICT (token_hash) DO UPDATE
               SET current_step = EXCLUDED.current_step,
                   context = EXCLUDED.context,
                   updated_at = now()""",
            token,
            new_step,
            json.dumps(new_ctx),
        )

    async def clear_state():
        await conn.execute("DELETE FROM sms_sessions WHERE token_hash = $1", token)

    # Global reset
    if msg.upper() in ("CANCEL", "STOP", "RESET", "MENU", "HELP", "0"):
        await clear_state()
        return {
            "reply": "Welcome to Mutual Circle.\nReply:\n1. Request Food\n2. Pay Bill\n3. My Token\n4. Family Size\n\n(You can also text STATUS or COLLECT <PIN>)"
        }

    # Main menu

    # --- GLOBAL COMMANDS ---
    if msg.upper().startswith("COLLECT "):
        pin = msg.split(" ", 1)[1].strip()
        from mtc.vouchers.verify_pin import (
            PinLockedError,
            verify_and_collect_own_swap,
        )
        try:
            result = await verify_and_collect_own_swap(
                conn, pin, requester_token=token, source_hint="sms"
            )
        except PinLockedError:
            return {"reply": "Too many invalid attempts. Try again later."}
        if not result:
            return {"reply": "Invalid or expired PIN."}
        return {"reply": "Collection confirmed. Thank you!"}

    if msg.upper() == "STATUS":
        async with requester_rls_scope(conn, token):
            row = await conn.fetchrow(
                "SELECT id, status, amount_pence FROM requests WHERE token_hash = $1 ORDER BY created_at DESC LIMIT 1",
                token,
            )
        if not row:
            return {"reply": "You have no active requests."}
        status_map = {
            "pending_check": "Under Review",
            "verified": "Verified",
            "submitted_to_partner": "Sent to Partner",
            "voucher_issued": "Voucher Ready",
            "fulfilled": "Fulfilled",
            "collected": "Collected",
            "withdrawn": "Withdrawn",
        }
        readable_status = status_map.get(row["status"], row["status"])
        if row["amount_pence"]:
            amount_str = f"KES {row['amount_pence'] // 100}"
        else:
            amount_str = "N/A (Swap)"
        return {
            "reply": f"Ref: {str(row['id'])[:8]}\nStatus: {readable_status}\nAmount: {amount_str}"
        }

    if step == "MENU":
        if msg == "1":
            await save_state("SWAP_LOC", {})
            return {
                "reply": "Select Locker Location:\n1. Kibera\n2. Mathare\n3. Kawangware"
            }
        elif msg == "2":
            await save_state("POOL_TYPE", {})
            return {"reply": "Select Bill Type:\n1. Utility\n2. School\n3. Hospital"}
        elif msg == "3":
            await clear_state()
            return {"reply": "Your anonymous token is: " + token + ". Keep this safe."}
        elif msg == "4":
            await save_state("FAMILY_SIZE", {})
            return {
                "reply": "How many people in your household? (Reply with a number 1-15)"
            }
        else:
            return {
                "reply": "Invalid choice. Reply 1, 2, 3, or 4. (Also try STATUS or COLLECT <PIN>)"
            }

    # Swap flow
    elif step == "SWAP_LOC":
        locations = {
            "1": "Kibera Hub",
            "2": "Mathare Central",
            "3": "Kawangware Station",
        }
        if msg in locations:
            ctx["location"] = locations[msg]
            await save_state("SWAP_BUNDLE", ctx)
            return {"reply": "Select Bundle:\n1. Standard Pantry\n2. Hygiene Kit"}
        return {"reply": "Invalid. Reply 1, 2, or 3."}

    elif step == "SWAP_BUNDLE":
        bundles = {"1": "Standard Pantry", "2": "Hygiene Kit"}
        if msg in bundles:
            ctx["bundle"] = bundles[msg]
            await save_state("SWAP_HH", ctx)
            return {"reply": "How many people in your household? (1-15)"}
        return {"reply": "Invalid. Reply 1 or 2."}

    elif step == "SWAP_HH":
        try:
            size = int(msg)
            if size < 1 or size > 15:
                raise ValueError
        except ValueError:
            return {"reply": "Invalid number. Reply with a number between 1 and 15."}

        await conn.execute(
            """INSERT INTO household_declarations (token_hash, household_size)
               VALUES ($1, $2)
               ON CONFLICT (token_hash) DO UPDATE SET household_size = EXCLUDED.household_size""",
            token,
            size,
        )
        try:
            res = await create_swap(
                conn,
                token_hash=token,
                bundle_category=ctx["bundle"],
                locker_location=ctx["location"],
                phone=from_,
            )
            await clear_state()
            return {
                "reply": "Success! Locker reserved at "
                + ctx["location"]
                + ".\nPIN: "
                + str(res["pin"])
            }
        except Exception as e:
            logger.error("SMS Swap failed: %s", e)
            await clear_state()
            return {"reply": "System error. Please reply MENU to start over."}

    # Pool flow
    elif step == "POOL_TYPE":
        cats = {"1": "utility", "2": "school_fee", "3": "hospital_invoice"}
        if msg in cats:
            ctx["category"] = cats[msg]
            await save_state("POOL_AMOUNT", ctx)
            return {"reply": "Enter amount in KES (e.g. 500):"}
        return {"reply": "Invalid. Reply 1, 2, or 3."}

    elif step == "POOL_AMOUNT":
        try:
            ctx["amount_pence"] = kes_to_pence(msg)
        except ValueError:
            return {"reply": "Invalid amount. Reply with a number."}
        await save_state("POOL_ACC", ctx)
        return {"reply": "Enter the account/meter/invoice number:"}

    elif step == "POOL_ACC":
        if not msg:
            return {"reply": "Invalid. Please reply with the account number."}
        ctx["hashed_object_id"] = msg
        try:
            await create_pool(
                conn,
                token_hash=token,
                category=ctx["category"],
                hashed_object_id=ctx["hashed_object_id"],
                amount_pence=ctx["amount_pence"],
                phone=from_,
            )
            await clear_state()
            return {
                "reply": "Request submitted! We will notify you when it is fulfilled."
            }
        except Exception as e:
            logger.error("SMS Pool failed: %s", e)
            await clear_state()
            return {"reply": "System error. Please reply MENU to start over."}

    # Family size flow
    elif step == "FAMILY_SIZE":
        try:
            size = int(msg)
            if size < 1 or size > 15:
                raise ValueError
        except ValueError:
            return {"reply": "Invalid number. Reply with a number 1-15."}

        await conn.execute(
            """INSERT INTO household_declarations (token_hash, household_size)
               VALUES ($1, $2)
               ON CONFLICT (token_hash) DO UPDATE SET household_size = EXCLUDED.household_size""",
            token,
            size,
        )
        await clear_state()
        return {"reply": "Household size updated to " + str(size) + "."}

    # Fallback
    await clear_state()
    return {"reply": "Session expired. Reply MENU to start over."}


async def _send_reply(phone: str, reply: str) -> None:
    try:
        res = await send_sms(phone=phone, message=reply)
        logger.info("SMS reply sent ok=%s status=%s", res.get("ok"), res.get("status"))
    except Exception as exc:
        logger.warning("SMS reply send failed: %s", type(exc).__name__)


@router.post("", response_class=SMSReplyResponse)
async def sms_inbound(
    background: BackgroundTasks,
    from_: str = Form(..., alias="from"),
    text: str = Form(...),
    conn: asyncpg.Connection = Depends(get_conn),
):
    result = await _handle_sms(from_, text, conn)
    # Dev only: the AT sandbox simulator shows API-sent messages, not callback bodies.
    # In production AT forwards the response body itself, so this would double-send.
    if settings.environment == "development" and isinstance(result, dict):
        background.add_task(_send_reply, from_, result["reply"])
    return result



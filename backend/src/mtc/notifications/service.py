"""Requester outcome notifications — state-change → message pipeline.

Every request state change generates a notification row. The row is always
stored (in-app Messages tab). If a phone number is supplied by the caller
(SMS / USSD / WhatsApp initiators know it; web initiators do not — see
R.U.T.H §8 item 6), the notification is also delivered via SMS through
mtc.sms.service.send_sms.

If delivery fails, the notification row still exists in-app — SMS is
best-effort, never breaks the caller.

R.U.T.H Gap 1 fix: the requester always knows what happened to their request.
"""

import logging
from contextlib import nullcontext

import asyncpg

from mtc.db.rls import requester_rls_scope
from mtc.outbox.store import enqueue_outbox
from mtc.sms.service import send_sms

logger = logging.getLogger(__name__)

TEMPLATES = {
    "swap_submitted": "Mutual Circle: Bundle reserved at {location}. PIN: {pin}. Collect anytime.",
    "pool_submitted": "Mutual Circle: Request received. Ref: {ref}. We will notify you when verified.",
    "pool_pending": "Mutual Circle: Your bill requires extra verification. We will update you within 24 hours. Ref: {ref}.",
    "verified": "Mutual Circle: Verified. Ref: {ref}. Payment queued.",
    "dispatched": "Mutual Circle: Payment sent to the institution. Ref: {ref}. Confirmation within 2 hours.",
    "withdrawn": "Mutual Circle: Request withdrawn. Ref: {ref}.",
    "collected": "Mutual Circle: Bundle collected. Thank you.",
    "pool_collected": "Mutual Circle: Your bill was paid at {partner}. Ref: {ref}. Thank you.",
    "pool_fulfilled": "Mutual Circle: Payment confirmed by {partner}. Ref: {ref}. Thank you.",
    "evidence_rejected": "Mutual Circle: Your request {ref} could not be verified. Reason: {reason}. Please try again with a clearer photo.",
}


async def notify(
    conn: asyncpg.Connection,
    token_hash: str,
    request_id: str | None,
    template_key: str,
    context: dict | None = None,
    *,
    phone: str | None = None,
    as_requester: bool = False,
) -> None:
    """Create a notification and, if a phone is provided, deliver via SMS.

    Best-effort — never breaks the caller. Notification row is always
    inserted (in-app delivery); SMS is attempted only if phone is given.

    Requester flows pass as_requester=True so the rows are read and written
    under that requester's RLS scope. Staff and system flows stay in system
    mode. The scope is never held open across the SMS call.
    """

    def _scope():
        return requester_rls_scope(conn, token_hash) if as_requester else nullcontext()

    template = TEMPLATES.get(template_key)
    if template is None:
        logger.warning("Unknown notification template: %s", template_key)
        return

    # Auto-resolve hash -> raw display value.
    # Callers pass `context={"ref": hashed_object_id}` (the HMAC hash,
    # per R.U.T.H 4.7). But the requester cannot verify a 64-char hash
    # against their physical bill. If `ref` looks like a hash and we
    # have a request_id, swap in the raw value stored in
    # metadata.raw_object_id (only present on post-fix requests).
    if context and request_id and isinstance(context.get("ref"), str):
        ref = context["ref"]
        if len(ref) == 64 and all(c in "0123456789abcdef" for c in ref):
            try:
                async with _scope():
                    row = await conn.fetchrow(
                        "SELECT metadata FROM requests WHERE id = $1",
                        request_id,
                    )
                if row and row["metadata"]:
                    meta = row["metadata"]
                    if isinstance(meta, str):
                        import json as _j

                        meta = _j.loads(meta)
                    if isinstance(meta, dict):
                        raw = meta.get("raw_object_id")
                        if raw:
                            context = {**context, "ref": raw}
            except Exception as exc:
                logger.warning(
                    "raw_object_id lookup failed for %s: %s", request_id, exc
                )
    try:
        content = template.format(**(context or {}))
    except (KeyError, IndexError) as exc:
        logger.warning("Notification template fill failed (%s): %s", template_key, exc)
        return

    # Step 1: always persist the in-app notification
    notification_id = None
    try:
        async with _scope():
            notification_id = await conn.fetchval(
                """INSERT INTO notifications (token_hash, request_id, template, content)
                   VALUES ($1, $2, $3, $4)
                   RETURNING id""",
                token_hash,
                request_id,
                template_key,
                content,
            )
    except Exception as exc:
        logger.error("Notification insert failed (%s): %s", template_key, exc)
        return

    # Step 2: attempt SMS delivery if we have a phone
    if not phone:
        return

    try:
        result = await send_sms(phone=phone, message=content)
        if result.get("ok"):
            async with _scope():
                await conn.execute(
                    "UPDATE notifications SET status = 'sent', sent_at = now() WHERE id = $1",
                    notification_id,
                )
            logger.info(
                "Notification %s sent via SMS (msg_id=%s)",
                notification_id,
                result.get("message_id"),
            )
            return
        logger.warning(
            "SMS failed for notification %s: %s -- queueing outbox retry",
            notification_id,
            result.get("error") or result.get("status"),
        )
    except Exception as exc:
        logger.warning(
            "SMS send raised for notification %s: %s -- queueing outbox retry",
            notification_id,
            exc,
        )

    if notification_id is not None:
        try:
            await enqueue_outbox(
                conn,
                idempotency_key=f"sms:{notification_id}",
                topic="sms_delivery",
                payload={
                    "notification_id": str(notification_id),
                    "phone": phone,
                    "message": content,
                },
            )
        except Exception as outbox_exc:
            logger.error(
                "Failed to enqueue SMS outbox retry for %s: %s",
                notification_id,
                outbox_exc,
            )

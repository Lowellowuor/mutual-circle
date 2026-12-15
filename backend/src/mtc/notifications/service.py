"""Requester outcome notifications — state-change → message pipeline.

Every request state change generates a notification row. The row is always
stored (in-app Messages tab). If a phone number is supplied by the caller
(SMS / USSD / WhatsApp initiators know it; web initiators do not — see
R.U.T.H §8 item 6), one outbox row is enqueued per requested channel
(SMS via Africa's Talking, WhatsApp via Twilio).

Delivery is asynchronous: the outbox worker (mtc.workers.outbox_worker)
dispatches each row through the appropriate ChannelAdapter
(mtc.outbox.dispatcher -> mtc.channel.sms | whatsapp). Failed deliveries
retry with exponential backoff up to max_attempts; the notification row
still exists in-app regardless, so the requester always knows what
happened to their request even if the channel is down.

R.U.T.H Gap 1 fix: the requester always knows what happened to their request.
"""

import logging
from contextlib import nullcontext

import asyncpg

from mtc.db.rls import requester_rls_scope
from mtc.outbox.store import enqueue_outbox

logger = logging.getLogger(__name__)

TEMPLATES = {
    "swap_submitted": "Mutual Circle: Bundle reserved at {location}. PIN: {pin}. Collect it within 7 days.",
    "pool_submitted": "Mutual Circle: Request received. Ref: {ref}. We will notify you when verified.",
    "pool_pending": "Mutual Circle: Your bill requires extra verification. We will update you within 24 hours. Ref: {ref}.",
    "verified": "Mutual Circle: Verified. Ref: {ref}. Payment queued.",
    "dispatched": "Mutual Circle: Payment sent to the institution. Ref: {ref}. Confirmation within 2 hours.",
    "withdrawn": "Mutual Circle: Request withdrawn. Ref: {ref}.",
    "collected": "Mutual Circle: Bundle collected. Thank you.",
    "pool_collected": "Mutual Circle: Your bill was paid at {partner}. Ref: {ref}. Thank you.",
    "pool_fulfilled": "Mutual Circle: Payment confirmed by {partner}. Ref: {ref}. Thank you.",
    "phone_changed": "Mutual Circle: The phone number on your account was changed. If this was not you, contact us straight away.",
    "pickup_expired": "Mutual Circle: Your bundle at {location} was not collected in time, so we released it. You can ask again.",
    "evidence_rejected": "Mutual Circle: Your request {ref} could not be verified. Reason: {reason}. Please try again with a clearer photo.",
}


# template -> (title, kind) for the app's inbox.
_TITLES = {
    "swap_submitted": ("Your bundle is ready", "pickup"),
    "pool_submitted": ("We got your request", "request"),
    "pool_pending": ("We are checking your request", "request"),
    "verified": ("Your request is approved", "request"),
    "dispatched": ("Payment sent", "payment"),
    "withdrawn": ("Request withdrawn", "request"),
    "collected": ("Bundle collected", "pickup"),
    "pool_collected": ("Your bill is paid", "payment"),
    "pool_fulfilled": ("Your bill is paid", "payment"),
    "phone_changed": ("Your phone number changed", "request"),
    "pickup_expired": ("Your bundle was released", "pickup"),
    "evidence_rejected": ("We could not approve this", "request"),
}


def title_and_kind(template_key: str) -> tuple[str, str]:
    return _TITLES.get(template_key, ("Update from Mutual Circle", "request"))


async def _keep_decline_reason(
    conn: asyncpg.Connection, request_id: str, reason: object
) -> None:
    """Keep the reason on the request, so the person can still read it there.

    Done here so that every way staff can turn a request down is covered.
    """
    try:
        await conn.execute(
            """UPDATE requests
               SET metadata = COALESCE(metadata, '{}'::jsonb)
                              || jsonb_build_object('decline_reason', $2::text)
               WHERE id = $1 AND status = 'rejected'
                 AND NOT jsonb_exists(COALESCE(metadata, '{}'::jsonb), 'decline_reason')""",
            request_id,
            str(reason),
        )
    except asyncpg.PostgresError as exc:
        logger.error("Decline reason not saved for %s: %s", request_id, type(exc).__name__)


async def notify(
    conn: asyncpg.Connection,
    token_hash: str,
    request_id: str | None,
    template_key: str,
    context: dict | None = None,
    *,
    phone: str | None = None,
    as_requester: bool = False,
    channels: list[str] | None = None,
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

    reason = (context or {}).get("reason")
    if template_key == "evidence_rejected" and request_id and reason:
        await _keep_decline_reason(conn, request_id, reason)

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

    # Step 2: enqueue one outbox row per requested channel.
    # No inline send — the worker delivers asynchronously so this
    # function stays fast and cannot lose a notification on partial
    # failure. See Phase E design: either/or per notification.
    if not phone or notification_id is None:
        return

    requested = channels or ["sms"]
    for channel in requested:
        try:
            if channel == "sms":
                await enqueue_outbox(
                    conn,
                    idempotency_key=f"sms:{notification_id}",
                    topic="sms_delivery",
                    payload={
                        "notification_id": str(notification_id),
                        "phone": phone,
                        "message": content,
                        "token_hash": token_hash,
                    },
                )
            elif channel == "whatsapp":
                await enqueue_outbox(
                    conn,
                    idempotency_key=f"whatsapp:{notification_id}",
                    topic="whatsapp_send",
                    payload={
                        "notification_id": str(notification_id),
                        "phone": phone,
                        "template": template_key,
                        "params": context or {},
                        "token_hash": token_hash,
                    },
                )
            else:
                logger.warning(
                    "notify() ignoring unknown channel %r for notification %s",
                    channel,
                    notification_id,
                )
        except Exception as outbox_exc:
            logger.error(
                "Failed to enqueue %s outbox row for notification %s: %s",
                channel,
                notification_id,
                outbox_exc,
            )

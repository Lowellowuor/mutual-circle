"""Dispatch one outbox row to the channel adapter named by its topic.

The worker stays a generic drain loop; this module holds the mapping from
outbox topic -> ChannelKind + payload shape -> ChannelMessage. Adding a
new channel later means one new entry in TOPIC_TO_KIND and (maybe) one
new field in the payload, not a new handler function.
"""
from __future__ import annotations

import logging
from typing import Any

from mtc.channel.base import (
    ChannelKind,
    ChannelMessage,
    ChannelRegistry,
    ChannelResult,
)

logger = logging.getLogger(__name__)

# Topic -> channel kind. Both topics carry a `phone` field (raw E.164).
TOPIC_TO_KIND: dict[str, ChannelKind] = {
    "sms_delivery": ChannelKind.SMS,
    "whatsapp_send": ChannelKind.WHATSAPP,
}


async def dispatch_outbox_row(
    payload: dict[str, Any],
    *,
    topic: str,
    registry: ChannelRegistry,
) -> ChannelResult:
    """Send an outbox payload through the right adapter.

    Raises ChannelError if the topic is unknown or the adapter is missing.
    The worker maps adapter errors back to outbox retry/dead_letter; a
    non-retryable error will fail fast, a retryable one will back off.
    """
    kind = TOPIC_TO_KIND.get(topic)
    if kind is None:
        raise ValueError(f"Unknown outbox topic {topic!r}")

    phone = payload.get("phone")
    if not phone:
        raise ValueError(f"{topic} payload missing 'phone'")

    message = _payload_to_message(topic, kind, payload)

    adapter = registry.get(kind)
    return await adapter.send(message, phone)


def _payload_to_message(
    topic: str, kind: ChannelKind, payload: dict[str, Any]
) -> ChannelMessage:
    """Translate an outbox payload into the channel-neutral ChannelMessage."""
    if kind is ChannelKind.SMS:
        # SMS: body is pre-rendered by notify(); carry it in params["message"]
        return ChannelMessage(
            channel=kind,
            recipient_hash=payload.get("token_hash", ""),
            template="sms_body",
            params={"message": payload.get("message", "")},
            idempotency_key=str(payload.get("notification_id", "")),
        )
    if kind is ChannelKind.WHATSAPP:
        return ChannelMessage(
            channel=kind,
            recipient_hash=payload.get("token_hash", ""),
            template=payload.get("template", ""),
            params=payload.get("params", {}) or {},
            idempotency_key=str(payload.get("notification_id", "")),
        )
    raise ValueError(f"Unhandled channel kind {kind!r} in _payload_to_message")

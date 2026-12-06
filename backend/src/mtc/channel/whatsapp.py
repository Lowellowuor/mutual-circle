"""WhatsApp adapter via Twilio.

Implements ChannelAdapter from mtc.channel.base. Wraps Twilio's synchronous
messages.create in asyncio.to_thread to avoid blocking the event loop.

Two send modes:
  - Template mode (outside 24h window): uses content_sid + content_variables
  - Free-form body mode (inside 24h window): uses body=

Template SIDs are read from settings.twilio_template_<name>. If a template
SID is not configured for the requested template, falls back to free-form
body render from ChannelMessage.params.
"""
from __future__ import annotations

import asyncio
import json
import logging

from mtc.channel.base import ChannelKind, ChannelMessage, ChannelResult

logger = logging.getLogger(__name__)


# Map logical template name -> settings attribute holding the HX SID
_TEMPLATE_SETTING: dict[str, str] = {
    "otp": "twilio_template_otp",
    "request_submitted": "twilio_template_request_submitted",
    "request_fulfilled": "twilio_template_request_fulfilled",
    "donation_receipt": "twilio_template_donation_receipt",
}


def _render_body(message: ChannelMessage) -> str:
    """Best-effort free-form body when no template is configured."""
    params = message.params or {}
    if message.template == "otp":
        return f"Mutual Circle code: {params.get('code', '')}. Do not share."
    if message.template == "request_submitted":
        return f"Mutual Circle: Request received. Ref: {params.get('ref', '')}."
    if message.template == "request_fulfilled":
        return f"Mutual Circle: Payment confirmed. Ref: {params.get('ref', '')}."
    if message.template == "donation_receipt":
        return f"Mutual Circle: Donation received. Ref: {params.get('ref', '')}."
    return f"Mutual Circle: {message.template}"


class WhatsAppAdapter:
    """Twilio WhatsApp adapter. Lazy-imports twilio so tests without the
    package installed can still exercise other channels."""

    kind = ChannelKind.WHATSAPP

    def __init__(self) -> None:
        self._client = None
        self._from = None

    def _ensure_client(self):
        if self._client is not None:
            return self._client
        from twilio.rest import Client  # lazy import

        from mtc.config import settings

        if not settings.twilio_account_sid or not settings.twilio_auth_token:
            raise RuntimeError("Twilio credentials not configured")
        if not settings.twilio_whatsapp_from:
            raise RuntimeError("TWILIO_WHATSAPP_FROM not configured")
        self._client = Client(settings.twilio_account_sid, settings.twilio_auth_token)
        self._from = settings.twilio_whatsapp_from
        return self._client

    async def send(
        self, message: ChannelMessage, recipient_phone: str
    ) -> ChannelResult:
        from mtc.config import settings

        try:
            client = self._ensure_client()
        except RuntimeError as exc:
            return ChannelResult(ok=False, error=str(exc), retryable=False)

        to = recipient_phone if recipient_phone.startswith("whatsapp:") else f"whatsapp:{recipient_phone}"
        kwargs: dict = {"from_": self._from, "to": to}

        template_attr = _TEMPLATE_SETTING.get(message.template)
        content_sid = getattr(settings, template_attr, "") if template_attr else ""
        if content_sid:
            kwargs["content_sid"] = content_sid
            if message.params:
                kwargs["content_variables"] = json.dumps(message.params)
        else:
            kwargs["body"] = _render_body(message)

        try:
            twilio_msg = await asyncio.to_thread(client.messages.create, **kwargs)
            return ChannelResult(ok=True, provider_message_id=twilio_msg.sid)
        except Exception as exc:  # twilio exceptions live under twilio.base.exceptions
            retryable = _is_retryable(exc)
            logger.warning("WhatsApp send failed (retryable=%s): %s", retryable, exc)
            return ChannelResult(ok=False, error=str(exc), retryable=retryable)


def _is_retryable(exc: Exception) -> bool:
    """Twilio returns HTTP status on TwilioRestException. 4xx (except 429) = not retryable."""
    status = getattr(exc, "status", None)
    if status is None:
        # Network error / timeout — retry
        return True
    return status == 429 or status >= 500

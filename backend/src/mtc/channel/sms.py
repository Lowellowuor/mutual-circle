"""Africa's Talking SMS adapter.

Wraps the existing mtc.sms.service.send_sms function so SMS becomes a
first-class ChannelAdapter alongside WhatsApp. No behavior change at the
provider level; the adapter is a thin translation layer that maps
send_sms's dict result to ChannelResult.

The rendered message body is carried in ChannelMessage.params["message"]
because SMS is body-based, not template-based. Callers (notifications/service.py)
must pre-render the SMS body from the template before enqueuing.
"""
from __future__ import annotations

import logging

from mtc.channel.base import ChannelKind, ChannelMessage, ChannelResult
from mtc.sms.service import send_sms

logger = logging.getLogger(__name__)


class SmsAdapter:
    """Adapter for Africa's Talking SMS (via mtc.sms.service.send_sms)."""

    kind = ChannelKind.SMS

    async def send(
        self, message: ChannelMessage, recipient_phone: str
    ) -> ChannelResult:
        body = (message.params or {}).get("message", "")
        if not body:
            return ChannelResult(
                ok=False,
                error="SMS payload missing params.message",
                retryable=False,
            )

        try:
            result = await send_sms(phone=recipient_phone, message=body)
        except RuntimeError as exc:
            # Config or transport failure — the caller may retry
            logger.warning("SMS send raised RuntimeError: %s", exc)
            return ChannelResult(ok=False, error=str(exc), retryable=True)
        except Exception as exc:
            logger.warning("SMS send raised %s: %s", type(exc).__name__, exc)
            return ChannelResult(ok=False, error=str(exc), retryable=False)

        if result.get("ok"):
            return ChannelResult(
                ok=True,
                provider_message_id=result.get("message_id"),
            )
        return ChannelResult(
            ok=False,
            error=result.get("error") or result.get("status") or "AT rejected",
            retryable=True,
        )

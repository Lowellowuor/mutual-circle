"""Twilio webhook signature verification.

Twilio signs every webhook with X-Twilio-Signature, an HMAC over the
request URL and all form parameters. This dependency validates it before
the route handler runs, so a forged POST cannot reach the business logic.

The exact webhook URL (with https://, no trailing slash changes) must be
configured in settings.twilio_webhook_url and in Twilio Console -> WhatsApp
-> Webhook URL. If the two differ by even a trailing slash, validation fails.
"""
from __future__ import annotations

import logging

from fastapi import HTTPException, Request

from mtc.config import settings

logger = logging.getLogger(__name__)


async def verify_twilio_webhook(request: Request) -> dict[str, str]:
    """Validate X-Twilio-Signature. Returns the form params on success.

    Raises HTTPException(500) if Twilio is not configured, HTTPException(403)
    if the signature is missing or invalid.
    """
    if not settings.twilio_auth_token:
        logger.error("Twilio webhook hit but TWILIO_AUTH_TOKEN is not configured")
        raise HTTPException(500, "Twilio not configured")

    signature = request.headers.get("X-Twilio-Signature", "")
    if not signature:
        logger.warning("Twilio webhook rejected: missing X-Twilio-Signature")
        raise HTTPException(403, "Missing signature")

    form = await request.form()
    params = {k: str(v) for k, v in form.items()}

    from twilio.request_validator import RequestValidator  # lazy import

    validator = RequestValidator(settings.twilio_auth_token)
    url = settings.twilio_webhook_url or str(request.url)
    if not validator.validate(url, params, signature):
        logger.warning("Twilio webhook rejected: invalid signature (url=%s)", url)
        raise HTTPException(403, "Invalid signature")
    return params

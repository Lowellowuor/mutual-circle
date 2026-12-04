"""Africa's Talking webhook authentication & PII log redaction helpers."""

import hmac
import ipaddress

from fastapi import Header, HTTPException, Query, Request

from mtc.config import settings


def mask_phone(phone: str) -> str:
    clean = (phone or "").strip()
    if len(clean) <= 6:
        return "***"
    return f"{clean[:4]}****{clean[-3:]}"


def _extract_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def _ip_allowed(client_ip: str, allowlist_csv: str) -> bool:
    entries = [item.strip() for item in allowlist_csv.split(",") if item.strip()]
    if not entries:
        return True
    try:
        addr = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for entry in entries:
        try:
            if "/" in entry:
                if addr in ipaddress.ip_network(entry, strict=False):
                    return True
            elif addr == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue
    return False


async def verify_at_webhook(
    request: Request,
    x_webhook_token: str | None = Header(None, alias="X-Webhook-Token"),
    token: str | None = Query(None),
) -> None:
    """Enforce IP allow-list and secret path/header token on /sms and /ussd."""
    if settings.at_allowed_ips:
        client_ip = _extract_client_ip(request)
        if not _ip_allowed(client_ip, settings.at_allowed_ips):
            raise HTTPException(
                403, "Source IP not allowed for Africa's Talking webhook"
            )

    expected = settings.at_webhook_secret
    if expected or settings.environment == "production":
        supplied = x_webhook_token or token or ""
        if not expected or not hmac.compare_digest(
            supplied.encode("utf-8"), expected.encode("utf-8")
        ):
            raise HTTPException(401, "Invalid or missing webhook token")

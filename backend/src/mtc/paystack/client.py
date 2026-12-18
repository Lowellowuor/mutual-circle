"""Paystack REST client: collections (STK Push, Offline Paybill, PesaLink) & B2B Transfers."""

import logging
import re
from typing import Any
from urllib.parse import quote

import httpx

from mtc.config import settings

logger = logging.getLogger(__name__)

PAYSTACK_BASE_URL = "https://api.paystack.co"
_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
PLACEHOLDER_EMAIL_DOMAIN = "example.com"

# Test seam: tests set this to an httpx.MockTransport. None = real network.
_transport: httpx.AsyncBaseTransport | None = None

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class PaystackError(RuntimeError):
    """Paystack was unreachable, rejected the call, or replied with garbage."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class PaystackNotConfigured(PaystackError):
    """No secret key, so nothing was sent."""


def placeholder_email(donor_id: str) -> str:
    """Paystack requires an email. Donors are anonymous, so mint one."""
    safe = re.sub(r"[^a-z0-9-]", "", donor_id.lower())[:48] or "anonymous"
    return f"donor-{safe}@{PLACEHOLDER_EMAIL_DOMAIN}"


def is_plausible_email(value: str | None) -> bool:
    if not value:
        return False
    return len(value) <= 254 and bool(_EMAIL_RE.match(value))


def _headers() -> dict[str, str]:
    if not settings.paystack_secret_key:
        raise PaystackNotConfigured("PAYSTACK_SECRET_KEY is not configured")
    return {
        "Authorization": f"Bearer {settings.paystack_secret_key}",
        "Content-Type": "application/json",
    }


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=PAYSTACK_BASE_URL, timeout=_TIMEOUT, transport=_transport
    )


def _unwrap(resp: httpx.Response, action: str) -> Any:
    """Return ``data`` from a Paystack envelope, or raise PaystackError."""
    try:
        body = resp.json()
    except ValueError:
        raise PaystackError(
            f"Paystack {action}: non-JSON reply (HTTP {resp.status_code})",
            resp.status_code,
        )

    if not isinstance(body, dict):
        raise PaystackError(
            f"Paystack {action}: unexpected reply shape", resp.status_code
        )

    message = str(body.get("message") or "")[:200]
    if resp.status_code not in (200, 201) or body.get("status") is not True:
        raise PaystackError(
            f"Paystack {action} failed (HTTP {resp.status_code}): {message}",
            resp.status_code,
        )

    data = body.get("data")
    if not isinstance(data, (dict, list)):
        raise PaystackError(
            f"Paystack {action}: reply has no data payload", resp.status_code
        )
    return data


async def initialize_transaction(
    *,
    email: str,
    amount_minor: int,
    reference: str,
    callback_url: str,
    currency: str | None = None,
    channels: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Start a hosted checkout supporting M-Pesa STK Push, Offline Paybill, PesaLink & Card."""
    if amount_minor <= 0:
        raise ValueError(f"amount_minor must be > 0, got {amount_minor}")

    payload: dict[str, Any] = {
        "email": email,
        "amount": amount_minor,
        "currency": (currency or settings.paystack_currency).upper(),
        "reference": reference,
        "callback_url": callback_url,
        "channels": channels or ["mobile_money", "bank_transfer", "card"],
    }
    if metadata:
        payload["metadata"] = metadata
    try:
        async with _client() as client:
            resp = await client.post(
                "/transaction/initialize", json=payload, headers=_headers()
            )
    except httpx.HTTPError as exc:
        raise PaystackError(
            f"Paystack initialize: network error ({type(exc).__name__})"
        ) from exc

    data = _unwrap(resp, "initialize")
    url = data.get("authorization_url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise PaystackError(
            "Paystack initialize: reply has no https authorization_url",
            resp.status_code,
        )
    if data.get("reference") not in (None, reference):
        raise PaystackError(
            "Paystack initialize: reply reference does not match request",
            resp.status_code,
        )

    return {
        "authorization_url": url,
        "access_code": data.get("access_code"),
        "reference": reference,
    }


async def verify_transaction(reference: str) -> dict[str, Any]:
    """Fetch a transaction's authoritative state from Paystack."""
    if not reference:
        raise ValueError("reference is empty")
    try:
        async with _client() as client:
            resp = await client.get(
                f"/transaction/verify/{quote(reference, safe='')}", headers=_headers()
            )
    except httpx.HTTPError as exc:
        raise PaystackError(
            f"Paystack verify: network error ({type(exc).__name__})"
        ) from exc
    return _unwrap(resp, "verify")


async def charge_authorization(
    *,
    authorization_code: str,
    email: str,
    amount_minor: int,
    reference: str,
    currency: str,
) -> dict[str, Any]:
    """Charge a card the donor already approved for monthly giving.

    The reply is not proof of payment: callers must verify the reference.
    """
    if amount_minor <= 0:
        raise ValueError(f"amount_minor must be > 0, got {amount_minor}")
    try:
        async with _client() as client:
            resp = await client.post(
                "/transaction/charge_authorization",
                json={
                    "authorization_code": authorization_code,
                    "email": email,
                    "amount": amount_minor,
                    "currency": currency,
                    "reference": reference,
                },
                headers=_headers(),
            )
    except httpx.HTTPError as exc:
        raise PaystackError(
            f"Paystack charge: network error ({type(exc).__name__})"
        ) from exc
    return _unwrap(resp, "charge")


async def create_transfer_recipient(
    *,
    name: str,
    account_number: str,
    bank_code: str,
    recipient_type: str = "mobile_money",
    currency: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Register a Kenya M-Pesa Paybill/Till or bank transfer recipient on Paystack."""
    payload: dict[str, Any] = {
        "type": recipient_type,
        "name": name,
        "account_number": account_number,
        "bank_code": bank_code,
        "currency": (currency or settings.paystack_currency).upper(),
    }
    if metadata:
        payload["metadata"] = metadata
    try:
        async with _client() as client:
            resp = await client.post(
                "/transferrecipient", json=payload, headers=_headers()
            )
    except httpx.HTTPError as exc:
        raise PaystackError(
            f"Paystack transferrecipient: network error ({type(exc).__name__})"
        ) from exc
    data = _unwrap(resp, "transferrecipient")
    code = data.get("recipient_code")
    if not isinstance(code, str) or not code:
        raise PaystackError(
            "Paystack transferrecipient: missing recipient_code", resp.status_code
        )
    return {"recipient_code": code}


async def initiate_transfer(
    *,
    amount_minor: int,
    recipient_code: str,
    reference: str,
    reason: str,
    currency: str | None = None,
    account_reference: str | None = None,
) -> dict[str, Any]:
    """Initiate an outbound Paystack Transfer from balance to a verified institutional recipient.

    ``account_reference`` is the account number typed at a paybill (a meter or
    admission number). Paystack requires it for M-PESA paybills.
    """
    if amount_minor <= 0:
        raise ValueError("amount_minor must be > 0")
    payload = {
        "source": "balance",
        "amount": amount_minor,
        "recipient": recipient_code,
        "reference": reference,
        "reason": reason[:100],
        "currency": (currency or settings.paystack_currency).upper(),
    }
    if account_reference:
        payload["account_reference"] = account_reference
    try:
        async with _client() as client:
            resp = await client.post("/transfer", json=payload, headers=_headers())
    except httpx.HTTPError as exc:
        raise PaystackError(
            f"Paystack transfer: network error ({type(exc).__name__})"
        ) from exc
    data = _unwrap(resp, "transfer")
    return {
        "transfer_code": data.get("transfer_code"),
        "reference": data.get("reference") or reference,
        "status": data.get("status") or "pending",
    }


async def verify_transfer(reference: str) -> str | None:
    """What Paystack knows about a transfer: its status, or None if it has none.

    Raises PaystackError when Paystack gives no clear answer. None covers both
    400 and 404, so send again only with the same reference: Paystack refuses a
    repeat, whereas a new reference would be a second payment.
    """
    try:
        async with _client() as client:
            resp = await client.get(
                f"/transfer/verify/{quote(reference, safe='')}", headers=_headers()
            )
    except httpx.HTTPError as exc:
        raise PaystackError(
            f"Paystack transfer verify: network error ({type(exc).__name__})"
        ) from exc
    if resp.status_code in (400, 404):
        return None
    data = _unwrap(resp, "transfer verify")
    status = data.get("status") if isinstance(data, dict) else None
    if not isinstance(status, str) or not status:
        raise PaystackError(
            "Paystack transfer verify: reply has no status", resp.status_code
        )
    return status.lower()


async def get_balance() -> list[dict[str, Any]]:
    """Fetch live Paystack ledger balances per currency."""
    try:
        async with _client() as client:
            resp = await client.get("/balance", headers=_headers())
    except httpx.HTTPError as exc:
        raise PaystackError(
            f"Paystack balance: network error ({type(exc).__name__})"
        ) from exc
    data = _unwrap(resp, "balance")
    return data if isinstance(data, list) else [data]

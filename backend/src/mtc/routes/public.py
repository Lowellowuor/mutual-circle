"""Public routes -- OTP-verified requester token issuance."""

import logging

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from mtc.auth.requester import allow_derived_token, start_session
from mtc.auth.phone_codes import (
    CODE_MINUTES,
    REQUESTER,
    kenyan_mobile,
    limit_ip,
    send_code,
    use_code,
)
from mtc.config import settings
from mtc.crypto import encrypt_phone, hash_phone, international
from mtc.db.main import get_conn
from mtc.tokens.hmac import issue_token
from mtc.utils.client_ip import get_client_ip

logger = logging.getLogger(__name__)
router = APIRouter(tags=["public"])


class TokenRequest(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)


class OtpVerifyRequest(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")


class TokenResponse(BaseModel):
    token: str


class VerifiedTokenResponse(TokenResponse):
    """`token` is the derived id the web portal uses. New clients keep only
    `session_token`: it expires and can be signed out (POST /tokens/logout)."""

    session_token: str
    expires_at: datetime


class OtpChallengeResponse(BaseModel):
    ok: bool = True
    expires_in_seconds: int = CODE_MINUTES * 60


async def _upsert_requester_and_issue(conn: asyncpg.Connection, phone: str) -> str:
    """One phone is one requester, however the number is typed.

    Someone already registered keeps the token they have.
    """
    phone_hash = hash_phone(phone)
    token = await conn.fetchval(
        "SELECT token_hash FROM requesters WHERE phone_hash = $1", phone_hash
    ) or issue_token(international(phone))
    await conn.execute(
        """
        INSERT INTO requesters (token_hash, phone_encrypted, phone_hash)
        VALUES ($1, $2, $3)
        ON CONFLICT (token_hash) DO UPDATE SET
            phone_encrypted = EXCLUDED.phone_encrypted,
            updated_at = now()
        """,
        token,
        encrypt_phone(phone),
        phone_hash,
    )
    # A new sign-in, so a signed-out or expired derived token works again.
    await allow_derived_token(conn, token)
    return token


@router.post("/tokens/otp/request", response_model=OtpChallengeResponse)
async def request_token_otp(
    body: TokenRequest,
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Send a 6-digit SMS verification code before issuing a requester X-Token."""
    phone = kenyan_mobile(body.phone)
    await limit_ip(conn, get_client_ip(request), "otp_request")
    await send_code(conn, REQUESTER, phone)
    return OtpChallengeResponse()


@router.post("/tokens/otp/verify", response_model=VerifiedTokenResponse)
async def verify_token_otp(
    body: OtpVerifyRequest,
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Verify the 6-digit SMS code and return the anonymous requester X-Token."""
    phone = kenyan_mobile(body.phone)
    await limit_ip(conn, get_client_ip(request), "otp_verify")
    async with conn.transaction():
        failure = await use_code(conn, REQUESTER, phone, body.code)
        if not failure:
            token = await _upsert_requester_and_issue(conn, phone)
    if failure:
        raise failure
    session_token, session_expires_at = await start_session(conn, token)
    return VerifiedTokenResponse(
        token=token, session_token=session_token, expires_at=session_expires_at
    )


@router.post("/tokens", response_model=TokenResponse)
async def create_token(
    body: TokenRequest,
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Direct token derivation (disabled in production; use /tokens/otp/request + /tokens/otp/verify)."""
    if settings.environment == "production" or settings.otp_required:
        raise HTTPException(
            403,
            "Direct token issuance disabled; verify phone ownership via /tokens/otp/request and /tokens/otp/verify",
        )
    phone = body.phone.strip()
    if not phone:
        raise HTTPException(400, "Phone number is required")
    try:
        token = await _upsert_requester_and_issue(conn, phone)
    except Exception as exc:
        logger.error("CRITICAL: failed to save requester phone: %s", type(exc).__name__)
        raise HTTPException(
            500, f"Failed to register requester: {type(exc).__name__}"
        ) from exc
    return TokenResponse(token=token)

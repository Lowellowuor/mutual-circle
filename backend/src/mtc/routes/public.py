"""Public routes -- OTP-verified requester token issuance."""
import logging
import secrets
from datetime import datetime, timedelta, timezone

import asyncpg
import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from mtc.config import settings
from mtc.crypto import encrypt_phone, hash_phone
from mtc.db.main import get_conn
from mtc.rate_limit.counter import RateLimitExceeded, check_ip_rate_limit
from mtc.sms.service import send_sms
from mtc.tokens.hmac import issue_token

logger = logging.getLogger(__name__)
router = APIRouter(tags=["public"])

OTP_TTL_MINUTES = 5
OTP_MAX_ATTEMPTS = 5


class TokenRequest(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)


class OtpVerifyRequest(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")


class TokenResponse(BaseModel):
    token: str


class OtpChallengeResponse(BaseModel):
    ok: bool = True
    expires_in_seconds: int = OTP_TTL_MINUTES * 60


def _mask_phone(phone: str) -> str:
    clean = phone.strip()
    if len(clean) <= 6:
        return "***"
    return f"{clean[:4]}****{clean[-3:]}"


async def _upsert_requester_and_issue(conn: asyncpg.Connection, phone: str) -> str:
    token = issue_token(phone)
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
        hash_phone(phone),
    )
    return token


@router.post("/tokens/otp/request", response_model=OtpChallengeResponse)
async def request_token_otp(
    body: TokenRequest,
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Send a 6-digit SMS verification code before issuing a requester X-Token."""
    phone = body.phone.strip()
    if not phone:
        raise HTTPException(400, "Phone number is required")

    client_ip = request.client.host if request.client else "unknown"
    try:
        await check_ip_rate_limit(conn, ip_address=client_ip, endpoint="otp_request")
    except RateLimitExceeded as exc:
        raise HTTPException(429, exc.reason) from exc

    code = f"{secrets.randbelow(1_000_000):06d}"
    code_hash = bcrypt.hashpw(code.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    p_hash = hash_phone(phone)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=OTP_TTL_MINUTES)

    await conn.execute(
        """
        INSERT INTO token_otp_challenges (phone_hash, code_hash, attempts, max_attempts, expires_at)
        VALUES ($1, $2, 0, $3, $4)
        ON CONFLICT (phone_hash) DO UPDATE SET
            code_hash = EXCLUDED.code_hash,
            attempts = 0,
            max_attempts = EXCLUDED.max_attempts,
            expires_at = EXCLUDED.expires_at,
            created_at = now()
        """,
        p_hash,
        code_hash,
        OTP_MAX_ATTEMPTS,
        expires_at,
    )

    msg = f"Mutual Circle verification code: {code}. Expires in {OTP_TTL_MINUTES} minutes."
    if settings.at_api_key:
        res = await send_sms(phone=phone, message=msg)
        if not res.get("ok"):
            logger.warning("OTP SMS delivery failed for %s: %s", _mask_phone(phone), res.get("error"))
            raise HTTPException(502, "Failed to deliver verification SMS")
    else:
        logger.info("OTP challenge created for %s (SMS provider unconfigured)", _mask_phone(phone))

    return OtpChallengeResponse()


@router.post("/tokens/otp/verify", response_model=TokenResponse)
async def verify_token_otp(
    body: OtpVerifyRequest,
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Verify the 6-digit SMS OTP and return the anonymous requester X-Token."""
    phone = body.phone.strip()
    p_hash = hash_phone(phone)
    row = await conn.fetchrow(
        """SELECT code_hash, attempts, max_attempts, expires_at
           FROM token_otp_challenges WHERE phone_hash = $1""",
        p_hash,
    )
    if not row:
        raise HTTPException(401, "Invalid or expired OTP code")

    if row["expires_at"] <= datetime.now(timezone.utc):
        await conn.execute("DELETE FROM token_otp_challenges WHERE phone_hash = $1", p_hash)
        raise HTTPException(401, "OTP code expired; request a new code")

    if row["attempts"] >= row["max_attempts"]:
        raise HTTPException(429, "Too many invalid OTP attempts; request a new code")

    if not bcrypt.checkpw(body.code.encode("utf-8"), row["code_hash"].encode("utf-8")):
        new_attempts = row["attempts"] + 1
        await conn.execute(
            "UPDATE token_otp_challenges SET attempts = $2 WHERE phone_hash = $1",
            p_hash,
            new_attempts,
        )
        if new_attempts >= row["max_attempts"]:
            raise HTTPException(429, "Too many invalid OTP attempts; request a new code")
        raise HTTPException(401, "Invalid OTP code")

    await conn.execute("DELETE FROM token_otp_challenges WHERE phone_hash = $1", p_hash)
    token = await _upsert_requester_and_issue(conn, phone)
    return TokenResponse(token=token)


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
        raise HTTPException(500, f"Failed to register requester: {type(exc).__name__}") from exc
    return TokenResponse(token=token)

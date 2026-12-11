"""SMS OTP authentication for the browser-based donor portal."""
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from mtc.auth.donor import SESSION_DAYS, token_digest
from mtc.crypto import hash_phone
from mtc.db.main import get_conn
from mtc.passwords import hash_secret, verify_secret
from mtc.rate_limit.counter import RateLimitExceeded, check_ip_rate_limit
from mtc.sms.service import send_sms
from mtc.utils.client_ip import get_client_ip

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/donor-auth", tags=["donor-auth"])
OTP_TTL_MINUTES = 5
OTP_MAX_ATTEMPTS = 5
OTP_MAX_SENDS_PER_HOUR = 5
OTP_RESEND_SECONDS = 60


class DonorPhoneBody(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)


class DonorVerifyBody(DonorPhoneBody):
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")


def _normalize_kenyan_phone(value: str) -> str:
    digits = re.sub(r"[^0-9]", "", value)
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif digits.startswith("7") or digits.startswith("1"):
        if len(digits) == 9:
            digits = "254" + digits
    elif digits.startswith("254") and len(digits) == 12:
        pass
    else:
        raise HTTPException(422, "Enter a valid Kenyan mobile number, e.g. 0712345678")
    if not re.fullmatch(r"254[17]\d{8}", digits):
        raise HTTPException(422, "Enter a valid Kenyan mobile number")
    return "+" + digits


@router.post("/otp/request")
async def request_donor_otp(
    body: DonorPhoneBody,
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
):
    phone = _normalize_kenyan_phone(body.phone)
    phone_hash = hash_phone(phone)
    ip = get_client_ip(request)
    try:
        await check_ip_rate_limit(conn, ip_address=ip, endpoint="otp_request")
    except RateLimitExceeded as exc:
        raise HTTPException(429, exc.reason) from exc

    now = datetime.now(UTC)
    async with conn.transaction():
        row = await conn.fetchrow(
            "SELECT send_count, window_started_at, resend_after FROM donor_otp_challenges WHERE phone_hash=$1 FOR UPDATE",
            phone_hash,
        )
        if row and row["resend_after"] > now:
            raise HTTPException(429, "Please wait before requesting another code")
        if row and row["window_started_at"] > now - timedelta(hours=1) and row["send_count"] >= OTP_MAX_SENDS_PER_HOUR:
            raise HTTPException(429, "Too many codes requested. Try again in an hour")

        code = f"{secrets.randbelow(1_000_000):06d}"
        code_hash = await hash_secret(code)
        expires_at = now + timedelta(minutes=OTP_TTL_MINUTES)
        await conn.execute(
            """INSERT INTO donor_otp_challenges
                 (phone_hash, code_hash, expires_at, attempts, send_count, window_started_at, resend_after)
               VALUES ($1,$2,$3,0,1,$4,$5)
               ON CONFLICT (phone_hash) DO UPDATE SET
                 code_hash=EXCLUDED.code_hash,
                 expires_at=EXCLUDED.expires_at,
                 attempts=0,
                 send_count=CASE WHEN donor_otp_challenges.window_started_at <= now() - interval '1 hour'
                                 THEN 1 ELSE donor_otp_challenges.send_count + 1 END,
                 window_started_at=CASE WHEN donor_otp_challenges.window_started_at <= now() - interval '1 hour'
                                        THEN now() ELSE donor_otp_challenges.window_started_at END,
                 resend_after=EXCLUDED.resend_after,
                 created_at=now()""",
            phone_hash, code_hash, expires_at, now, now + timedelta(seconds=OTP_RESEND_SECONDS),
        )

    try:
        result = await send_sms(
            phone=phone,
            message=f"Mutual Circle donor sign-in code: {code}. Expires in {OTP_TTL_MINUTES} minutes. Do not share it.",
        )
    except Exception as exc:
        logger.warning("Donor OTP SMS provider error: %s", type(exc).__name__)
        raise HTTPException(502, "Could not deliver the verification code") from exc
    if not result.get("ok"):
        logger.warning("Donor OTP SMS delivery failed (%s)", result.get("error", "unknown"))
        raise HTTPException(502, "Could not deliver the verification code. Please try again after the resend delay.")
    return {"ok": True, "expires_in_seconds": OTP_TTL_MINUTES * 60}


@router.post("/otp/verify")
async def verify_donor_otp(
    body: DonorVerifyBody,
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        await check_ip_rate_limit(
            conn,
            ip_address=get_client_ip(request),
            endpoint="otp_verify",
        )
    except RateLimitExceeded as exc:
        raise HTTPException(429, exc.reason) from exc

    phone = _normalize_kenyan_phone(body.phone)
    phone_hash = hash_phone(phone)
    failure: tuple[int, str] | None = None
    donor_hash: str | None = None

    async with conn.transaction():
        challenge = await conn.fetchrow(
            "SELECT code_hash, attempts, expires_at FROM donor_otp_challenges WHERE phone_hash=$1 FOR UPDATE",
            phone_hash,
        )
        if not challenge:
            failure = (401, "Invalid or expired code")
        elif challenge["expires_at"] <= datetime.now(UTC):
            await conn.execute("DELETE FROM donor_otp_challenges WHERE phone_hash=$1", phone_hash)
            failure = (401, "Code expired. Request a new one")
        elif challenge["attempts"] >= OTP_MAX_ATTEMPTS:
            failure = (429, "Too many incorrect attempts. Request a new code")
        elif not await verify_secret(body.code, challenge["code_hash"]):
            attempts = await conn.fetchval(
                "UPDATE donor_otp_challenges SET attempts=attempts+1 WHERE phone_hash=$1 RETURNING attempts",
                phone_hash,
            )
            failure = (429 if attempts >= OTP_MAX_ATTEMPTS else 401,
                       "Too many incorrect attempts. Request a new code" if attempts >= OTP_MAX_ATTEMPTS else "Incorrect code")
        else:
            profile = await conn.fetchrow(
                "SELECT donor_hash FROM donor_profiles WHERE phone_hash=$1",
                phone_hash,
            )
            if profile:
                donor_hash = str(profile["donor_hash"])
            else:
                # Deliberately create a new identity. Legacy donor_hash values are
                # never inferred from browser storage or claimed by phone matching.
                donor_hash = secrets.token_hex(32)
                await conn.execute(
                    "INSERT INTO donor_profiles (donor_hash, phone_hash) VALUES ($1,$2)",
                    donor_hash, phone_hash,
                )
            await conn.execute("DELETE FROM donor_otp_challenges WHERE phone_hash=$1", phone_hash)

    if failure:
        raise HTTPException(failure[0], failure[1])

    session_token = secrets.token_urlsafe(48)
    expires_at = datetime.now(UTC) + timedelta(days=SESSION_DAYS)
    await conn.execute(
        """INSERT INTO donor_sessions (donor_hash, phone_hash, token_hash, expires_at)
           VALUES ($1,$2,$3,$4)""",
        donor_hash, phone_hash, token_digest(session_token), expires_at,
    )
    return {"session_token": session_token, "expires_at": expires_at.isoformat()}


@router.post("/logout")
async def logout_donor(
    x_donor_session: str = Header(..., alias="X-Donor-Session"),
    conn: asyncpg.Connection = Depends(get_conn),
):
    if not x_donor_session or len(x_donor_session) < 40:
        raise HTTPException(401, "Invalid donor session")
    await conn.execute(
        "UPDATE donor_sessions SET revoked_at=now() WHERE token_hash=$1 AND revoked_at IS NULL",
        token_digest(x_donor_session),
    )
    return {"ok": True}

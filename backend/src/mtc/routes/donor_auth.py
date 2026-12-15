"""SMS OTP authentication for the browser-based donor portal."""
import secrets
from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from mtc.auth.donor import SESSION_DAYS, token_digest
from mtc.auth.phone_codes import (
    CODE_MINUTES,
    DONOR,
    kenyan_mobile,
    limit_ip,
    send_code,
    use_code,
)
from mtc.crypto import hash_phone
from mtc.db.main import get_conn
from mtc.utils.client_ip import get_client_ip

router = APIRouter(prefix="/donor-auth", tags=["donor-auth"])


class DonorPhoneBody(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)


class DonorVerifyBody(DonorPhoneBody):
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")


@router.post("/otp/request")
async def request_donor_otp(
    body: DonorPhoneBody,
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
):
    phone = kenyan_mobile(body.phone)
    await limit_ip(conn, get_client_ip(request), "otp_request")
    await send_code(conn, DONOR, phone)
    return {"ok": True, "expires_in_seconds": CODE_MINUTES * 60}


@router.post("/otp/verify")
async def verify_donor_otp(
    body: DonorVerifyBody,
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
):
    phone = kenyan_mobile(body.phone)
    await limit_ip(conn, get_client_ip(request), "otp_verify")
    phone_hash = hash_phone(phone)

    async with conn.transaction():
        failure = await use_code(conn, DONOR, phone, body.code)
        if not failure:
            donor_hash = await conn.fetchval(
                "SELECT donor_hash FROM donor_profiles WHERE phone_hash=$1",
                phone_hash,
            )
            if not donor_hash:
                # Deliberately create a new identity. Legacy donor_hash values are
                # never inferred from browser storage or claimed by phone matching.
                donor_hash = secrets.token_hex(32)
                await conn.execute(
                    "INSERT INTO donor_profiles (donor_hash, phone_hash) VALUES ($1,$2)",
                    donor_hash, phone_hash,
                )
    if failure:
        raise failure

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

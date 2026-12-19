"""The signed-in requester's own account: sign-out, profile, limits, pickups.

Everything here is scoped to the requester behind X-Token. No route takes
another requester's id.
"""

from typing import Annotated, Literal

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints

from mtc.auth.phone_change import change_phone, kenyan_mobile, send_change_code
from mtc.auth.requester import require_requester, revoke_all_tokens, revoke_token
from mtc.crypto import decrypt_phone
from mtc.db.main import get_conn
from mtc.db.rls import requester_rls_scope
from mtc.rate_limit.counter import RateLimitExceeded, check_ip_rate_limit
from mtc.requests_.lifecycle import helped_total
from mtc.requests_.limits import get_limits
from mtc.requests_.pickups import list_lockers, list_pickups
from mtc.routes.privacy import erase_subject_data
from mtc.utils.client_ip import get_client_ip

router = APIRouter(tags=["requester-account"])

Nickname = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _.'-]{1,19}$"
    ),
]
Area = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9 .,'/()-]{1,39}$"
    ),
]


class NicknameBody(BaseModel):
    nickname: Nickname


class RegistrationBody(BaseModel):
    area: Area
    household_size: int = Field(..., ge=1, le=20)
    main_need: Literal["swap_bundle", "utility", "school_fee", "hospital_invoice"]
    consent: Literal[True]


class PhoneBody(BaseModel):
    phone: str = Field(..., min_length=9, max_length=20)


class PhoneCodeBody(PhoneBody):
    code: str = Field(..., pattern=r"^\d{6}$")


async def _limit_ip(conn: asyncpg.Connection, request: Request, endpoint: str) -> None:
    try:
        await check_ip_rate_limit(
            conn, ip_address=get_client_ip(request), endpoint=endpoint
        )
    except RateLimitExceeded as exc:
        raise HTTPException(429, exc.reason) from exc


def _masked(phone_encrypted: str | None) -> str:
    """+254 712 *** 678. The full number never leaves the server."""
    if not phone_encrypted:
        return ""
    try:
        digits = kenyan_mobile(decrypt_phone(phone_encrypted))
    except (ValueError, HTTPException):
        return ""
    return f"+254 {digits[4:7]} *** {digits[-3:]}"


async def _profile(conn: asyncpg.Connection, token_hash: str) -> dict:
    async with requester_rls_scope(conn, token_hash):
        profile = await conn.fetchrow(
            """SELECT nickname, area, main_need, registered_at
               FROM requester_profiles WHERE token_hash = $1""",
            token_hash,
        )
    household = await conn.fetchval(
        "SELECT household_size FROM household_declarations WHERE token_hash = $1",
        token_hash,
    )
    phone = await conn.fetchval(
        "SELECT phone_encrypted FROM requesters WHERE token_hash = $1", token_hash
    )
    return {
        "nickname": profile["nickname"] if profile else "",
        "phone_masked": _masked(phone),
        "registered": bool(profile and profile["registered_at"]),
        "area": profile["area"] if profile else None,
        "household_size": household,
        "main_need": profile["main_need"] if profile else None,
    }


@router.post("/tokens/logout")
async def logout(
    x_token: str = Header(..., alias="X-Token"),
    _requester: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """End this sign-in on the server. The same token gets 401 from now on."""
    await revoke_token(conn, x_token)
    return {"ok": True}


@router.get("/me")
async def get_me(
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return await _profile(conn, token)


@router.patch("/me")
async def update_me(
    body: NicknameBody,
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    async with requester_rls_scope(conn, token):
        await conn.execute(
            """INSERT INTO requester_profiles (token_hash, nickname) VALUES ($1, $2)
               ON CONFLICT (token_hash) DO UPDATE
               SET nickname = EXCLUDED.nickname, updated_at = now()""",
            token,
            body.nickname,
        )
    return await _profile(conn, token)


@router.post("/me/registration")
async def register(
    body: RegistrationBody,
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Save the registration answers. Consent is required and its time is kept."""
    async with conn.transaction():
        async with requester_rls_scope(conn, token):
            await conn.execute(
                """INSERT INTO requester_profiles
                       (token_hash, area, main_need, consented_at, registered_at)
                   VALUES ($1, $2, $3, now(), now())
                   ON CONFLICT (token_hash) DO UPDATE
                   SET area = EXCLUDED.area, main_need = EXCLUDED.main_need,
                       consented_at = now(), updated_at = now(),
                       registered_at = COALESCE(requester_profiles.registered_at, now())""",
                token,
                body.area,
                body.main_need,
            )
        await conn.execute(
            """INSERT INTO household_declarations (token_hash, household_size)
               VALUES ($1, $2)
               ON CONFLICT (token_hash) DO UPDATE
               SET household_size = EXCLUDED.household_size, updated_at = now()""",
            token,
            body.household_size,
        )
    return await _profile(conn, token)


@router.get("/me/helped")
async def my_helped_total(
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """What this requester has been helped with, over all their requests."""
    return await helped_total(conn, token_hash=token)


@router.get("/me/limits")
async def my_limits(
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return {"limits": await get_limits(conn, token)}


@router.post("/me/phone/start")
async def start_phone_change(
    body: PhoneBody,
    request: Request,
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Text a code to the new number."""
    phone = kenyan_mobile(body.phone)
    await _limit_ip(conn, request, "otp_request")
    await send_change_code(conn, token_hash=token, new_phone=phone)
    return {"ok": True, "expires_in_seconds": 300}


@router.post("/me/phone/verify")
async def verify_phone_change(
    body: PhoneCodeBody,
    request: Request,
    x_token: str = Header(..., alias="X-Token"),
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Check the code and move the account to the new number."""
    phone = kenyan_mobile(body.phone)
    await _limit_ip(conn, request, "otp_verify")
    await change_phone(
        conn, token_hash=token, current_token=x_token, new_phone=phone, code=body.code
    )
    return await _profile(conn, token)


@router.delete("/me")
async def delete_me(
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Delete the account: the ODPC erasure, then sign out everywhere.

    409 while a request is in flight, exactly like POST /privacy/erase.
    """
    result = await erase_subject_data(token=token, conn=conn)
    await revoke_all_tokens(conn, token)
    return result


@router.get("/lockers")
async def lockers(
    _token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return {"lockers": await list_lockers(conn)}


@router.get("/pickups/mine")
async def my_pickups(
    token: str = Depends(require_requester),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return {"pickups": await list_pickups(conn, token_hash=token)}

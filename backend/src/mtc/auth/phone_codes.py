"""SMS sign-in codes for requesters and donors, with limits for each phone number.

Both sign-ins share one set of limits per phone, whatever the IP address. Nothing
here looks at whether a number is registered, so every reply is the same either
way. Failures are returned, not raised, where the counting has to be committed.
"""

import logging
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import HTTPException

from mtc.audit.log import append_audit
from mtc.config import settings
from mtc.crypto import hash_phone
from mtc.passwords import hash_secret, verify_secret
from mtc.rate_limit.counter import RateLimitExceeded, check_ip_rate_limit
from mtc.sms.service import send_sms

logger = logging.getLogger(__name__)

CODE_MINUTES = 5
MAX_SENDS_PER_HOUR = 5
MAX_SENDS_PER_DAY = 10
MAX_WRONG_CODES = 5  # within an hour
LOCK_MINUTES = 15

HOUR, DAY = timedelta(hours=1), timedelta(days=1)


@dataclass(frozen=True)
class SignIn:
    """One of the two sign-ins. `table` is a constant, never user input."""

    name: str
    table: str
    message: str
    cooldown: timedelta


# 30 seconds is what the website and the mobile app count down before a resend.
REQUESTER = SignIn(
    "requester",
    "token_otp_challenges",
    "Mutual Circle verification code: {code}. Expires in {minutes} minutes.",
    timedelta(seconds=30),
)
DONOR = SignIn(
    "donor",
    "donor_otp_challenges",
    "Mutual Circle donor sign-in code: {code}. Expires in {minutes} minutes. Do not share it.",
    timedelta(seconds=60),
)

_unmatchable: str | None = None


def kenyan_mobile(value: str) -> str:
    """+2547XXXXXXXX, however it was typed. Anything else is refused, so one
    phone cannot pass for several."""
    digits = re.sub(r"[^0-9]", "", value)
    if len(digits) == 10 and digits.startswith("0"):
        digits = "254" + digits[1:]
    elif len(digits) == 9:
        digits = "254" + digits
    if not re.fullmatch(r"254[17][0-9]{8}", digits):
        raise HTTPException(422, "Enter a valid Kenyan mobile number, e.g. 0712345678")
    return "+" + digits


async def limit_ip(conn: asyncpg.Connection, ip: str, endpoint: str) -> None:
    try:
        await check_ip_rate_limit(conn, ip_address=ip, endpoint=endpoint)
    except RateLimitExceeded as exc:
        raise HTTPException(429, exc.reason) from exc


def _too_many(message: str, until: datetime, now: datetime) -> HTTPException:
    seconds = max(1, int((until - now).total_seconds()) + 1)
    return HTTPException(429, message, headers={"Retry-After": str(seconds)})


def _locked(until: datetime, now: datetime) -> HTTPException:
    return _too_many("Too many wrong codes. Try again in 15 minutes.", until, now)


async def _hold_limits(conn: asyncpg.Connection, phone_hash: str) -> asyncpg.Record:
    """This phone's limits, held until the transaction ends: one try at a time."""
    await conn.execute(
        "INSERT INTO phone_code_limits (phone_hash) VALUES ($1) ON CONFLICT DO NOTHING",
        phone_hash,
    )
    return await conn.fetchrow(
        "SELECT sent_at, wrong_at, locked_until FROM phone_code_limits"
        " WHERE phone_hash = $1 FOR UPDATE",
        phone_hash,
    )


async def send_code(conn: asyncpg.Connection, sign_in: SignIn, phone: str) -> None:
    """Text a new code. `phone` comes from kenyan_mobile()."""
    phone_hash = hash_phone(phone)
    code = f"{secrets.randbelow(1_000_000):06d}"
    code_hash = await hash_secret(code)

    async with conn.transaction():
        limits = await _hold_limits(conn, phone_hash)
        now = datetime.now(UTC)
        if limits["locked_until"] and limits["locked_until"] > now:
            raise _locked(limits["locked_until"], now)
        sent = sorted(t for t in limits["sent_at"] if t > now - DAY)
        if sent and sent[-1] + sign_in.cooldown > now:
            raise _too_many(
                "Please wait before asking for another code.", sent[-1] + sign_in.cooldown, now
            )
        if len(sent) >= MAX_SENDS_PER_DAY:
            raise _too_many(
                "Too many codes requested. Try again tomorrow.",
                sent[-MAX_SENDS_PER_DAY] + DAY,
                now,
            )
        if len([t for t in sent if t > now - HOUR]) >= MAX_SENDS_PER_HOUR:
            raise _too_many(
                "Too many codes requested. Try again in an hour.",
                sent[-MAX_SENDS_PER_HOUR] + HOUR,
                now,
            )
        # Counted before sending, so a failing provider cannot be used to retry freely.
        await conn.execute(
            "UPDATE phone_code_limits SET sent_at = $2, updated_at = now() WHERE phone_hash = $1",
            phone_hash,
            [*sent, now],
        )
        await conn.execute(
            f"""INSERT INTO {sign_in.table} (phone_hash, code_hash, expires_at, attempts)
                VALUES ($1, $2, $3, 0)
                ON CONFLICT (phone_hash) DO UPDATE SET
                  code_hash = EXCLUDED.code_hash, expires_at = EXCLUDED.expires_at,
                  attempts = 0, created_at = now()""",
            phone_hash,
            code_hash,
            now + timedelta(minutes=CODE_MINUTES),
        )

    if not settings.at_api_key and settings.environment in ("development", "test"):
        logger.info("%s sign-in code created, but no SMS provider is set", sign_in.name)
        return
    try:
        result = await send_sms(
            phone=phone, message=sign_in.message.format(code=code, minutes=CODE_MINUTES)
        )
    except Exception as exc:
        logger.warning("Sign-in code SMS error: %s", type(exc).__name__)
        raise HTTPException(502, "Could not send the code. Please try again.") from exc
    if not result.get("ok"):
        logger.warning("Sign-in code SMS refused: %s", result.get("error", "unknown"))
        raise HTTPException(502, "Could not send the code. Please try again.")


async def use_code(
    conn: asyncpg.Connection, sign_in: SignIn, phone: str, code: str
) -> HTTPException | None:
    """Check a code and use it up. None means it was right.

    Call inside a transaction, and raise what this returns only after the
    transaction has committed. Otherwise the wrong try is not counted.
    """
    global _unmatchable
    phone_hash = hash_phone(phone)
    limits = await _hold_limits(conn, phone_hash)
    now = datetime.now(UTC)
    if limits["locked_until"] and limits["locked_until"] > now:
        return _locked(limits["locked_until"], now)

    live_hash = await conn.fetchval(
        f"SELECT code_hash FROM {sign_in.table} WHERE phone_hash = $1 AND expires_at > $2",
        phone_hash,
        now,
    )
    # With no code waiting, do the same work, so the time taken says nothing.
    _unmatchable = _unmatchable or await hash_secret(secrets.token_hex(16))
    if await verify_secret(code, live_hash or _unmatchable) and live_hash:
        await conn.execute(
            f"DELETE FROM {sign_in.table} WHERE phone_hash = $1",
            phone_hash,
        )
        await conn.execute(
            "UPDATE phone_code_limits SET wrong_at = '{}', locked_until = NULL, updated_at = now()"
            " WHERE phone_hash = $1",
            phone_hash,
        )
        return None

    wrong = [*(t for t in limits["wrong_at"] if t > now - HOUR), now]
    if len(wrong) < MAX_WRONG_CODES:
        await conn.execute(
            "UPDATE phone_code_limits SET wrong_at = $2, updated_at = now() WHERE phone_hash = $1",
            phone_hash,
            wrong,
        )
        return HTTPException(401, "That code is wrong or has expired.")

    until = now + timedelta(minutes=LOCK_MINUTES)
    await conn.execute(
        "UPDATE phone_code_limits SET wrong_at = '{}', locked_until = $2, updated_at = now()"
        " WHERE phone_hash = $1",
        phone_hash,
        until,
    )
    for table in (REQUESTER.table, DONOR.table):
        await conn.execute(
            f"DELETE FROM {table} WHERE phone_hash = $1",
            phone_hash,
        )
    await append_audit(
        conn,
        actor_role="system",
        actor_id=None,
        action=f"Locked SMS sign-in for a phone after {MAX_WRONG_CODES} wrong codes",
        # Enough of the keyed hash to see repeats. It cannot be turned back into a number.
        metadata={
            "phone_ref": phone_hash[:12],
            "sign_in": sign_in.name,
            "locked_minutes": LOCK_MINUTES,
        },
    )
    return _locked(until, now)

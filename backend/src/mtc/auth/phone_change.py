"""Moving a requester's account to a new phone number, checked by SMS code.

The code is bound to both the signed-in account and the new number. Wrong codes
answer 400, not 401: on a signed-in call a 401 means the session ended.
"""

import logging
import re
import secrets
from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import HTTPException

from mtc.audit.log import append_audit
from mtc.auth.requester import revoke_all_tokens
from mtc.crypto import decrypt_phone, encrypt_phone, hash_phone
from mtc.notifications.service import notify
from mtc.passwords import hash_secret, verify_secret
from mtc.sms.service import send_sms

logger = logging.getLogger(__name__)

CODE_MINUTES = 5
MAX_ATTEMPTS = 5
MAX_SENDS_PER_HOUR = 5
RESEND_SECONDS = 60


def kenyan_mobile(value: str) -> str:
    """+2547XXXXXXXX or +2541XXXXXXXX, however it was typed. 422 for anything else."""
    digits = re.sub(r"[\s()-]", "", value).removeprefix("+")
    if re.fullmatch(r"0[17]\d{8}", digits):
        digits = "254" + digits[1:]
    elif re.fullmatch(r"[17]\d{8}", digits):
        digits = "254" + digits
    if not re.fullmatch(r"254[17]\d{8}", digits):
        raise HTTPException(422, "Enter a valid Kenyan mobile number")
    return "+" + digits


def _too_many(message: str, wait: timedelta) -> HTTPException:
    seconds = max(1, int(wait.total_seconds()))
    return HTTPException(429, message, headers={"Retry-After": str(seconds)})


async def send_change_code(
    conn: asyncpg.Connection, *, token_hash: str, new_phone: str
) -> None:
    phone_hash = hash_phone(new_phone)
    now = datetime.now(UTC)
    async with conn.transaction():
        # One change at a time, per account and per number being texted.
        for key in sorted((token_hash, phone_hash)):
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext('phone_change:' || $1))", key
            )
        current = await conn.fetchval(
            "SELECT phone_hash FROM requesters WHERE token_hash = $1", token_hash
        )
        if current == phone_hash:
            raise HTTPException(409, "That is already your number")

        busy_until = await conn.fetchval(
            """SELECT max(resend_after) FROM requester_phone_changes
               WHERE token_hash = $1 OR new_phone_hash = $2""",
            token_hash,
            phone_hash,
        )
        if busy_until and busy_until > now:
            raise _too_many(
                "Please wait before requesting another code", busy_until - now
            )
        row = await conn.fetchrow(
            """SELECT send_count, window_started_at FROM requester_phone_changes
               WHERE token_hash = $1""",
            token_hash,
        )
        in_window = row and row["window_started_at"] > now - timedelta(hours=1)
        if in_window and row["send_count"] >= MAX_SENDS_PER_HOUR:
            raise _too_many(
                "Too many codes requested. Try again in an hour",
                row["window_started_at"] + timedelta(hours=1) - now,
            )

        code = f"{secrets.randbelow(1_000_000):06d}"
        await conn.execute(
            """INSERT INTO requester_phone_changes
                   (token_hash, new_phone_hash, code_hash, expires_at, send_count,
                    window_started_at, resend_after)
               VALUES ($1, $2, $3, $4, $5, $6, $7)
               ON CONFLICT (token_hash) DO UPDATE SET
                   new_phone_hash = EXCLUDED.new_phone_hash,
                   code_hash = EXCLUDED.code_hash,
                   attempts = 0,
                   expires_at = EXCLUDED.expires_at,
                   send_count = EXCLUDED.send_count,
                   window_started_at = EXCLUDED.window_started_at,
                   resend_after = EXCLUDED.resend_after""",
            token_hash,
            phone_hash,
            await hash_secret(code),
            now + timedelta(minutes=CODE_MINUTES),
            row["send_count"] + 1 if in_window else 1,
            row["window_started_at"] if in_window else now,
            now + timedelta(seconds=RESEND_SECONDS),
        )

    try:
        result = await send_sms(
            phone=new_phone,
            message=(
                f"Mutual Circle code to change your phone number: {code}. "
                f"Expires in {CODE_MINUTES} minutes. Do not share it."
            ),
        )
        delivered = bool(result.get("ok"))
    except Exception as exc:
        logger.warning("Phone change SMS provider error: %s", type(exc).__name__)
        delivered = False
    if not delivered:
        raise HTTPException(502, "Could not deliver the verification code")


async def _check_code(
    conn: asyncpg.Connection, token_hash: str, phone_hash: str, code: str
) -> HTTPException | None:
    """None if the code is right (and now used up), else the error to raise."""
    row = await conn.fetchrow(
        """SELECT code_hash, attempts, expires_at FROM requester_phone_changes
           WHERE token_hash = $1 AND new_phone_hash = $2 FOR UPDATE""",
        token_hash,
        phone_hash,
    )
    locked = HTTPException(429, "Too many incorrect attempts. Request a new code")
    if row is None or row["expires_at"] <= datetime.now(UTC):
        return HTTPException(400, "Code expired. Request a new one")
    if row["attempts"] >= MAX_ATTEMPTS:
        return locked
    if not await verify_secret(code, row["code_hash"]):
        attempts = await conn.fetchval(
            """UPDATE requester_phone_changes SET attempts = attempts + 1
               WHERE token_hash = $1 RETURNING attempts""",
            token_hash,
        )
        return (
            locked if attempts >= MAX_ATTEMPTS else HTTPException(400, "Incorrect code")
        )
    # Spent, but the row stays so the hourly send limit still counts.
    await conn.execute(
        "UPDATE requester_phone_changes SET expires_at = now() WHERE token_hash = $1",
        token_hash,
    )
    return None


async def change_phone(
    conn: asyncpg.Connection,
    *,
    token_hash: str,
    current_token: str,
    new_phone: str,
    code: str,
) -> None:
    """Check the code, move the account, and sign out every other device."""
    phone_hash = hash_phone(new_phone)
    old_phone: str | None = None
    try:
        async with conn.transaction():
            failure = await _check_code(conn, token_hash, phone_hash, code)
            if failure is None:
                taken = await conn.fetchval(
                    "SELECT 1 FROM requesters WHERE phone_hash = $1 AND token_hash <> $2",
                    phone_hash,
                    token_hash,
                )
                if taken:
                    failure = HTTPException(409, "That number already has an account")
            if failure is None:
                encrypted = await conn.fetchval(
                    "SELECT phone_encrypted FROM requesters WHERE token_hash = $1",
                    token_hash,
                )
                if encrypted:
                    try:
                        old_phone = decrypt_phone(encrypted)
                    except ValueError:
                        logger.error("Phone change: old number could not be decrypted")
                await conn.execute(
                    """INSERT INTO requesters
                           (token_hash, phone_encrypted, phone_hash, phone_changed_at)
                       VALUES ($1, $2, $3, now())
                       ON CONFLICT (token_hash) DO UPDATE SET
                           phone_encrypted = EXCLUDED.phone_encrypted,
                           phone_hash = EXCLUDED.phone_hash,
                           phone_changed_at = now(),
                           updated_at = now()""",
                    token_hash,
                    encrypt_phone(new_phone),
                    phone_hash,
                )
                await revoke_all_tokens(conn, token_hash, keep=current_token)
                await append_audit(
                    conn,
                    actor_role="system",
                    actor_id="requester-phone-change",
                    action="Requester phone number changed",
                    target_hash=token_hash,
                )
    except asyncpg.UniqueViolationError:
        # Someone registered this number between the check and the update.
        failure = HTTPException(409, "That number already has an account")
    # Raised only now, so a counted wrong attempt is committed, not rolled back.
    if failure is not None:
        raise failure

    # Tell the old number, in case this was not its owner's doing.
    await notify(conn, token_hash, None, "phone_changed", phone=old_phone)

"""Short-lived SMS codes for staff sign-in, an alternative to the authenticator.

Six digits are easy to guess, so the limits do the work: five minutes to live,
five wrong tries, one code at a time, and a cap on how many can be sent.
"""

import hashlib
import hmac
import secrets

import asyncpg

TTL_MINUTES = 5
MAX_ATTEMPTS = 5
MIN_GAP_SECONDS = 60
MAX_PER_HOUR = 5


def _hash(account_id: str, code: str) -> str:
    return hashlib.sha256(f"sms:{account_id}:{code}".encode()).hexdigest()


async def issue(conn: asyncpg.Connection, account_id: str) -> str | None:
    """Make a new code and end any older one. None means: too soon or too many."""
    row = await conn.fetchrow(
        """SELECT count(*) FILTER (WHERE created_at > now() - interval '1 hour') AS n,
                  coalesce(extract(epoch FROM now() - max(created_at)), 1000000) AS age
           FROM staff_sms_codes WHERE account_id = $1""",
        account_id,
    )
    if row["n"] >= MAX_PER_HOUR or float(row["age"]) < MIN_GAP_SECONDS:
        return None
    await conn.execute(
        "UPDATE staff_sms_codes SET used_at = now() WHERE account_id = $1 AND used_at IS NULL",
        account_id,
    )
    code = f"{secrets.randbelow(10**6):06d}"
    await conn.execute(
        """INSERT INTO staff_sms_codes (account_id, code_hash, expires_at)
           VALUES ($1, $2, now() + make_interval(mins => $3))""",
        account_id,
        _hash(account_id, code),
        TTL_MINUTES,
    )
    return code


async def use(conn: asyncpg.Connection, account_id: str, code: str) -> bool:
    """Spend the newest live code. Call inside the sign-in transaction."""
    row = await conn.fetchrow(
        """SELECT id, code_hash, attempts FROM staff_sms_codes
           WHERE account_id = $1 AND used_at IS NULL AND expires_at > now()
           ORDER BY created_at DESC LIMIT 1 FOR UPDATE""",
        account_id,
    )
    if row is None or row["attempts"] >= MAX_ATTEMPTS:
        return False
    if not hmac.compare_digest(row["code_hash"], _hash(account_id, code)):
        await conn.execute(
            "UPDATE staff_sms_codes SET attempts = attempts + 1 WHERE id = $1", row["id"]
        )
        return False
    await conn.execute("UPDATE staff_sms_codes SET used_at = now() WHERE id = $1", row["id"])
    return True

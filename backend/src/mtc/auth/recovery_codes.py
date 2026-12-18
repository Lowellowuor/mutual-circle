"""One-time recovery codes: a stand-in for the authenticator, ten at a time.

A code carries about 78 random bits, so a plain SHA-256 is enough: there is
nothing to guess from. The hash is bound to the account it belongs to.
"""

import hashlib
import secrets

import asyncpg

HOW_MANY = 10
# No 0/O, 1/I/L or U: these are copied by hand, often in a hurry.
_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
_GROUPS, _GROUP_LENGTH = 4, 4


def _new_code() -> str:
    return "-".join(
        "".join(secrets.choice(_ALPHABET) for _ in range(_GROUP_LENGTH))
        for _ in range(_GROUPS)
    )


def _hash(account_id: str, code: str) -> str:
    """Spaces, dashes and lower case do not matter when typing a code."""
    plain = "".join(c for c in code.upper() if c.isalnum())
    return hashlib.sha256(f"{account_id}:{plain}".encode()).hexdigest()


async def discard(conn: asyncpg.Connection, account_id: str) -> None:
    await conn.execute(
        "DELETE FROM staff_recovery_codes WHERE account_id = $1", account_id
    )


async def replace(conn: asyncpg.Connection, account_id: str) -> list[str]:
    """Make a new set and end the old one. The codes are returned only here."""
    codes: set[str] = set()
    while len(codes) < HOW_MANY:
        codes.add(_new_code())
    await discard(conn, account_id)
    await conn.execute(
        """INSERT INTO staff_recovery_codes (account_id, code_hash)
           SELECT $1, unnest($2::text[])""",
        account_id,
        [_hash(account_id, code) for code in codes],
    )
    return sorted(codes)


async def use(conn: asyncpg.Connection, account_id: str, code: str) -> bool:
    """Spend a code. One statement, so two requests cannot both use it."""
    return bool(
        await conn.fetchval(
            """UPDATE staff_recovery_codes SET used_at = now()
               WHERE account_id = $1 AND code_hash = $2 AND used_at IS NULL
               RETURNING TRUE""",
            account_id,
            _hash(account_id, code),
        )
    )


async def left(conn: asyncpg.Connection, account_id: str) -> int:
    return int(
        await conn.fetchval(
            "SELECT count(*) FROM staff_recovery_codes WHERE account_id = $1 AND used_at IS NULL",
            account_id,
        )
    )

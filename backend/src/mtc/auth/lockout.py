"""Brute-force lockout shared by every staff sign-in path (table pin_lockouts)."""

import asyncpg
from fastapi import HTTPException

MAX_STAFF_LOGIN_FAILURES = 5
STAFF_LOCKOUT_MINUTES = 15


async def check_lockout(conn: asyncpg.Connection, scope_key: str) -> None:
    row = await conn.fetchrow(
        """SELECT (locked_until IS NOT NULL AND locked_until > now()) AS is_locked
           FROM pin_lockouts WHERE scope_key = $1""",
        scope_key,
    )
    if row and row["is_locked"]:
        raise HTTPException(
            429, "Too many failed login attempts; account or IP temporarily locked"
        )


async def record_failure(conn: asyncpg.Connection, scope_key: str) -> None:
    await conn.execute(
        """INSERT INTO pin_lockouts (scope_key, failed_attempts, locked_until, updated_at)
           VALUES (
               $1,
               1,
               CASE WHEN 1 >= $2 THEN now() + make_interval(mins => $3) ELSE NULL END,
               now()
           )
           ON CONFLICT (scope_key) DO UPDATE
             SET failed_attempts = CASE
                     WHEN pin_lockouts.locked_until IS NOT NULL AND pin_lockouts.locked_until <= now() THEN 1
                     ELSE pin_lockouts.failed_attempts + 1
                 END,
                 locked_until = CASE
                     WHEN (
                         CASE
                             WHEN pin_lockouts.locked_until IS NOT NULL AND pin_lockouts.locked_until <= now() THEN 1
                             ELSE pin_lockouts.failed_attempts + 1
                         END
                     ) >= $2 THEN now() + make_interval(mins => $3)
                     ELSE NULL
                 END,
                 updated_at = now()""",
        scope_key,
        MAX_STAFF_LOGIN_FAILURES,
        STAFF_LOCKOUT_MINUTES,
    )


async def clear_failures(conn: asyncpg.Connection, *scope_keys: str) -> None:
    await conn.execute(
        "DELETE FROM pin_lockouts WHERE scope_key = ANY($1::text[])", list(scope_keys)
    )

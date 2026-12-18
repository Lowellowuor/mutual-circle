"""Cookie sessions for the staff console.

The browser holds a random value in an httpOnly cookie; the database holds its
SHA-256 digest. A session ends when it is revoked, after 30 idle minutes, after
12 hours, or as soon as its account stops being active. Roles are read from the
account on every request, so a role change applies at once.

The CSRF token is derived from the cookie value. Script on another origin can
neither read the cookie nor the token, and the cookie alone is not enough to
change anything.
"""

import hashlib
import hmac
import secrets

import asyncpg
from fastapi import Response

COOKIE_NAME = "__Host-mtc_console"
CSRF_HEADER = "X-CSRF-Token"
IDLE_MINUTES = 30
ABSOLUTE_HOURS = 12
# Writing last_seen_at on every request is wasted work; once a minute is enough.
TOUCH_SECONDS = 60


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def csrf_token_for(cookie_value: str) -> str:
    return hmac.new(cookie_value.encode("utf-8"), b"mtc-console-csrf", "sha256").hexdigest()


def csrf_matches(cookie_value: str, presented: str | None) -> bool:
    return hmac.compare_digest(
        csrf_token_for(cookie_value).encode(), (presented or "").encode("utf-8")
    )


def set_cookie(response: Response, value: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        value,
        max_age=ABSOLUTE_HOURS * 3600,
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )


def clear_cookie(response: Response) -> None:
    response.delete_cookie(
        COOKIE_NAME, path="/", secure=True, httponly=True, samesite="strict"
    )


async def create(
    conn: asyncpg.Connection,
    *,
    account_id: str,
    roles: list[str],
    ip_address: str | None,
    user_agent: str | None,
) -> str:
    """Start a session and return the cookie value (never stored)."""
    value = secrets.token_urlsafe(32)
    await conn.execute(
        """INSERT INTO staff_sessions
               (staff_id, role, account_id, token_hash, expires_at, last_seen_at,
                mfa_verified, ip_address, user_agent)
           VALUES ($1::text, $2, $1::uuid, $3, now() + make_interval(hours => $4), now(),
                   TRUE, $5, $6)""",
        account_id,
        ",".join(roles),
        digest(value),
        ABSOLUTE_HOURS,
        (ip_address or "")[:64] or None,
        (user_agent or "")[:300] or None,
    )
    return value


async def verify(conn: asyncpg.Connection, cookie_value: str) -> dict | None:
    row = await conn.fetchrow(
        """SELECT s.id, s.expires_at,
                  s.last_seen_at < now() - make_interval(secs => $3) AS stale,
                  a.id AS account_id, a.display_name, a.roles
           FROM staff_sessions s
           JOIN staff_accounts a ON a.id = s.account_id
           WHERE s.token_hash = $1
             AND s.revoked_at IS NULL
             AND s.expires_at > now()
             AND s.last_seen_at > now() - make_interval(mins => $2)
             AND a.status = 'active'""",
        digest(cookie_value),
        IDLE_MINUTES,
        float(TOUCH_SECONDS),
    )
    if row is None:
        return None
    if row["stale"]:
        await conn.execute(
            "UPDATE staff_sessions SET last_seen_at = now() WHERE id = $1", row["id"]
        )
    roles = list(row["roles"])
    return {
        "kind": "console",
        "session_id": str(row["id"]),
        "account_id": str(row["account_id"]),
        # Used as the actor everywhere: audit log, approvals, dispatches.
        "staff_id": str(row["account_id"]),
        "display_name": row["display_name"],
        "role": roles[0],
        "roles": roles,
        "mfa_verified": True,
        "expires_at": row["expires_at"].isoformat(),
    }


async def list_active(conn: asyncpg.Connection, account_id: str) -> list[asyncpg.Record]:
    return await conn.fetch(
        """SELECT id, created_at, last_seen_at, expires_at, ip_address, user_agent
           FROM staff_sessions
           WHERE account_id = $1 AND revoked_at IS NULL AND expires_at > now()
             AND last_seen_at > now() - make_interval(mins => $2)
           ORDER BY last_seen_at DESC""",
        account_id,
        IDLE_MINUTES,
    )


async def revoke_all(
    conn: asyncpg.Connection, account_id: str, *, keep_session_id: str | None = None
) -> int:
    result = await conn.execute(
        """UPDATE staff_sessions SET revoked_at = now()
           WHERE account_id = $1 AND revoked_at IS NULL
             AND ($2::uuid IS NULL OR id <> $2)""",
        account_id,
        keep_session_id,
    )
    return int(result.split()[-1])

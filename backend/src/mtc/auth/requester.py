"""Authentication for people asking for help (the X-Token header).

Two kinds of token are accepted:

  session token   Opaque and random, from /tokens/otp/verify. Only its digest is
                  stored, it expires, and signing out ends it for good.
  derived token   The 16-hex HMAC of the phone number, which is also the
                  requester's id in the database. The web portal still uses it.
                  The value never changes, so the server limits it: it stops
                  working 30 days after the last sign-in, and signing out puts
                  its digest on a revocation list until the next sign-in.

Every X-Token route must depend on `require_requester`, which always returns the
requester's id, never the token that was sent.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import Depends, Header, HTTPException

from mtc.db.main import get_conn
from mtc.tokens.hmac import is_valid_token_format

SESSION_DAYS = 30


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def start_session(
    conn: asyncpg.Connection, token_hash: str
) -> tuple[str, datetime]:
    """Open a session after the phone was verified. Returns (token, expires_at)."""
    token = secrets.token_urlsafe(48)
    expires_at = datetime.now(UTC) + timedelta(days=SESSION_DAYS)
    await conn.execute(
        """INSERT INTO requester_sessions (token_digest, token_hash, expires_at)
           VALUES ($1, $2, $3)""",
        token_digest(token),
        token_hash,
        expires_at,
    )
    return token, expires_at


async def allow_derived_token(conn: asyncpg.Connection, token_hash: str) -> None:
    """Let the derived token work for another SESSION_DAYS: they just signed in."""
    await conn.execute(
        "UPDATE requesters SET signed_in_at = now() WHERE token_hash = $1", token_hash
    )
    await conn.execute(
        "DELETE FROM requester_token_revocations WHERE token_digest = $1",
        token_digest(token_hash),
    )


async def revoke_token(conn: asyncpg.Connection, token: str) -> None:
    """Sign out exactly the token that was sent."""
    if is_valid_token_format(token):
        await conn.execute(
            """INSERT INTO requester_token_revocations (token_digest) VALUES ($1)
               ON CONFLICT (token_digest) DO NOTHING""",
            token_digest(token),
        )
        return
    await conn.execute(
        """UPDATE requester_sessions SET revoked_at = now()
           WHERE token_digest = $1 AND revoked_at IS NULL""",
        token_digest(token),
    )


async def revoke_all_tokens(
    conn: asyncpg.Connection, token_hash: str, *, keep: str | None = None
) -> None:
    """Sign out everywhere. `keep` is the token of the device doing this."""
    await conn.execute(
        """UPDATE requester_sessions SET revoked_at = now()
           WHERE token_hash = $1 AND revoked_at IS NULL AND token_digest <> $2""",
        token_hash,
        token_digest(keep) if keep else "",
    )
    if keep != token_hash:
        await revoke_token(conn, token_hash)


async def require_requester(
    x_token: str = Header(..., alias="X-Token"),
    conn: asyncpg.Connection = Depends(get_conn),
) -> str:
    """The signed-in requester's id, or 401."""
    if is_valid_token_format(x_token):
        row = await conn.fetchrow(
            """SELECT EXISTS (SELECT 1 FROM requester_token_revocations
                              WHERE token_digest = $1) AS revoked,
                      EXISTS (SELECT 1 FROM requesters
                              WHERE token_hash = $2
                                AND signed_in_at <= now() - make_interval(days => $3)
                      ) AS expired""",
            token_digest(x_token),
            x_token,
            SESSION_DAYS,
        )
        if row["revoked"]:
            raise HTTPException(401, "Signed out; verify your phone again")
        if row["expired"]:
            raise HTTPException(401, "Session expired; sign in again")
        return x_token
    if not 40 <= len(x_token) <= 200:
        raise HTTPException(401, "Invalid token format")
    token_hash = await conn.fetchval(
        """SELECT token_hash FROM requester_sessions
           WHERE token_digest = $1 AND revoked_at IS NULL AND expires_at > now()""",
        token_digest(x_token),
    )
    if token_hash is None:
        raise HTTPException(401, "Session expired; sign in again")
    return str(token_hash)

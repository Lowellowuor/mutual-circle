"""Authentication for the browser-based donor portal.

Donor identity is created only after control of a phone number is verified.
The opaque bearer token is stored only as a SHA-256 digest in donor_sessions.
"""
import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import Depends, Header, HTTPException

from mtc.db.main import get_conn


SESSION_DAYS = 30


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def require_donor_session(
    x_donor_session: str = Header(..., alias="X-Donor-Session"),
    conn: asyncpg.Connection = Depends(get_conn),
) -> str:
    if not x_donor_session or len(x_donor_session) < 40 or len(x_donor_session) > 200:
        raise HTTPException(401, "Donor sign-in required")
    row = await conn.fetchrow(
        """SELECT s.donor_hash
           FROM donor_sessions s
           WHERE s.token_hash = $1
             AND s.revoked_at IS NULL
             AND s.expires_at > now()""",
        token_digest(x_donor_session),
    )
    if row is None:
        raise HTTPException(401, "Donor session expired; sign in again")
    return str(row["donor_hash"])

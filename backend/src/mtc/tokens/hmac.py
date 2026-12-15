"""Requester token derivation -- HMAC-SHA256 with weekly rotating salt and previous-salt fallback."""

import hashlib
import hmac

import asyncpg

from mtc.config import settings
from mtc.crypto import hash_phone

TOKEN_LENGTH = 16


def current_weekly_salt() -> str:
    return settings.token_hmac_key_current


def previous_weekly_salt() -> str:
    return settings.token_hmac_key_previous


def derive_token(phone: str, salt: str) -> str:
    if not salt:
        raise RuntimeError("Token HMAC salt is not configured")
    sig = hmac.new(salt.encode(), phone.encode(), hashlib.sha256).hexdigest()
    return sig[:TOKEN_LENGTH]


def issue_token(phone: str) -> str:
    """Derive a token for the given phone number using the current weekly salt."""
    return derive_token(phone, current_weekly_salt())


def candidate_tokens(phone: str) -> list[str]:
    """Return [current_token] or [current_token, previous_token] when a previous salt is configured."""
    cur = issue_token(phone)
    prev_salt = previous_weekly_salt()
    if prev_salt and prev_salt != current_weekly_salt():
        prev = derive_token(phone, prev_salt)
        if prev != cur:
            return [cur, prev]
    return [cur]


async def resolve_requester_token(conn: asyncpg.Connection, phone: str) -> str:
    """The requester id for a phone: the account it has now, or a free id.

    The phone's own account always wins, so an account keeps its id when its
    number changes or is typed in another format. Otherwise the id is derived
    from the phone (current or previous salt). If that id belongs to an account
    that has moved to another number, the phone has a new owner: they get a
    fresh id, never the old account.
    """
    existing = await conn.fetchval(
        "SELECT token_hash FROM requesters WHERE phone_hash = $1", hash_phone(phone)
    )
    if existing:
        return existing
    tokens = candidate_tokens(phone)
    rows = await conn.fetch(
        """SELECT token_hash, phone_changed_at IS NOT NULL AS moved
           FROM requesters WHERE token_hash = ANY($1::text[])""",
        tokens,
    )
    moved = {r["token_hash"]: r["moved"] for r in rows}
    for token in tokens:
        if moved.get(token) is False:
            return token
    for token in tokens:
        if token not in moved:
            return token
    n = 1
    while True:
        token = derive_token(f"{phone}|{n}", current_weekly_salt())
        if not await conn.fetchval(
            "SELECT 1 FROM requesters WHERE token_hash = $1", token
        ):
            return token
        n += 1


def is_valid_token_format(token: str) -> bool:
    if not token or len(token) != TOKEN_LENGTH:
        return False
    try:
        int(token, 16)
        return True
    except ValueError:
        return False

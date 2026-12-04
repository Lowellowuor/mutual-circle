"""Requester token derivation -- HMAC-SHA256 with weekly rotating salt and previous-salt fallback."""

import hashlib
import hmac

import asyncpg

from mtc.config import settings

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
    """Resolve an existing requester token across current/previous weekly salts, defaulting to current."""
    tokens = candidate_tokens(phone)
    if len(tokens) > 1:
        existing = await conn.fetchval(
            "SELECT token_hash FROM requesters WHERE token_hash = ANY($1::text[]) LIMIT 1",
            tokens,
        )
        if existing:
            return existing
    return tokens[0]


def is_valid_token_format(token: str) -> bool:
    if not token or len(token) != TOKEN_LENGTH:
        return False
    try:
        int(token, 16)
        return True
    except ValueError:
        return False

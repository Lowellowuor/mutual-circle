"""Partner key signing & replay-proof per-request HMAC authentication.

Supports two schemes:
1. Per-request HMAC (v2, recommended for all partners):
   Headers:
     X-Partner-Id: <partner_id>
     X-Key-Id:     <key_id>
     X-Timestamp:  <unix_epoch_seconds>
     X-Nonce:      <random_unique_nonce_min_16_chars>
     X-Signature:  HMAC-SHA256(secret_material,
                     f"{METHOD}\\n{PATH}\\n{TIMESTAMP}\\n{NONCE}\\n{SHA256_HEX(BODY)}")
   Properties:
   - Per-partner rotating keys in `partner_keys` (overlapping rotation window)
   - +-300s timestamp skew rejection
   - Atomic 5-minute nonce replay store in `partner_nonces`

2. Legacy signed X-Partner-Key (<raw-key>.<hex-sig>):
   Maintained for backward compatibility during partner key migration.
"""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import Depends, Header, HTTPException, Request

from mtc.config import settings
from mtc.db.main import get_conn

MAX_SKEW_SECONDS = 300
NONCE_TTL_SECONDS = 300


def sign_partner_key(key: str) -> str:
    """Append signature to a raw key. Result: '<key>.<hex>'."""
    if not settings.partner_hmac_key:
        raise RuntimeError("PARTNER_HMAC_KEY not configured - cannot sign")
    sig = hmac.new(
        settings.partner_hmac_key.encode("utf-8"),
        key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{key}.{sig}"


def verify_partner_key(signed: str) -> str | None:
    """Verify a legacy signed X-Partner-Key. Return raw key on success, None on failure."""
    if "." not in signed:
        if settings.environment != "production" and not settings.partner_hmac_key:
            return signed
        return None
    key, provided_sig = signed.rsplit(".", 1)
    if not settings.partner_hmac_key:
        return None
    expected = hmac.new(
        settings.partner_hmac_key.encode("utf-8"),
        key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if hmac.compare_digest(provided_sig, expected):
        return key
    return None


def compute_request_signature(
    *,
    secret_material: str,
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    body: bytes,
) -> str:
    """Compute canonical per-request HMAC-SHA256 hex digest."""
    body_hash = hashlib.sha256(body).hexdigest()
    canonical = f"{method.upper()}\n{path}\n{timestamp}\n{nonce}\n{body_hash}".encode()
    return hmac.new(
        secret_material.encode("utf-8"), canonical, hashlib.sha256
    ).hexdigest()


async def issue_partner_key(
    conn: asyncpg.Connection,
    *,
    partner_id: str,
    expires_in_days: int | None = None,
) -> tuple[str, str]:
    """Create a new rotating credential for a partner. Returns (key_id, secret_material)."""
    key_id = f"pk_{secrets.token_hex(8)}"
    secret_material = secrets.token_hex(32)
    expires_at = (
        datetime.now(UTC) + timedelta(days=expires_in_days)
        if expires_in_days is not None
        else None
    )
    await conn.execute(
        """INSERT INTO partner_keys (partner_id, key_id, secret_material, active, expires_at)
           VALUES ($1, $2, $3, TRUE, $4)""",
        partner_id,
        key_id,
        secret_material,
        expires_at,
    )
    return key_id, secret_material


async def authenticate_partner_request(
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
    x_partner_id: str | None = Header(None, alias="X-Partner-Id"),
    x_key_id: str | None = Header(None, alias="X-Key-Id"),
    x_timestamp: str | None = Header(None, alias="X-Timestamp"),
    x_nonce: str | None = Header(None, alias="X-Nonce"),
    x_signature: str | None = Header(None, alias="X-Signature"),
    x_partner_key: str | None = Header(None, alias="X-Partner-Key"),
) -> dict:
    """Authenticate a partner request via v2 per-request HMAC or legacy signed X-Partner-Key."""
    # Path A: Per-request HMAC with per-partner rotating key + nonce + timestamp skew guard
    if any(
        h is not None
        for h in (x_partner_id, x_key_id, x_timestamp, x_nonce, x_signature)
    ):
        if not all((x_partner_id, x_key_id, x_timestamp, x_nonce, x_signature)):
            raise HTTPException(401, "Incomplete partner signature headers")
        assert (
            x_partner_id is not None
            and x_key_id is not None
            and x_timestamp is not None
            and x_nonce is not None
            and x_signature is not None
        )
        if len(x_nonce) < 12 or len(x_nonce) > 128:
            raise HTTPException(401, "Invalid partner nonce")
        try:
            ts_int = int(x_timestamp)
        except ValueError:
            raise HTTPException(401, "Invalid partner timestamp")

        now = datetime.now(UTC)
        now_ts = int(now.timestamp())
        if abs(now_ts - ts_int) > MAX_SKEW_SECONDS:
            raise HTTPException(
                401, "Partner request timestamp outside allowed skew window"
            )

        key_row = await conn.fetchrow(
            """SELECT pk.secret_material, pk.active AS key_active, pk.expires_at, pk.revoked_at,
                      p.id, p.name, p.type, p.contact_email, p.active AS partner_active
               FROM partner_keys pk
               JOIN partners p ON p.id = pk.partner_id
               WHERE pk.partner_id = $1 AND pk.key_id = $2""",
            x_partner_id,
            x_key_id,
        )
        if (
            key_row is None
            or not key_row["partner_active"]
            or not key_row["key_active"]
        ):
            raise HTTPException(401, "Invalid or inactive partner key")
        if key_row["revoked_at"] is not None:
            raise HTTPException(401, "Partner key revoked")
        if key_row["expires_at"] is not None and key_row["expires_at"] <= now:
            raise HTTPException(401, "Partner key expired")

        raw_body = await request.body()
        expected_sig = compute_request_signature(
            secret_material=key_row["secret_material"],
            method=request.method,
            path=request.url.path,
            timestamp=x_timestamp,
            nonce=x_nonce,
            body=raw_body,
        )
        if not hmac.compare_digest(x_signature, expected_sig):
            raise HTTPException(401, "Invalid partner request signature")

        # Opportunistic cleanup of expired nonces for this partner + atomic replay claim
        await conn.execute(
            "DELETE FROM partner_nonces WHERE partner_id = $1 AND expires_at <= $2",
            x_partner_id,
            now,
        )
        inserted = await conn.fetchval(
            """INSERT INTO partner_nonces (partner_id, nonce, seen_at, expires_at)
               VALUES ($1, $2, $3, $4)
               ON CONFLICT (partner_id, nonce) DO NOTHING
               RETURNING nonce""",
            x_partner_id,
            x_nonce,
            now,
            now + timedelta(seconds=NONCE_TTL_SECONDS),
        )
        if inserted is None:
            raise HTTPException(401, "Replayed partner request nonce")

        return {
            "id": key_row["id"],
            "name": key_row["name"],
            "type": key_row["type"],
            "contact_email": key_row["contact_email"],
            "auth_scheme": "hmac-v2",
            "key_id": x_key_id,
        }

    # Path B: Legacy signed X-Partner-Key (<raw-key>.<hex-sig>)
    if not x_partner_key:
        raise HTTPException(401, "Missing partner authentication headers")
    raw_key = verify_partner_key(x_partner_key)
    if raw_key is None:
        raise HTTPException(401, "Invalid partner key signature")
    row = await conn.fetchrow(
        "SELECT id, name, type, contact_email FROM partners WHERE api_key = $1 AND active = TRUE",
        raw_key,
    )
    if row is None:
        raise HTTPException(401, "Invalid partner key")
    return {
        "id": row["id"],
        "name": row["name"],
        "type": row["type"],
        "contact_email": row["contact_email"],
        "auth_scheme": "legacy-key",
    }

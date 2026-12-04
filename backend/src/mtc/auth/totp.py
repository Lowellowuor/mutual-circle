"""RFC 6238 TOTP Multi-Factor Authentication (stdlib-only, replay-guarded)."""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

TOTP_PERIOD = 30
TOTP_DIGITS = 6
ALLOWED_DRIFT_STEPS = 1


def generate_totp_secret() -> str:
    """Generate a 160-bit Base32 secret (no padding) compatible with Google Authenticator / Authy."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def build_provisioning_uri(
    *, secret: str, staff_id: str, issuer: str = "Mutual Circle"
) -> str:
    label = quote(f"{issuer}:{staff_id}")
    iss = quote(issuer)
    return f"otpauth://totp/{label}?secret={secret}&issuer={iss}&digits={TOTP_DIGITS}&period={TOTP_PERIOD}"


def _totp_at_step(secret: str, step: int) -> str:
    padded = secret.strip().upper()
    rem = len(padded) % 8
    if rem:
        padded += "=" * (8 - rem)
    key = base64.b32decode(padded, casefold=True)
    msg = struct.pack(">Q", step)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    otp = binary % (10**TOTP_DIGITS)
    return f"{otp:0{TOTP_DIGITS}d}"


def generate_totp_code(secret: str, *, timestamp: float | None = None) -> str:
    ts = time.time() if timestamp is None else timestamp
    return _totp_at_step(secret, int(ts // TOTP_PERIOD))


def verify_totp_code(
    secret: str,
    code: str,
    *,
    last_used_step: int | None = None,
    timestamp: float | None = None,
) -> int | None:
    """Verify a 6-digit TOTP code with +-1 step drift and replay rejection.

    Returns the matched integer time-step on success (to be persisted as
    `last_used_step`), or None if invalid/replayed.
    """
    cleaned = (code or "").strip()
    if len(cleaned) != TOTP_DIGITS or not cleaned.isdigit():
        return None

    ts = time.time() if timestamp is None else timestamp
    current_step = int(ts // TOTP_PERIOD)

    for delta in range(-ALLOWED_DRIFT_STEPS, ALLOWED_DRIFT_STEPS + 1):
        candidate_step = current_step + delta
        if last_used_step is not None and candidate_step <= last_used_step:
            continue
        expected = _totp_at_step(secret, candidate_step)
        if hmac.compare_digest(cleaned, expected):
            return candidate_step
    return None

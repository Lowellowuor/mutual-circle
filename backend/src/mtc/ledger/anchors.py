"""Canonical public ledger snapshots and HMAC anchor signatures.

Scheme hmac-v1:
  - anchor JSON is signed with HMAC-SHA256 over canonical bytes
  - shared key is distributed to named auditors under written agreement
  - operator and auditors can verify; third parties cannot without the key

Internal ledger_entries chain uses LEDGER_HMAC_KEY (a separate secret).
Anchors use LEDGER_ANCHOR_HMAC_KEY. Compromise of one does not compromise
the other. To upgrade to public (Ed25519) verification later, add a new
scheme value and a new sign path; historical hmac-v1 anchors remain valid.
"""

import base64
import csv
import hashlib
import hmac
import io
import json
import os
from datetime import UTC, datetime


def canonical_bytes(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def render_ledger_csv(rows) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "id",
            "object_hash",
            "category",
            "amount_pence",
            "previous_entry_hash",
            "entry_hash",
            "created_at",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                str(row["id"]),
                row["object_hash"],
                row["category"],
                int(row["amount_pence"]),
                row["previous_entry_hash"],
                row["entry_hash"],
                row["created_at"].astimezone(UTC).isoformat(),
            ]
        )
    return buf.getvalue().encode("utf-8")


def make_anchor(
    csv_bytes: bytes,
    *,
    entry_count: int,
    head_hash: str,
    anchored_at: datetime | None = None,
) -> dict:
    anchored_at = anchored_at or datetime.now(UTC)
    return {
        "version": 1,
        "scheme": "hmac-v1",
        "anchored_at": anchored_at.astimezone(UTC).isoformat(),
        "entry_count": int(entry_count),
        "head_hash": head_hash,
        "snapshot_sha256": hashlib.sha256(csv_bytes).hexdigest(),
    }


def sign_anchor(anchor: dict) -> tuple[str, str]:
    """HMAC-sign the anchor. Returns (signature_hex, key_id).

    key_id = sha256(secret).hexdigest() so auditors can confirm which
    rotation epoch signed the anchor without seeing the secret itself
    (32+ random bytes => the hash is not invertible).
    """
    encoded_key = os.getenv("LEDGER_ANCHOR_HMAC_KEY", "")
    if not encoded_key:
        raise RuntimeError("LEDGER_ANCHOR_HMAC_KEY is not configured")
    try:
        secret = base64.b64decode(encoded_key, validate=True)
    except Exception as exc:
        raise RuntimeError(f"LEDGER_ANCHOR_HMAC_KEY is not valid base64: {exc}")
    if len(secret) < 32:
        raise RuntimeError("LEDGER_ANCHOR_HMAC_KEY must decode to at least 32 bytes")
    signature = hmac.new(secret, canonical_bytes(anchor), hashlib.sha256).hexdigest()
    key_id = hashlib.sha256(secret).hexdigest()
    return signature, key_id

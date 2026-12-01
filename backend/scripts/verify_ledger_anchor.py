"""Verify a published anchor against the matching public ledger CSV.

Usage:
    python verify_ledger_anchor.py anchor.json ledger.csv [HMAC_KEY_B64]
    (or set LEDGER_ANCHOR_HMAC_KEY in env instead of the third argument)

The HMAC key must be distributed by the operator to named auditors under
written agreement. Third parties without the key cannot verify - see
docs/ledger-anchoring.md.
"""
import base64
import csv
import hashlib
import hmac
import json
import os
import sys


def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def main():
    if len(sys.argv) not in (3, 4):
        raise SystemExit(__doc__)
    anchor_path = sys.argv[1]
    csv_path = sys.argv[2]
    if len(sys.argv) == 4:
        key_b64 = sys.argv[3]
    else:
        key_b64 = os.getenv("LEDGER_ANCHOR_HMAC_KEY", "")
        if not key_b64:
            raise SystemExit(
                "Provide HMAC key as argv[3] or via LEDGER_ANCHOR_HMAC_KEY env"
            )

    with open(anchor_path, "rb") as f:
        document = json.load(f)
    with open(csv_path, "rb") as f:
        ledger = f.read()

    try:
        secret = base64.b64decode(key_b64, validate=True)
    except Exception as exc:
        raise SystemExit(f"FAIL: HMAC key is not valid base64: {exc}")
    if len(secret) < 32:
        raise SystemExit("FAIL: HMAC key must decode to at least 32 bytes")

    expected_key_id = hashlib.sha256(secret).hexdigest()
    if expected_key_id != document["key_id"]:
        raise SystemExit("FAIL: provided key does not match anchor key_id")

    anchor = document["anchor"]
    scheme = anchor.get("scheme")
    if scheme != "hmac-v1":
        raise SystemExit(f"FAIL: unsupported scheme {scheme!r}")

    expected_sig = hmac.new(secret, canonical_bytes(anchor), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, document["signature"]):
        raise SystemExit("FAIL: signature does not match")

    if hashlib.sha256(ledger).hexdigest() != anchor["snapshot_sha256"]:
        raise SystemExit("FAIL: ledger CSV does not match the signed snapshot")

    rows = list(csv.DictReader(ledger.decode("utf-8").splitlines()))
    if len(rows) != int(anchor["entry_count"]):
        raise SystemExit("FAIL: CSV entry count does not match the anchor")

    expected_previous = "GENESIS"
    for index, row in enumerate(rows):
        if row["previous_entry_hash"] != expected_previous:
            raise SystemExit(
                f"FAIL: previous hash link is broken at CSV entry {index}"
            )
        expected_previous = row["entry_hash"]

    actual_head = expected_previous if rows else "GENESIS"
    if actual_head != anchor["head_hash"]:
        raise SystemExit("FAIL: CSV head does not match the anchor")

    print(f"OK: signature valid; {len(rows)} entries; head {actual_head}")
    print("This proves the operator (and any holder of the HMAC key) signed")
    print("this snapshot. Third parties cannot verify without the key -")
    print("see docs/ledger-anchoring.md. The internal ledger HMAC chain")
    print("uses a separate secret and cannot be independently recomputed.")


if __name__ == "__main__":
    main()

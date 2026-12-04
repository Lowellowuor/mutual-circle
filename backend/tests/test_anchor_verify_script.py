"""End-to-end tests for backend/scripts/verify_ledger_anchor.py."""

import base64
import hashlib
import hmac
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts" / "verify_ledger_anchor.py"
SECRET = b"x" * 32
KEY_B64 = base64.b64encode(SECRET).decode()


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _make_anchor_files(tmp_path, csv_bytes, entry_count, head_hash, key=SECRET):
    anchor = {
        "version": 1,
        "scheme": "hmac-v1",
        "anchored_at": datetime.now(UTC).isoformat(),
        "entry_count": entry_count,
        "head_hash": head_hash,
        "snapshot_sha256": hashlib.sha256(csv_bytes).hexdigest(),
    }
    sig = hmac.new(key, _canonical(anchor), hashlib.sha256).hexdigest()
    doc = {
        "anchor": anchor,
        "signature": sig,
        "key_id": hashlib.sha256(key).hexdigest(),
    }
    anchor_path = tmp_path / "anchor.json"
    anchor_path.write_text(json.dumps(doc))
    csv_path = tmp_path / "ledger.csv"
    csv_path.write_bytes(csv_bytes)
    return anchor_path, csv_path


def _run_verify(anchor_path, csv_path, key_b64):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(anchor_path), str(csv_path), key_b64],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_verify_valid_passes(tmp_path):
    csv_bytes = b"id,object_hash,category,amount_pence,previous_entry_hash,entry_hash,created_at\n"
    anchor_path, csv_path = _make_anchor_files(tmp_path, csv_bytes, 0, "GENESIS")
    result = _run_verify(anchor_path, csv_path, KEY_B64)
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
    assert "OK:" in result.stdout


def test_verify_wrong_key_fails(tmp_path):
    csv_bytes = b"id,object_hash,category,amount_pence,previous_entry_hash,entry_hash,created_at\n"
    anchor_path, csv_path = _make_anchor_files(tmp_path, csv_bytes, 0, "GENESIS")
    wrong_key = base64.b64encode(b"y" * 32).decode()
    result = _run_verify(anchor_path, csv_path, wrong_key)
    assert result.returncode != 0
    assert "key does not match" in result.stderr


def test_verify_tampered_csv_fails(tmp_path):
    original = b"id,object_hash,category,amount_pence,previous_entry_hash,entry_hash,created_at\n"
    tampered = original + b"x,x,utility,100,GENESIS,hh,2026-01-01T00:00:00+00:00\n"
    anchor_path, csv_path = _make_anchor_files(tmp_path, original, 0, "GENESIS")
    csv_path.write_bytes(tampered)
    result = _run_verify(anchor_path, csv_path, KEY_B64)
    assert result.returncode != 0
    assert "does not match" in result.stderr

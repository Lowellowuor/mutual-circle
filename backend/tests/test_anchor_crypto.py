"""Anchor crypto tests - HMAC signing, canonicalization, CSV determinism."""

import base64
import hashlib
import hmac
from datetime import UTC, datetime

import pytest

from mtc.ledger.anchors import (
    canonical_bytes,
    make_anchor,
    render_ledger_csv,
    sign_anchor,
)


def _make_key():
    return base64.b64encode(b"x" * 32).decode()


def test_make_anchor_returns_expected_fields():
    csv_bytes = b"header\nrow\n"
    anchor = make_anchor(csv_bytes, entry_count=1, head_hash="abc")
    assert anchor["version"] == 1
    assert anchor["scheme"] == "hmac-v1"
    assert anchor["entry_count"] == 1
    assert anchor["head_hash"] == "abc"
    assert anchor["snapshot_sha256"] == hashlib.sha256(csv_bytes).hexdigest()
    assert "anchored_at" in anchor


def test_sign_anchor_roundtrip(monkeypatch):
    key = _make_key()
    monkeypatch.setenv("LEDGER_ANCHOR_HMAC_KEY", key)
    anchor = {"version": 1, "test": "value", "scheme": "hmac-v1"}
    sig_hex, key_id = sign_anchor(anchor)
    secret = base64.b64decode(key)
    expected = hmac.new(secret, canonical_bytes(anchor), hashlib.sha256).hexdigest()
    assert sig_hex == expected
    assert len(sig_hex) == 64
    assert key_id == hashlib.sha256(secret).hexdigest()


def test_sign_anchor_requires_env(monkeypatch):
    monkeypatch.delenv("LEDGER_ANCHOR_HMAC_KEY", raising=False)
    with pytest.raises(RuntimeError, match="LEDGER_ANCHOR_HMAC_KEY"):
        sign_anchor({"x": 1})


def test_sign_anchor_requires_32_bytes(monkeypatch):
    monkeypatch.setenv("LEDGER_ANCHOR_HMAC_KEY", base64.b64encode(b"short").decode())
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        sign_anchor({"x": 1})


def test_sign_anchor_rejects_invalid_base64(monkeypatch):
    monkeypatch.setenv("LEDGER_ANCHOR_HMAC_KEY", "not-base64!")
    with pytest.raises(RuntimeError, match="not valid base64"):
        sign_anchor({"x": 1})


def test_canonical_bytes_stable():
    a = {"b": 2, "a": 1}
    b = {"a": 1, "b": 2}
    assert canonical_bytes(a) == canonical_bytes(b)


def test_render_ledger_csv_deterministic():
    dt = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    rows = [
        {
            "id": "u-1",
            "object_hash": "obj-x",
            "category": "utility",
            "amount_pence": 1000,
            "previous_entry_hash": "GENESIS",
            "entry_hash": "h-1",
            "created_at": dt,
        }
    ]
    assert render_ledger_csv(rows) == render_ledger_csv(rows)

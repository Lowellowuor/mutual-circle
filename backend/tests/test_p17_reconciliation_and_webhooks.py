"""Phase 17 verification: balance reconciliation drift & webhook lifecycle events."""

import hashlib
import hmac
import json
import time
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from mtc.config import settings
from mtc.db.main import get_pool
from mtc.main import app
from scripts import reconcile_paystack


def _sign_v1(secret: str, raw_body: bytes) -> str:
    ts = str(int(time.time()))
    digest = hmac.new(
        secret.encode("utf-8"), f"{ts}.".encode() + raw_body, hashlib.sha512
    ).hexdigest()
    return f"t={ts},v1={digest}"


@pytest.mark.asyncio
async def test_reconciliation_flags_drift_once(monkeypatch):
    ccy = settings.paystack_currency.upper()
    flag_target = f"paystack_balance:{ccy}"
    monkeypatch.setattr(settings, "paystack_secret_key", "sk_test_phase17_secret")

    async def _fake_get_balance():
        return [{"currency": ccy, "balance": 500_000}]

    monkeypatch.setattr(reconcile_paystack, "get_balance", _fake_get_balance)

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM risk_flags WHERE target_hash = $1", flag_target)

    res1 = await reconcile_paystack.run_reconciliation()
    assert res1["remote_checked"] is True
    assert res1["drift_pence"] != 0
    assert res1["ok"] is False

    res2 = await reconcile_paystack.run_reconciliation()
    assert res2["drift_pence"] == res1["drift_pence"]

    pool = await get_pool()
    async with pool.acquire() as conn:
        flag_count = await conn.fetchval(
            "SELECT COUNT(*) FROM risk_flags WHERE target_hash = $1",
            flag_target,
        )
        assert int(flag_count) == 1
        await conn.execute("DELETE FROM risk_flags WHERE target_hash = $1", flag_target)


@pytest.mark.asyncio
async def test_dispute_webhook_flags_and_deduplicates(monkeypatch):
    secret = "whsec_test_phase17_secret_key"
    monkeypatch.setattr(settings, "paystack_webhook_secret", secret)
    ref = f"mc-disp-{uuid4().hex[:10]}"
    flag_target = f"paystack_dispute:{ref}"
    payload = {
        "event": "charge.dispute.create",
        "data": {"id": f"disp_{uuid4().hex[:8]}", "reference": ref},
    }
    raw = json.dumps(payload).encode("utf-8")
    sig = _sign_v1(secret, raw)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(
            "/paystack/webhook",
            content=raw,
            headers={"Content-Type": "application/json", "Paystack-Signature": sig},
        )
        assert r1.status_code == 200
        assert r1.json()["status"] == "dispute_flagged"

        r2 = await client.post(
            "/paystack/webhook",
            content=raw,
            headers={"Content-Type": "application/json", "Paystack-Signature": sig},
        )
        assert r2.status_code == 200
        assert r2.json()["status"] == "duplicate"

    pool = await get_pool()
    async with pool.acquire() as conn:
        count = await conn.fetchval(
            "SELECT COUNT(*) FROM risk_flags WHERE target_hash = $1",
            flag_target,
        )
        assert int(count) == 1
        await conn.execute("DELETE FROM risk_flags WHERE target_hash = $1", flag_target)
        await conn.execute(
            "DELETE FROM paystack_webhook_events WHERE reference = $1", ref
        )

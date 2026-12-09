"""Tests for P2.4 SMS delivery webhook and P3 Reconciliation Export."""
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.config import settings
from mtc.db.main import get_pool
from mtc.main import app


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c

@pytest_asyncio.fixture
async def clean_db():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE sms_delivery_logs, ledger_postings RESTART IDENTITY CASCADE")
    yield

async def _token(client):
    r = await client.post("/staff/login", json={"role": "audit", "staff_id": "AUDIT-02", "pin": "9142"})
    return r.json()["session_token"]

async def test_sms_delivery_webhook(client, clean_db):
    # 1. Test rejection when no secret is provided (if env has secret)
    headers = {"X-At-Webhook-Secret": "bad-secret"}
    payload = {"id": "ATX123", "status": "Success", "phoneNumber": "+254711000000"}
    if settings.at_webhook_secret:
        r = await client.post("/webhooks/sms-delivery", json=payload, headers=headers)
        assert r.status_code == 401

    # 2. Test success (bypass secret for CI test if empty)
    headers = {"X-At-Webhook-Secret": settings.at_webhook_secret or "test"}
    r = await client.post("/webhooks/sms-delivery", json=payload, headers=headers)
    assert r.status_code == 200
    
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM sms_delivery_logs WHERE message_id = 'ATX123'")
        assert row is not None
        assert row["status"] == "Success"

async def test_reconciliation_export(client, clean_db):
    token = await _token(client)
    headers = {"Authorization": f"Bearer {token}"}
    
    r = await client.get("/admin/reconcile/export", headers=headers)
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/csv; charset=utf-8"
    assert "id,entry_id,account_code,amount_pence,created_at" in r.text

async def test_refund_skeleton(client, clean_db):
    token = await _token(client)
    headers = {"Authorization": f"Bearer {token}"}
    
    # Should 404 for missing payment
    r = await client.post("/admin/payments/refund", json={"reference": "fake"}, headers=headers)
    assert r.status_code == 404
    
    # Seed a paid payment
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO paystack_payments (reference, target_table, target_id, donor_hash, amount_pence, currency, status)
            VALUES ('mc-don-test', 'donor_contributions', gen_random_uuid(), 'dh', 1000, 'KES', 'paid')
        """)
        
    # Should 501 (Not Implemented) for safety
    r = await client.post("/admin/payments/refund", json={"reference": "mc-don-test"}, headers=headers)
    assert r.status_code == 501

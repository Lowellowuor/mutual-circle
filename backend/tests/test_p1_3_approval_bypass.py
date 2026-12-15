"""P1.3 Tests: Prove dual-approval bypass is closed on institutional routes."""
import uuid

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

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
        await conn.execute("TRUNCATE payout_approvals, requests, institutions RESTART IDENTITY CASCADE")
    yield

async def _token(client):
    r = await client.post("/staff/login", json={"role": "fulfilment", "staff_id": "FULF-08", "pin": "7355"})
    return r.json()["session_token"]

async def _kplc(conn) -> str:
    return str(
        await conn.fetchval(
            "INSERT INTO institutions (name, type, paystack_recipient_code) "
            "VALUES ('Test KPLC', 'utility', 'RCP_test') RETURNING id"
        )
    )


def _ask(institution_id: str) -> dict:
    return {"note": "test", "method": "transfer", "institution_id": institution_id}


async def test_disburse_bypass_is_closed(client, clean_db):
    token = await _token(client)
    headers = {"Authorization": f"Bearer {token}"}
    
    pool = await get_pool()
    async with pool.acquire() as conn:
        req_id = str(uuid.uuid4())
        await conn.execute("INSERT INTO requests (id, token_hash, type, category, amount_pence, tier, status) VALUES ($1, 'tok', 'pool', 'utility', 1000, 2, 'verified')", req_id)
        kplc = await _kplc(conn)
        
    # 1. Attempt bypass without approval -> should 403
    r = await client.post(f"/admin/institutional-payments/{req_id}/disburse", headers=headers)
    assert r.status_code == 403
    
    # 2. Request approval
    r = await client.post(f"/admin/payouts/{req_id}/request", json=_ask(kplc), headers=headers)
    assert r.status_code == 200
    seen = {"approval_id": r.json()["id"]}
    
    # 3. Self-approval should fail
    r = await client.post(f"/admin/payouts/{req_id}/approve", json=seen, headers=headers)
    assert r.status_code == 409
    
async def test_amount_tampering_blocked(client, clean_db):
    token = await _token(client)
    headers = {"Authorization": f"Bearer {token}"}
    
    pool = await get_pool()
    async with pool.acquire() as conn:
        req_id = str(uuid.uuid4())
        await conn.execute("INSERT INTO requests (id, token_hash, type, category, amount_pence, tier, status) VALUES ($1, 'tok', 'pool', 'utility', 1000, 2, 'verified')", req_id)
        kplc = await _kplc(conn)

    r = await client.post(f"/admin/payouts/{req_id}/request", json=_ask(kplc), headers=headers)
    assert r.status_code == 200
    
    # Admin B approves (by manipulating db directly to simulate different staff)
    async with pool.acquire() as conn:
        await conn.execute("UPDATE payout_approvals SET status='approved', requested_by='FULF-09', approved_by='FULF-08', approved_at=now() WHERE request_id=$1", req_id)
        # Tamper with amount
        await conn.execute("UPDATE requests SET amount_pence=99999 WHERE id=$1", req_id)
        
    # Attempt disburse -> should 403 because amount doesn't match approval
    r = await client.post(f"/admin/institutional-payments/{req_id}/disburse", headers=headers)
    assert r.status_code == 403

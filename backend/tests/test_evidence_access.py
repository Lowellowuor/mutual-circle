"""Tests for the audit evidence signed-URL endpoint."""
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
async def clean_reqs():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE requests RESTART IDENTITY CASCADE")
    yield


async def _token(client):
    r = await client.post(
        "/staff/login",
        json={"role": "audit", "staff_id": "AUDIT-02", "pin": "9142"},
    )
    return r.json()["session_token"]


async def test_signed_url_404_no_evidence(client, clean_reqs):
    token = await _token(client)
    rid = str(uuid.uuid4())
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO requests (id, token_hash, type, category, amount_pence, tier, status) "
            "VALUES ($1, 'tok1', 'pool', 'utility', 1000, 2, 'pending_check')",
            rid,
        )
    r = await client.get(
        f"/audit/evidence/{rid}/signed-url",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 404
    body = r.json()
    assert "No evidence" in body.get("reason", "")


async def test_signed_url_404_local_legacy(client, clean_reqs):
    token = await _token(client)
    rid = str(uuid.uuid4())
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO requests (id, token_hash, type, category, amount_pence, tier, status, evidence_photo_path) "
            "VALUES ($1, 'tok1', 'pool', 'utility', 1000, 2, 'pending_check', 'legacy.jpg')",
            rid,
        )
    r = await client.get(
        f"/audit/evidence/{rid}/signed-url",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 404
    body = r.json()
    assert "legacy" in body.get("reason", "").lower()
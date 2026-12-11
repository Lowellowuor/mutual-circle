"""Regression: cooldowns must block parallel requests (audit P0 #3)."""
import asyncio
import uuid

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
async def clean_db(monkeypatch):
    monkeypatch.setattr(settings, "otp_required", False)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE requests, requesters, notifications, outbox, "
            "risk_flags, idempotency_keys, rate_counters "
            "RESTART IDENTITY CASCADE"
        )
    yield


def _unique_phone() -> str:
    return f"+254712{uuid.uuid4().int % 10**8:08d}"


async def _issue_token(client, phone: str) -> str:
    r = await client.post("/api/v1/tokens", json={"phone": phone})
    assert r.status_code == 200, f"token issue failed: {r.status_code} {r.text}"
    return r.json()["token"]


async def test_swap_cooldown_blocks_parallel_requests(client, clean_db):
    token = await _issue_token(client, _unique_phone())
    body = {"bundle_category": "Standard Pantry", "locker_location": "Kibera Hub"}
    headers = {"X-Token": token}

    results = await asyncio.gather(*[
        client.post("/api/v1/requests/swap", headers=headers, json=body)
        for _ in range(8)
    ])

    statuses = [r.status_code for r in results]
    successes = [s for s in statuses if s == 200]
    assert len(successes) == 1, (
        f"FRAUD: expected 1 successful swap, got {len(successes)}. statuses={statuses}"
    )


async def test_pool_object_cooldown_blocks_parallel_requests(client, clean_db):
    token = await _issue_token(client, _unique_phone())
    body = {"category": "utility", "hashed_object_id": "99997777", "amount_pence": 50000}
    headers = {"X-Token": token}

    results = await asyncio.gather(*[
        client.post("/api/v1/requests/pool", headers=headers, json=body)
        for _ in range(8)
    ])

    statuses = [r.status_code for r in results]
    successes = [s for s in statuses if s == 200]
    assert len(successes) == 1, (
        f"FRAUD: expected 1 successful pool request, got {len(successes)}. statuses={statuses}"
    )

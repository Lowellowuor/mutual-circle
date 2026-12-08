"""Tests for Staff Management and DB/Env auth fallback."""
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.db.main import get_pool
from mtc.main import app


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c

@pytest_asyncio.fixture
async def clean_staff():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE staff CASCADE")
    yield

async def test_create_and_login_staff(client, clean_staff):
    # Login as seed audit to get token
    login = await client.post("/staff/login", json={"role": "audit", "staff_id": "AUDIT-02", "pin": "9142"})
    assert login.status_code == 200
    token = login.json()["session_token"]
    headers = {"Authorization": f"Bearer {token}"}
    
    # Create a new fulfilment user
    r = await client.post("/admin/staff", json={
        "staff_id": "NEW-FULF-1", "name": "Jane Doe", "role": "fulfilment", "pin": "9999"
    }, headers=headers)
    assert r.status_code == 200
    
    # Login as the new user
    login2 = await client.post("/staff/login", json={"role": "fulfilment", "staff_id": "NEW-FULF-1", "pin": "9999"})
    assert login2.status_code == 200
    assert "session_token" in login2.json()

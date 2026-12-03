"""Phase 16 verification: 7-day swap cooldown & 30-day bill/object cooldown."""
from uuid import uuid4
import pytest
from httpx import ASGITransport, AsyncClient

from mtc.db.main import get_pool
from mtc.main import app


def _token() -> str:
    return uuid4().hex[:16]


@pytest.mark.asyncio
async def test_swap_seven_day_cooldown():
    tok = _token()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(
            "/requests/swap",
            json={"bundle_category": "staples", "locker_location": "Mlolongo"},
            headers={"X-Token": tok},
        )
        assert r1.status_code == 200

        r2 = await client.post(
            "/requests/swap",
            json={"bundle_category": "staples", "locker_location": "Mlolongo"},
            headers={"X-Token": tok},
        )
        assert r2.status_code == 429
        assert r2.status_code == 429


@pytest.mark.asyncio
async def test_pool_thirty_day_object_cooldown():
    tok1 = _token()
    tok2 = _token()
    meter = f"{uuid4().int % 900000000 + 100000000}"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(
            "/requests/pool",
            json={"category": "utility", "hashed_object_id": meter, "amount_pence": 150000},
            headers={"X-Token": tok1},
        )
        assert r1.status_code == 200

        # Even a different token cannot submit the same meter within 30 days
        r2 = await client.post(
            "/requests/pool",
            json={"category": "utility", "hashed_object_id": meter, "amount_pence": 150000},
            headers={"X-Token": tok2},
        )
        assert r2.status_code == 429
        assert r2.status_code == 429

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM requests WHERE token_hash IN ($1, $2)", tok1, tok2)

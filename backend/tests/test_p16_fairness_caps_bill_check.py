"""Phase 16 verification: 7-day swap cooldown & 30-day bill/object cooldown."""

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from mtc.db.main import get_pool
from mtc.main import app
from mtc.tokens.hmac import issue_token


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
            json={
                "category": "utility",
                "hashed_object_id": meter,
                "amount_pence": 150000,
            },
            headers={"X-Token": tok1},
        )
        assert r1.status_code == 200

        # Even a different token cannot submit the same meter within 30 days
        r2 = await client.post(
            "/requests/pool",
            json={
                "category": "utility",
                "hashed_object_id": meter,
                "amount_pence": 150000,
            },
            headers={"X-Token": tok2},
        )
        assert r2.status_code == 429
        assert r2.status_code == 429

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM requests WHERE token_hash IN ($1, $2)", tok1, tok2
        )


@pytest.mark.asyncio
async def test_fourth_distinct_bill_is_accepted_and_flagged_once():
    """Many different bills raise one risk flag for audit; they do not fail the request."""
    tok = _token()
    base = uuid4().int % 90000000 + 10000000
    pool = await get_pool()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            for i in range(5):
                r = await client.post(
                    "/requests/pool",
                    json={
                        "category": "utility",
                        "hashed_object_id": f"{base + i}",
                        "amount_pence": 150000,
                    },
                    headers={"X-Token": tok},
                )
                assert r.status_code == 200, f"bill {i + 1}: {r.text}"
                async with pool.acquire() as conn:
                    flags = await conn.fetch(
                        "SELECT severity, status, description FROM risk_flags WHERE target_hash = $1",
                        tok,
                    )
                assert len(flags) == (0 if i < 3 else 1), f"bill {i + 1}"
        assert (flags[0]["severity"], flags[0]["status"]) == ("elevated", "pending")
        assert "4 distinct" in flags[0]["description"]
    finally:
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM risk_flags WHERE target_hash = $1", tok)
            await conn.execute("DELETE FROM notifications WHERE token_hash = $1", tok)
            await conn.execute("DELETE FROM requests WHERE token_hash = $1", tok)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind, amount, expected",
    [
        ("swap", None, "Amount: N/A (Swap)"),
        ("pool", 150000, "Amount: KES 1500"),
    ],
)
async def test_ussd_check_status_shows_swaps_and_bills(kind, amount, expected):
    phone = f"+2547{uuid4().int % 90000000 + 10000000}"
    tok = issue_token(phone)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO requests (token_hash, type, category, amount_pence, tier, status)
               VALUES ($1, $2, 'utility', $3, 1, 'verified')""",
            tok,
            kind,
            amount,
        )
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            r = await client.post(
                "/ussd",
                data={
                    "sessionId": "s1",
                    "serviceCode": "*1#",
                    "phoneNumber": phone,
                    "text": "3",
                },
            )
        assert r.status_code == 200
        assert expected in r.text
    finally:
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM requests WHERE token_hash = $1", tok)
            await conn.execute("DELETE FROM requesters WHERE token_hash = $1", tok)


async def _ussd(phone: str, text: str) -> str:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        r = await client.post(
            "/ussd",
            data={
                "sessionId": "s1",
                "serviceCode": "*1#",
                "phoneNumber": phone,
                "text": text,
            },
        )
    assert r.status_code == 200
    return r.text


async def test_ussd_says_so_when_pins_are_locked():
    """Too many wrong PINs used to end the session with a server error."""
    phone = f"+2547{uuid4().int % 90000000 + 10000000}"
    pool = await get_pool()
    try:
        replies = [await _ussd(phone, "4*000000") for _ in range(4)]
        assert "Invalid or expired PIN" in replies[0]
        assert "Too many wrong PINs" in replies[-1]
    finally:
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM pin_lockouts")
            await conn.execute(
                "DELETE FROM requesters WHERE token_hash = $1", issue_token(phone)
            )


@pytest.mark.parametrize("size", ["0", "21", "-3", "9999999999", "x"])
async def test_ussd_household_size_is_checked(size):
    phone = f"+2547{uuid4().int % 90000000 + 10000000}"
    tok = issue_token(phone)
    pool = await get_pool()
    try:
        assert await _ussd(phone, f"5*{size}") == "END Invalid number."
        assert await _ussd(phone, f"1*1*1*{size}") == "END Invalid number."
        async with pool.acquire() as conn:
            assert not await conn.fetchval(
                "SELECT 1 FROM household_declarations WHERE token_hash = $1", tok
            )
    finally:
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM requesters WHERE token_hash = $1", tok)

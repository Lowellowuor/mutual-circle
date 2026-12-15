"""Regression: OTP verify must lock out after max wrong attempts.

The existing test_p11 suite only does 1 wrong + 1 correct, so it never
exercises the lockout threshold. This file proves the threshold is
enforced and that a correct code is rejected while locked out.
"""
import bcrypt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.config import settings
from mtc.crypto import hash_phone
from mtc.db.main import get_pool
from mtc.main import app


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def clean_otp(monkeypatch):
    monkeypatch.setattr(settings, "otp_required", True)
    monkeypatch.setattr(settings, "at_api_key", "")
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE token_otp_challenges, phone_code_limits, pin_lockouts, rate_counters RESTART IDENTITY CASCADE")
    yield


async def _seed_challenge_with_known_code(phone: str, correct_code: str):
    """Create an OTP challenge where we know the correct code."""
    pool = await get_pool()
    p_hash = hash_phone(phone)
    known_hash = bcrypt.hashpw(correct_code.encode(), bcrypt.gensalt()).decode()
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO token_otp_challenges
               (phone_hash, code_hash, attempts, max_attempts, expires_at)
               VALUES ($1, $2, 0, 5, now() + interval '10 minutes')""",
            p_hash, known_hash,
        )
    return p_hash


async def test_otp_lockout_after_max_wrong_attempts(client, clean_otp):
    """5 wrong codes must trigger 429 on the 6th attempt (regardless of correctness)."""
    phone = "+254712300001"
    await _seed_challenge_with_known_code(phone, "654321")

    # 4 wrong attempts -> still 401 (not yet locked)
    for i in range(4):
        r = await client.post(
            "/api/v1/tokens/otp/verify",
            json={"phone": phone, "code": "000000"},
        )
        assert r.status_code == 401, f"attempt {i+1} expected 401 got {r.status_code}"

    # 5th wrong attempt -> 429 (threshold reached)
    r = await client.post(
        "/api/v1/tokens/otp/verify",
        json={"phone": phone, "code": "000000"},
    )
    assert r.status_code == 429, f"5th attempt should be 429 (lockout) got {r.status_code}"

    # 6th attempt with CORRECT code -> still 429 (lockout enforced)
    r = await client.post(
        "/api/v1/tokens/otp/verify",
        json={"phone": phone, "code": "654321"},
    )
    assert r.status_code == 429, (
        f"Correct code while locked out should be 429 not {r.status_code}. "
        f"body={r.text}"
    )


async def test_otp_correct_after_few_wrong_still_succeeds(client, clean_otp):
    """1-2 wrong then correct must succeed (proves lockout does not over-trigger)."""
    phone = "+254712300002"
    await _seed_challenge_with_known_code(phone, "777888")

    # 2 wrong attempts
    for i in range(2):
        r = await client.post(
            "/api/v1/tokens/otp/verify",
            json={"phone": phone, "code": "000000"},
        )
        assert r.status_code == 401

    # Correct code -> succeeds
    r = await client.post(
        "/api/v1/tokens/otp/verify",
        json={"phone": phone, "code": "777888"},
    )
    assert r.status_code == 200, f"correct code should succeed after 2 wrong, got {r.status_code}"
    assert len(r.json()["token"]) == 16

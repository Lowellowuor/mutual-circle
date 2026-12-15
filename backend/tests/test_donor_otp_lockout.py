"""Regression: donor OTP must lock out after max wrong attempts.

Mirrors tests/test_otp_lockout_enforcement.py for the donor SMS OTP flow.
The donor-sms-otp PR added test_donor_auth_unit.py which covers phone
normalisation and token digest only — this covers the HTTP-level attempt
threshold and that a correct code is rejected while locked.
"""
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.config import settings
from mtc.crypto import hash_phone
from mtc.db.main import get_pool
from mtc.main import app
from mtc.passwords import hash_secret
from mtc.auth.phone_codes import kenyan_mobile


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def clean_db(monkeypatch):
    monkeypatch.setattr(settings, "otp_required", True)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE donor_otp_challenges, donor_sessions, donor_profiles, "
            "phone_code_limits, rate_counters "
            "RESTART IDENTITY CASCADE"
        )
    yield


async def _seed_donor_challenge(phone: str, correct_code: str) -> str:
    """Seed a donor OTP challenge with a known code. Returns normalised phone."""
    normalized = kenyan_mobile(phone)
    phone_hash = hash_phone(normalized)
    code_hash = await hash_secret(correct_code)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO donor_otp_challenges
                 (phone_hash, code_hash, expires_at, attempts,
                  send_count, window_started_at, resend_after, created_at)
               VALUES ($1, $2, now() + interval '10 minutes', 0,
                       1, now(), now(), now())""",
            phone_hash, code_hash,
        )
    return normalized


async def test_donor_otp_lockout_after_max_wrong_attempts(client, clean_db):
    """4 wrong -> 401; 5th wrong -> 429; 6th with CORRECT code -> still 429."""
    phone = "+254712345001"
    await _seed_donor_challenge(phone, "654321")

    for i in range(4):
        r = await client.post(
            "/api/v1/donor-auth/otp/verify",
            json={"phone": phone, "code": "000000"},
        )
        assert r.status_code == 401, (
            f"attempt {i+1} expected 401 got {r.status_code}: {r.text}"
        )

    r = await client.post(
        "/api/v1/donor-auth/otp/verify",
        json={"phone": phone, "code": "000000"},
    )
    assert r.status_code == 429, (
        f"5th attempt expected 429 (lockout) got {r.status_code}: {r.text}"
    )

    r = await client.post(
        "/api/v1/donor-auth/otp/verify",
        json={"phone": phone, "code": "654321"},
    )
    assert r.status_code == 429, (
        f"correct code while locked expected 429 got {r.status_code}: {r.text}"
    )


async def test_donor_otp_correct_after_few_wrong_still_succeeds(client, clean_db):
    """2 wrong then correct must succeed (lockout does not over-trigger)."""
    phone = "+254712345002"
    await _seed_donor_challenge(phone, "777888")

    for i in range(2):
        r = await client.post(
            "/api/v1/donor-auth/otp/verify",
            json={"phone": phone, "code": "000000"},
        )
        assert r.status_code == 401

    r = await client.post(
        "/api/v1/donor-auth/otp/verify",
        json={"phone": phone, "code": "777888"},
    )
    assert r.status_code == 200, (
        f"correct code should succeed after 2 wrong, got {r.status_code}: {r.text}"
    )
    body = r.json()
    assert "session_token" in body
    assert len(body["session_token"]) >= 40
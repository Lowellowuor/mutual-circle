"""Money-in visibility: the total donated is for donors and audit staff only.

Public (unauthenticated) routes must never expose money donated in or any
pool balance. The total is served by GET /stats/donated, which needs a
valid donor session or an audit staff session; no credentials -> 401.
The public payout ledger (entries + chain verification) stays public.
"""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.auth.donor import token_digest
from mtc.db.main import get_pool
from mtc.main import app
from mtc.routes.ledger_public import invalidate_public_ledger_cache

DONOR_HASH = "test-donor-money-visibility-hash"
DONOR_SESSION = "test-donor-session-token-money-visibility-00000000000000000"
REVOKED_SESSION = "test-donor-session-token-money-visibility-revoked-0000000000"
DONOR = {"X-Donor-Session": DONOR_SESSION}

# Distinctive amounts so a leak is easy to spot anywhere in a response body.
PAID_AMOUNTS = (1_234_567, 7_654_321)
UNPAID_AMOUNT = 999_001
PAID_TOTAL = sum(PAID_AMOUNTS)

PUBLIC_GET_ROUTES = (
    "/stats/impact",
    "/stats/distribution",
    "/ledger/public",
    "/ledger/public?limit=100",
    "/ledger/head",
    "/ledger/anchors",
)

# Key fragments that would mean money-in or a balance is being exposed.
FORBIDDEN_KEY_FRAGMENTS = (
    "pooled",
    "donated",
    "balance",
    "available",
    "held",
    "liquidity",
    "committed",
    "contribution",
)


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def seeded():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE donor_contributions, paystack_payments, idempotency_keys, "
            "rate_counters RESTART IDENTITY CASCADE"
        )
        await conn.execute(
            "INSERT INTO donor_profiles (donor_hash) VALUES ($1) "
            "ON CONFLICT (donor_hash) DO NOTHING",
            DONOR_HASH,
        )
        await conn.execute(
            "DELETE FROM donor_sessions WHERE token_hash = ANY($1::text[])",
            [token_digest(DONOR_SESSION), token_digest(REVOKED_SESSION)],
        )
        await conn.execute(
            """INSERT INTO donor_sessions (donor_hash, phone_hash, token_hash, expires_at)
               VALUES ($1, 'test-phone-money-vis', $2, now() + interval '1 hour')""",
            DONOR_HASH,
            token_digest(DONOR_SESSION),
        )
        await conn.execute(
            """INSERT INTO donor_sessions
                   (donor_hash, phone_hash, token_hash, expires_at, revoked_at)
               VALUES ($1, 'test-phone-money-vis-r', $2, now() + interval '1 hour', now())""",
            DONOR_HASH,
            token_digest(REVOKED_SESSION),
        )
        for amount in PAID_AMOUNTS:
            await conn.execute(
                "INSERT INTO donor_contributions (donor_hash, amount_pence, status) "
                "VALUES ($1, $2, 'paid')",
                DONOR_HASH,
                amount,
            )
        await conn.execute(
            "INSERT INTO donor_contributions (donor_hash, amount_pence, status) "
            "VALUES ($1, $2, 'unpaid')",
            DONOR_HASH,
            UNPAID_AMOUNT,
        )
    invalidate_public_ledger_cache()
    yield
    async with pool.acquire() as conn:
        await conn.execute(
            "DELETE FROM donor_sessions WHERE token_hash = ANY($1::text[])",
            [token_digest(DONOR_SESSION), token_digest(REVOKED_SESSION)],
        )


def _keys(value, prefix=""):
    """Every key path in a JSON value."""
    if isinstance(value, dict):
        for k, v in value.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            yield path, str(k).lower()
            yield from _keys(v, path)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _keys(v, f"{prefix}[{i}]")


def _numbers(value):
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _numbers(v)
    elif isinstance(value, list):
        for v in value:
            yield from _numbers(v)


async def _staff_token(client, role, staff_id, pin):
    r = await client.post(
        "/staff/login", json={"role": role, "staff_id": staff_id, "pin": pin}
    )
    assert r.status_code == 200, r.text
    return r.json()["session_token"]


# ---------------------------------------------------------------- public


@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", ["", "/api/v1"])
@pytest.mark.parametrize("path", PUBLIC_GET_ROUTES)
async def test_public_routes_have_no_money_in_or_balance_fields(client, seeded, prefix, path):
    r = await client.get(prefix + path)
    assert r.status_code == 200, r.text
    body = r.json()
    for key_path, key in _keys(body):
        for fragment in FORBIDDEN_KEY_FRAGMENTS:
            assert fragment not in key, f"{prefix}{path} exposes '{key_path}'"
    numbers = set(_numbers(body))
    for leaked in (PAID_TOTAL, PAID_TOTAL + UNPAID_AMOUNT, PAID_TOTAL // 100):
        assert leaked not in numbers, f"{prefix}{path} exposes the donated total"


@pytest.mark.asyncio
async def test_stats_impact_contract_is_counts_only(client, seeded):
    body = (await client.get("/stats/impact")).json()
    assert set(body) == {"bundles_delivered", "utility_meters_paid", "student_terms_paid"}


@pytest.mark.asyncio
async def test_public_ledger_keeps_entries_and_chain_verification(client, seeded):
    body = (await client.get("/ledger/public")).json()
    assert "total_pooled_pence" not in body
    for key in ("entry_count", "chain_ok", "broken_at", "last_entries", "latest_anchor"):
        assert key in body


# ---------------------------------------------------------------- donor / staff route


@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", ["", "/api/v1"])
async def test_donated_total_requires_auth(client, seeded, prefix):
    r = await client.get(f"{prefix}/stats/donated")
    assert r.status_code == 401
    assert str(PAID_TOTAL) not in r.text


@pytest.mark.asyncio
async def test_donated_total_v1_unauth_uses_error_envelope(client, seeded):
    r = await client.get("/api/v1/stats/donated")
    assert r.status_code == 401
    body = r.json()
    assert body["ok"] is False and body["status"] == 401
    assert isinstance(body["reason"], str) and body["reason"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "headers",
    [
        {"X-Donor-Session": "x" * 50},
        {"X-Donor-Session": "short"},
        {"X-Donor-Session": REVOKED_SESSION},
        {"Authorization": "Bearer not-a-real-staff-session"},
        {"Authorization": "Basic abc"},
        {"X-Donor-Hash": DONOR_HASH},
    ],
)
async def test_donated_total_rejects_bad_credentials(client, seeded, headers):
    r = await client.get("/stats/donated", headers=headers)
    assert r.status_code == 401, r.text
    assert str(PAID_TOTAL) not in r.text


@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", ["", "/api/v1"])
async def test_donated_total_for_signed_in_donor(client, seeded, prefix):
    r = await client.get(f"{prefix}/stats/donated", headers=DONOR)
    assert r.status_code == 200, r.text
    body = r.json()
    # Only paid gifts count; the unpaid pledge-to-give is excluded.
    assert body["total_donated_pence"] == PAID_TOTAL
    assert body["gift_count"] == len(PAID_AMOUNTS)
    assert body["donor_count"] == 1
    assert "no-store" in r.headers.get("cache-control", "")


@pytest.mark.asyncio
async def test_donated_total_for_audit_staff(client, seeded):
    token = await _staff_token(client, "audit", "AUDIT-02", "9142")
    r = await client.get("/stats/donated", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    assert r.json()["total_donated_pence"] == PAID_TOTAL


@pytest.mark.asyncio
async def test_donated_total_forbidden_for_other_staff_roles(client, seeded):
    token = await _staff_token(client, "fulfilment", "FULF-08", "7355")
    r = await client.get("/stats/donated", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403
    assert str(PAID_TOTAL) not in r.text

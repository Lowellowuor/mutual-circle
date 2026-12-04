"""Phase P7 Admin TOTP MFA and PostgreSQL Row-Level Security tests."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.auth.totp import generate_totp_code
from mtc.db.main import get_pool
from mtc.db.rls import requester_rls_scope
from mtc.main import app
from mtc.tokens.hmac import issue_token


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def clean_p7():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE staff_mfa, staff_sessions, requests, notifications, vouchers RESTART IDENTITY CASCADE"
        )
    try:
        yield
    finally:
        async with pool.acquire() as conn:
            await conn.execute("TRUNCATE staff_mfa RESTART IDENTITY CASCADE")


@pytest.mark.asyncio
async def test_staff_totp_mfa_enrollment_login_and_replay_protection(client, clean_p7):
    """Enrolling TOTP enforces 2FA on subsequent logins and rejects replayed 6-digit codes."""
    # 1. Initial login before MFA enrollment works with PIN alone
    r1 = await client.post(
        "/staff/login", json={"role": "audit", "staff_id": "AUDIT-02", "pin": "9142"}
    )
    assert r1.status_code == 200
    assert r1.json()["mfa_verified"] is False
    headers = {"Authorization": f"Bearer {r1.json()['session_token']}"}

    # 2. Enroll TOTP
    enroll = await client.post("/staff/mfa/enroll", headers=headers)
    assert enroll.status_code == 200
    secret = enroll.json()["secret"]
    assert enroll.json()["provisioning_uri"].startswith("otpauth://totp/")

    # 3. Verify TOTP with a current code (at t=1_700_000_010)
    code_step_0 = generate_totp_code(secret, timestamp=1_700_000_010)
    from unittest.mock import patch

    with patch("mtc.auth.totp.time.time", return_value=1_700_000_010):
        ver = await client.post(
            "/staff/mfa/verify", headers=headers, json={"totp_code": code_step_0}
        )
        assert ver.status_code == 200
        assert ver.json()["mfa_enabled"] is True

        # 4. Subsequent login without totp_code -> 401
        no_mfa = await client.post(
            "/staff/login",
            json={"role": "audit", "staff_id": "AUDIT-02", "pin": "9142"},
        )
        assert no_mfa.status_code == 401
        assert "mfa" in no_mfa.json()["reason"].lower()

        # 5. Replaying the exact same code in the same 30s window -> 401
        replayed = await client.post(
            "/staff/login",
            json={
                "role": "audit",
                "staff_id": "AUDIT-02",
                "pin": "9142",
                "totp_code": code_step_0,
            },
        )
        assert replayed.status_code == 401

    # 6. Advancing 30 seconds to next TOTP window -> login succeeds with mfa_verified=True
    code_step_1 = generate_totp_code(secret, timestamp=1_700_000_040)
    with patch("mtc.auth.totp.time.time", return_value=1_700_000_040):
        ok_login = await client.post(
            "/staff/login",
            json={
                "role": "audit",
                "staff_id": "AUDIT-02",
                "pin": "9142",
                "totp_code": code_step_1,
            },
        )
        assert ok_login.status_code == 200
        assert ok_login.json()["mfa_verified"] is True


@pytest.mark.asyncio
async def test_postgres_rls_isolates_requester_rows_even_without_where_clause(clean_p7):
    """Under requester_rls_scope, SELECT * FROM requests/notifications returns ONLY that requester's rows."""
    pool = await get_pool()
    tok_a = issue_token("+254700111001")
    tok_b = issue_token("+254700111002")

    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO requests (token_hash, type, category, tier, status)
               VALUES ($1, 'swap', 'swap_bundle', 1, 'reserved'),
                      ($2, 'swap', 'swap_bundle', 1, 'reserved')""",
            tok_a,
            tok_b,
        )
        await conn.execute(
            """INSERT INTO notifications (token_hash, template, content)
               VALUES ($1, 'swap_submitted', 'Secret PIN for A'),
                      ($2, 'swap_submitted', 'Secret PIN for B')""",
            tok_a,
            tok_b,
        )

        # Unscoped SELECT sees both rows
        assert await conn.fetchval("SELECT count(*) FROM requests") == 2

        # Scoped as requester A: unfiltered SELECT * sees ONLY requester A's 1 row
        async with requester_rls_scope(conn, tok_a) as scoped_conn:
            visible_reqs = await scoped_conn.fetch("SELECT token_hash FROM requests")
            assert len(visible_reqs) == 1
            assert visible_reqs[0]["token_hash"] == tok_a

            visible_notifs = await scoped_conn.fetch(
                "SELECT content FROM notifications"
            )
            assert len(visible_notifs) == 1
            assert visible_notifs[0]["content"] == "Secret PIN for A"

            # Privilege isolation: requester scope cannot read staff_sessions
            staff_rows = await scoped_conn.fetch("SELECT * FROM staff_sessions")
            assert staff_rows == []

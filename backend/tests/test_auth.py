"""Auth tests — bcrypt verify, JWT lifecycle, role enforcement."""

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.auth.staff import authenticate, verify_pin
from mtc.config import settings
from mtc.db.main import get_pool
from mtc.main import app


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def clean_db():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE staff_sessions RESTART IDENTITY CASCADE")
    yield


def test_bcrypt_verify_correct_pin():
    assert verify_pin("7355", settings.staff_fulf_pin_hash)


def test_bcrypt_verify_wrong_pin():
    assert not verify_pin("9999", settings.staff_fulf_pin_hash)


async def test_authenticate_correct():
    pool = await get_pool()
    async with pool.acquire() as conn:
        assert await authenticate(conn, "fulfilment", "FULF-08", "7355") is not None


async def test_authenticate_wrong_role():
    pool = await get_pool()
    async with pool.acquire() as conn:
        assert await authenticate(conn, "fulfilment", "ENROL-04", "4821") is None


async def test_authenticate_wrong_pin():
    pool = await get_pool()
    async with pool.acquire() as conn:
        assert await authenticate(conn, "fulfilment", "FULF-08", "0000") is None


async def test_login_success(client, clean_db):
    resp = await client.post(
        "/staff/login",
        json={"role": "fulfilment", "staff_id": "FULF-08", "pin": "7355"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "session_token" in body
    assert body["expires_at"]
    assert body["session_id"]


async def test_login_wrong_pin(client, clean_db):
    resp = await client.post(
        "/staff/login",
        json={"role": "fulfilment", "staff_id": "FULF-08", "pin": "0000"},
    )
    assert resp.status_code == 401


async def test_session_endpoint(client, clean_db):
    login = await client.post(
        "/staff/login", json={"role": "audit", "staff_id": "AUDIT-02", "pin": "9142"}
    )
    token = login.json()["session_token"]
    resp = await client.get(
        "/staff/session", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "audit"


async def test_logout_revokes_session(client, clean_db):
    login = await client.post(
        "/staff/login",
        json={"role": "fulfilment", "staff_id": "FULF-08", "pin": "7355"},
    )
    token = login.json()["session_token"]
    headers = {"Authorization": f"Bearer {token}"}

    assert (await client.get("/staff/session", headers=headers)).status_code == 200
    assert (await client.post("/staff/logout", headers=headers)).status_code == 200
    assert (await client.get("/staff/session", headers=headers)).status_code == 401


async def test_role_enforcement(client, clean_db):
    login = await client.post(
        "/staff/login", json={"role": "audit", "staff_id": "AUDIT-02", "pin": "9142"}
    )
    token = login.json()["session_token"]
    headers = {"Authorization": f"Bearer {token}"}

    assert (await client.get("/fulfilment/queue", headers=headers)).status_code == 403
    assert (await client.get("/audit/ocr-queue", headers=headers)).status_code == 200


# --- Partner auth regression tests (Phase 0.2) ---

import uuid


async def _seed_test_partner(conn, api_key):
    pid = str(uuid.uuid4())
    await conn.execute(
        "INSERT INTO partners (id, name, type, api_key, active) "
        "VALUES ($1, 'Test Partner', 'retail', $2, TRUE)",
        pid,
        api_key,
    )
    return pid


async def _delete_test_partner(conn, pid):
    await conn.execute("DELETE FROM partners WHERE id = $1", pid)


async def test_partners_route_rejects_unsigned_key(client, clean_db, monkeypatch):
    """Regression: /partners/* used to accept raw keys with no HMAC."""
    monkeypatch.setattr(settings, "partner_hmac_key", "test-partner-hmac-secret-key")
    pool = await get_pool()
    async with pool.acquire() as conn:
        pid = await _seed_test_partner(conn, "raw-key-unsigned")
    try:
        r = await client.get(
            "/partners/me", headers={"X-Partner-Key": "raw-key-unsigned"}
        )
        assert r.status_code == 401, r.text
        from mtc.auth.partner_signing import sign_partner_key

        signed = sign_partner_key("raw-key-unsigned")
        r = await client.get("/partners/me", headers={"X-Partner-Key": signed})
        assert r.status_code == 200, r.text
        assert r.json()["id"] == pid
    finally:
        async with pool.acquire() as conn:
            await _delete_test_partner(conn, pid)


async def test_partner_statement_csv_returns_200(client, clean_db, monkeypatch):
    """Regression: partner_statement used Response without importing it."""
    monkeypatch.setattr(settings, "partner_hmac_key", "test-partner-hmac-secret-key")
    pool = await get_pool()
    async with pool.acquire() as conn:
        pid = await _seed_test_partner(conn, "csv-test-key")
    try:
        from mtc.auth.partner_signing import sign_partner_key

        signed = sign_partner_key("csv-test-key")
        r = await client.get(
            "/partners/me/statement.csv",
            headers={"X-Partner-Key": signed},
        )
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("text/csv")
    finally:
        async with pool.acquire() as conn:
            await _delete_test_partner(conn, pid)

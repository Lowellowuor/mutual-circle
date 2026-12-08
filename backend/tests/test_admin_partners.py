"""Partner onboarding API tests: create, rotate, revoke, list, key flow."""
import hashlib
import hmac
import time
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.db.main import get_pool
from mtc.main import app


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def clean_partners():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE partner_keys, partner_nonces, partners RESTART IDENTITY CASCADE"
        )
    yield


async def _enrolment_token(client):
    login = await client.post(
        "/staff/login", json={"role": "enrolment", "staff_id": "ENROL-04", "pin": "4821"}
    )
    assert login.status_code == 200, login.text
    return login.json()["session_token"]


def _sign_v2(method, path, timestamp, nonce, body_bytes, secret):
    body_hash = hashlib.sha256(body_bytes).hexdigest()
    canonical = f"{method.upper()}\n{path}\n{timestamp}\n{nonce}\n{body_hash}".encode()
    return hmac.new(secret.encode(), canonical, hashlib.sha256).hexdigest()


async def _call_as_partner(client, method, path, partner_id, key_id, secret):
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex
    body = b""
    sig = _sign_v2(method, path, ts, nonce, body, secret)
    headers = {
        "X-Partner-Id": partner_id,
        "X-Key-Id": key_id,
        "X-Timestamp": ts,
        "X-Nonce": nonce,
        "X-Signature": sig,
    }
    return await client.request(method, path, headers=headers)


async def test_create_partner_and_authenticate(client, clean_partners):
    token = await _enrolment_token(client)
    headers = {"Authorization": f"Bearer {token}"}

    r = await client.post(
        "/admin/partners",
        json={"partner_id": "TEST-P1", "name": "Test Retailer", "type": "retail"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["partner_id"] == "TEST-P1"
    assert body["key_id"].startswith("pk_")
    secret = body["secret_material"]

    # Use the issued key to call /partners/me
    r2 = await _call_as_partner(client, "GET", "/partners/me", "TEST-P1", body["key_id"], secret)
    assert r2.status_code == 200, r2.text
    assert r2.json()["id"] == "TEST-P1"
    assert r2.json()["auth_scheme"] == "hmac-v2"


async def test_duplicate_partner_id_rejected(client, clean_partners):
    token = await _enrolment_token(client)
    headers = {"Authorization": f"Bearer {token}"}
    body = {"partner_id": "TEST-P2", "name": "Test 2", "type": "retail"}
    r1 = await client.post("/admin/partners", json=body, headers=headers)
    assert r1.status_code == 200
    r2 = await client.post("/admin/partners", json=body, headers=headers)
    assert r2.status_code == 409


async def test_rotate_key_keeps_old_working_within_grace(client, clean_partners):
    token = await _enrolment_token(client)
    headers = {"Authorization": f"Bearer {token}"}

    create = await client.post(
        "/admin/partners",
        json={"partner_id": "TEST-P3", "name": "Test 3", "type": "retail"},
        headers=headers,
    )
    old_key_id = create.json()["key_id"]
    old_secret = create.json()["secret_material"]

    rotate = await client.post("/admin/partners/TEST-P3/rotate", headers=headers)
    assert rotate.status_code == 200, rotate.text
    new_key_id = rotate.json()["new_key_id"]
    new_secret = rotate.json()["new_secret_material"]
    assert new_key_id != old_key_id

    # Old key still works during grace window
    r_old = await _call_as_partner(client, "GET", "/partners/me", "TEST-P3", old_key_id, old_secret)
    assert r_old.status_code == 200, f"old key failed: {r_old.text}"

    # New key works
    r_new = await _call_as_partner(client, "GET", "/partners/me", "TEST-P3", new_key_id, new_secret)
    assert r_new.status_code == 200


async def test_revoke_kills_all_keys_immediately(client, clean_partners):
    token = await _enrolment_token(client)
    headers = {"Authorization": f"Bearer {token}"}

    create = await client.post(
        "/admin/partners",
        json={"partner_id": "TEST-P4", "name": "Test 4", "type": "retail"},
        headers=headers,
    )
    key_id = create.json()["key_id"]
    secret = create.json()["secret_material"]

    # Works before revoke
    r_before = await _call_as_partner(client, "GET", "/partners/me", "TEST-P4", key_id, secret)
    assert r_before.status_code == 200

    revoke = await client.post("/admin/partners/TEST-P4/revoke", headers=headers)
    assert revoke.status_code == 200
    assert revoke.json()["keys_revoked"] >= 1

    # Key no longer works
    r_after = await _call_as_partner(client, "GET", "/partners/me", "TEST-P4", key_id, secret)
    assert r_after.status_code == 401


async def test_list_partners_shows_key_count(client, clean_partners):
    token = await _enrolment_token(client)
    headers = {"Authorization": f"Bearer {token}"}

    await client.post(
        "/admin/partners",
        json={"partner_id": "TEST-P5", "name": "Test 5", "type": "locker"},
        headers=headers,
    )
    r = await client.get("/admin/partners", headers=headers)
    assert r.status_code == 200
    partners = r.json()["partners"]
    found = [p for p in partners if p["id"] == "TEST-P5"]
    assert len(found) == 1
    assert found[0]["active_keys"] == 1


async def test_list_keys_never_returns_secret(client, clean_partners):
    token = await _enrolment_token(client)
    headers = {"Authorization": f"Bearer {token}"}

    await client.post(
        "/admin/partners",
        json={"partner_id": "TEST-P6", "name": "Test 6", "type": "retail"},
        headers=headers,
    )
    r = await client.get("/admin/partners/TEST-P6/keys", headers=headers)
    assert r.status_code == 200
    keys = r.json()["keys"]
    assert len(keys) == 1
    # Critical: no secret_material in response
    assert "secret_material" not in keys[0]
    assert "key_id" in keys[0]

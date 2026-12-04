"""Phase P4 Partner Auth Hardening security regression tests.

Covers:
1. Per-partner rotating keys (`partner_keys` overlapping window + immediate revocation)
2. Per-request HMAC-SHA256 over method + path + timestamp + nonce + body
3. Atomic 5-minute nonce replay rejection (`partner_nonces`)
4. +-300s timestamp skew rejection
5. Domain-separated CHUI_WEBHOOK_SECRET (PARTNER_HMAC_KEY cannot spoof Chui webhooks)
6. Authenticated /locker/collection-callback + 3-strike PIN brute-force lockout
"""

import json
import secrets
import uuid
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.auth.partner_signing import compute_request_signature, issue_partner_key
from mtc.config import Settings
from mtc.db.main import get_pool
from mtc.main import app
from mtc.requests_.swap import create_swap
from mtc.tokens.hmac import issue_token


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def clean_p4():
    pool = await get_pool()
    partner_id = f"P4-{uuid.uuid4().hex[:8]}"
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE pledges, donor_contributions, requests, vouchers, voucher_redemptions, partner_nonces, pin_lockouts, ledger_entries RESTART IDENTITY CASCADE"
        )
        await conn.execute(
            """INSERT INTO partners (id, name, type, api_key, active)
               VALUES ($1, 'P4 Test Locker Partner', 'locker', $2, TRUE)""",
            partner_id,
            f"legacy-{partner_id}",
        )
    try:
        yield partner_id
    finally:
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM partners WHERE id = $1", partner_id)


def _signed_headers(
    *,
    partner_id: str,
    key_id: str,
    secret_material: str,
    method: str,
    path: str,
    body: bytes = b"",
    timestamp: str | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    ts = timestamp if timestamp is not None else str(int(datetime.now(UTC).timestamp()))
    nc = nonce if nonce is not None else secrets.token_hex(16)
    sig = compute_request_signature(
        secret_material=secret_material,
        method=method,
        path=path,
        timestamp=ts,
        nonce=nc,
        body=body,
    )
    return {
        "X-Partner-Id": partner_id,
        "X-Key-Id": key_id,
        "X-Timestamp": ts,
        "X-Nonce": nc,
        "X-Signature": sig,
    }


@pytest.mark.asyncio
async def test_per_partner_key_rotation_and_revocation(client, clean_p4):
    """Overlapping rotated keys both authenticate; revoking old key immediately blocks it."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        key1_id, key1_secret = await issue_partner_key(
            conn, partner_id=clean_p4, expires_in_days=7
        )
        key2_id, key2_secret = await issue_partner_key(
            conn, partner_id=clean_p4, expires_in_days=30
        )

    # Both keys work during rotation window
    h1 = _signed_headers(
        partner_id=clean_p4,
        key_id=key1_id,
        secret_material=key1_secret,
        method="GET",
        path="/partners/me",
    )
    r1 = await client.get("/partners/me", headers=h1)
    assert r1.status_code == 200, r1.text
    assert r1.json()["auth_scheme"] == "hmac-v2"
    assert r1.json()["key_id"] == key1_id

    h2 = _signed_headers(
        partner_id=clean_p4,
        key_id=key2_id,
        secret_material=key2_secret,
        method="GET",
        path="/partners/me",
    )
    r2 = await client.get("/partners/me", headers=h2)
    assert r2.status_code == 200, r2.text
    assert r2.json()["key_id"] == key2_id

    # Revoke key1 -> immediately rejected with 401 while key2 remains valid
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE partner_keys SET revoked_at = now(), active = FALSE WHERE key_id = $1",
            key1_id,
        )

    h1_after = _signed_headers(
        partner_id=clean_p4,
        key_id=key1_id,
        secret_material=key1_secret,
        method="GET",
        path="/partners/me",
    )
    assert (await client.get("/partners/me", headers=h1_after)).status_code == 401

    h2_after = _signed_headers(
        partner_id=clean_p4,
        key_id=key2_id,
        secret_material=key2_secret,
        method="GET",
        path="/partners/me",
    )
    assert (await client.get("/partners/me", headers=h2_after)).status_code == 200


@pytest.mark.asyncio
async def test_replay_nonce_and_timestamp_skew_rejected(client, clean_p4):
    """Captured signed requests cannot be replayed, and stale timestamps are rejected."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        key_id, secret_material = await issue_partner_key(conn, partner_id=clean_p4)

    headers = _signed_headers(
        partner_id=clean_p4,
        key_id=key_id,
        secret_material=secret_material,
        method="GET",
        path="/partners/me",
    )
    first = await client.get("/partners/me", headers=headers)
    assert first.status_code == 200

    # Exact replay within 5 minutes -> 401
    replay = await client.get("/partners/me", headers=headers)
    assert replay.status_code == 401
    assert "replay" in replay.json()["reason"].lower()

    # Stale timestamp (> 300s old) -> 401
    stale_ts = str(int(datetime.now(UTC).timestamp()) - 400)
    stale_headers = _signed_headers(
        partner_id=clean_p4,
        key_id=key_id,
        secret_material=secret_material,
        method="GET",
        path="/partners/me",
        timestamp=stale_ts,
    )
    stale = await client.get("/partners/me", headers=stale_headers)
    assert stale.status_code == 401
    assert "skew" in stale.json()["reason"].lower()


@pytest.mark.asyncio
async def test_chui_webhook_secret_domain_separated_from_partner_hmac(client, clean_p4):
    """PARTNER_HMAC_KEY must NOT authenticate /webhooks/chui when CHUI_WEBHOOK_SECRET differs."""
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    s.environment = "production"
    s.partner_hmac_key = "p" * 64
    s.chui_webhook_secret = "c" * 64

    with patch("mtc.routes.webhooks.settings", s):
        r_wrong = await client.post(
            "/webhooks/chui",
            headers={"X-Webhook-Secret": s.partner_hmac_key},
            json={"pin_last4": "1234", "location": "Kibera Hub"},
        )
        assert r_wrong.status_code == 401

        r_right = await client.post(
            "/webhooks/chui",
            headers={"X-Webhook-Secret": s.chui_webhook_secret},
            json={"pin_last4": "1234", "location": "Kibera Hub"},
        )
        # Authenticated past secret check -> reaches 404 PIN lookup
        assert r_right.status_code == 404


@pytest.mark.asyncio
async def test_locker_callback_requires_auth_and_locks_out_pin_enumeration(
    client, clean_p4
):
    """/locker/collection-callback rejects unauthenticated callers and locks out after 3 bad PINs."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        key_id, secret_material = await issue_partner_key(conn, partner_id=clean_p4)
        token = issue_token("+254711000999")
        created = await create_swap(
            conn,
            token_hash=token,
            bundle_category="Standard Pantry",
            locker_location="Kibera Hub",
        )
        await conn.execute(
            "UPDATE requests SET status = 'verified' WHERE id = $1", created["id"]
        )
        real_pin = created["pin"]

    # 1. Unauthenticated call -> 401
    unauth = await client.post(
        "/locker/collection-callback",
        json={"locker_id": "CHUI-01", "pin": real_pin},
    )
    assert unauth.status_code == 401

    # 2. Three wrong PIN attempts with same last4 -> triggers 429 lockout
    wrong_prefix = "1" if real_pin[0] != "1" else "2"
    wrong_pin = wrong_prefix + real_pin[1:]

    for attempt in range(3):
        payload = json.dumps({"locker_id": "CHUI-01", "pin": wrong_pin}).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            **_signed_headers(
                partner_id=clean_p4,
                key_id=key_id,
                secret_material=secret_material,
                method="POST",
                path="/locker/collection-callback",
                body=payload,
            ),
        }
        resp = await client.post(
            "/locker/collection-callback", content=payload, headers=headers
        )
        if attempt < 2:
            assert resp.status_code == 404
        else:
            assert resp.status_code == 429

    # 3. Even the real PIN is blocked while locked out (429)
    valid_payload = json.dumps({"locker_id": "CHUI-01", "pin": real_pin}).encode(
        "utf-8"
    )
    valid_headers = {
        "Content-Type": "application/json",
        **_signed_headers(
            partner_id=clean_p4,
            key_id=key_id,
            secret_material=secret_material,
            method="POST",
            path="/locker/collection-callback",
            body=valid_payload,
        ),
    }
    blocked = await client.post(
        "/locker/collection-callback", content=valid_payload, headers=valid_headers
    )
    assert blocked.status_code == 429

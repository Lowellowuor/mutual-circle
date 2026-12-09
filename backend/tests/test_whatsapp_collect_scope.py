"""Regression: WhatsApp/SMS COLLECT must not redeem other senders' vouchers."""
import uuid
from unittest.mock import AsyncMock, patch

import bcrypt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.config import settings
from mtc.db.main import get_pool
from mtc.main import app


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def clean_db():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE requests, requesters, pin_lockouts, idempotency_keys "
            "RESTART IDENTITY CASCADE"
        )
    yield


async def _seed_swap(conn, token_hash, pin, status="voucher_issued"):
    pin_hash = bcrypt.hashpw(pin.encode(), bcrypt.gensalt()).decode()
    rid = str(uuid.uuid4())
    await conn.execute(
        """INSERT INTO requests
           (id, token_hash, type, category, amount_pence, tier,
            pin_last4, status, metadata)
           VALUES ($1, $2, 'swap', 'swap_bundle', 0, 1, $3, $4, $5::jsonb)""",
        rid, token_hash, pin[-4:], status,
        f'{{"pin_hash": "{pin_hash}"}}',
    )
    return rid


def _twilio_sig(params, url):
    from twilio.request_validator import RequestValidator
    return RequestValidator(settings.twilio_auth_token).compute_signature(url, params)


async def _post_whatsapp(client, phone, body):
    params = {
        "From": f"whatsapp:{phone}",
        "Body": body,
        "MessageSid": f"SM_{uuid.uuid4().hex[:8]}",
        "MessageType": "text",
    }
    url = "http://test/whatsapp/webhook"
    sig = _twilio_sig(params, url)
    return await client.post(
        "/whatsapp/webhook", data=params,
        headers={"X-Twilio-Signature": sig},
    )


async def test_whatsapp_collect_rejects_other_senders_pin(client, clean_db, monkeypatch):
    monkeypatch.setattr(settings, "twilio_auth_token", "test_auth_token_123")
    monkeypatch.setattr(settings, "twilio_webhook_url", "http://test/whatsapp/webhook")

    victim_token = "victim-token-abc"
    pool = await get_pool()
    async with pool.acquire() as conn:
        rid = await _seed_swap(conn, victim_token, "987654")

    # Attacker sends victim's PIN from a different phone
    r = await _post_whatsapp(client, "+254711000999", "COLLECT 987654")
    assert r.status_code == 200

    async with pool.acquire() as conn:
        status = await conn.fetchval("SELECT status FROM requests WHERE id = $1", rid)
    assert status == "voucher_issued", (
        f"FRAUD: attacker collected victim's bundle. status={status}"
    )


async def test_whatsapp_collect_accepts_own_pin(client, clean_db, monkeypatch):
    monkeypatch.setattr(settings, "twilio_auth_token", "test_auth_token_123")
    monkeypatch.setattr(settings, "twilio_webhook_url", "http://test/whatsapp/webhook")

    victim_token = "victim-token-xyz"
    pool = await get_pool()
    async with pool.acquire() as conn:
        rid = await _seed_swap(conn, victim_token, "555444")

    # Victim sends their own PIN (resolve_requester_token mocked to yield victim_token)
    with patch(
        "mtc.routes.whatsapp_webhook.resolve_requester_token",
        new_callable=AsyncMock,
    ) as m:
        m.return_value = victim_token
        r = await _post_whatsapp(client, "+254711000111", "COLLECT 555444")
    assert r.status_code == 200

    async with pool.acquire() as conn:
        status = await conn.fetchval("SELECT status FROM requests WHERE id = $1", rid)
    assert status == "collected"

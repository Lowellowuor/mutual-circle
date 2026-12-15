"""WhatsApp webhook route tests. Twilio signature generated for real."""
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.config import settings
from mtc.db.main import get_pool
from mtc.main import app


def _sign(params: dict, auth_token: str, url: str) -> str:
    """Generate a real Twilio signature using their own validator."""
    from twilio.request_validator import RequestValidator
    return RequestValidator(auth_token).compute_signature(url, params)


@pytest_asyncio.fixture
async def clean_wa_state():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE idempotency_keys, requesters RESTART IDENTITY CASCADE"
        )
    yield


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
def configured(monkeypatch):
    monkeypatch.setattr(settings, "twilio_auth_token", "test_auth_token_123")
    monkeypatch.setattr(
        settings, "twilio_webhook_url", "http://test/whatsapp/webhook"
    )
    return settings


async def test_rejects_when_twilio_not_configured(client, clean_wa_state, monkeypatch):
    monkeypatch.setattr(settings, "twilio_auth_token", "")
    r = await client.post("/whatsapp/webhook", data={"From": "whatsapp:+254700000000"})
    assert r.status_code == 500


async def test_rejects_missing_signature(client, clean_wa_state, configured):
    r = await client.post("/whatsapp/webhook", data={"From": "whatsapp:+254700000000", "Body": "MENU"})
    assert r.status_code == 403


async def test_rejects_invalid_signature(client, clean_wa_state, configured):
    r = await client.post(
        "/whatsapp/webhook",
        data={"From": "whatsapp:+254700000000", "Body": "MENU", "MessageSid": "SM_x"},
        headers={"X-Twilio-Signature": "bogus"},
    )
    assert r.status_code == 403


async def test_accepts_valid_signature_and_replies(client, clean_wa_state, configured):
    params = {"From": "whatsapp:+254700000000", "Body": "MENU", "MessageSid": "SM_valid_1"}
    sig = _sign(params, "test_auth_token_123", "http://test/whatsapp/webhook")
    r = await client.post(
        "/whatsapp/webhook", data=params, headers={"X-Twilio-Signature": sig}
    )
    assert r.status_code == 200
    assert "MENU" in r.text or "STATUS" in r.text


async def test_deduplicates_by_message_sid(client, clean_wa_state, configured):
    params = {"From": "whatsapp:+254700000001", "Body": "STATUS", "MessageSid": "SM_dup_1"}
    sig = _sign(params, "test_auth_token_123", "http://test/whatsapp/webhook")
    r1 = await client.post("/whatsapp/webhook", data=params, headers={"X-Twilio-Signature": sig})
    r2 = await client.post("/whatsapp/webhook", data=params, headers={"X-Twilio-Signature": sig})
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r2.text == ""  # duplicate -> empty TwiML


async def test_status_callback_returns_200(client, clean_wa_state, configured):
    params = {
        "MessageSid": "SM_status_1",
        "MessageStatus": "delivered",
        "From": "whatsapp:+254700000002",
    }
    sig = _sign(params, "test_auth_token_123", "http://test/whatsapp/webhook")
    r = await client.post("/whatsapp/webhook", data=params, headers={"X-Twilio-Signature": sig})
    assert r.status_code == 200
    assert r.text == ""


async def test_status_command_no_requests(client, clean_wa_state, configured):
    params = {"From": "whatsapp:+254700000003", "Body": "STATUS", "MessageSid": "SM_status_cmd_1"}
    sig = _sign(params, "test_auth_token_123", "http://test/whatsapp/webhook")
    r = await client.post("/whatsapp/webhook", data=params, headers={"X-Twilio-Signature": sig})
    assert r.status_code == 200
    assert "no active requests" in r.text.lower()


async def test_phone_number_is_not_stored_in_clear_text(client, clean_wa_state, configured):
    params = {"From": "whatsapp:+254700000004", "Body": "MENU", "MessageSid": "SM_hash_1"}
    sig = _sign(params, "test_auth_token_123", "http://test/whatsapp/webhook")
    await client.post("/whatsapp/webhook", data=params, headers={"X-Twilio-Signature": sig})
    pool = await get_pool()
    async with pool.acquire() as conn:
        caller = await conn.fetchval("SELECT caller_id FROM idempotency_keys")
    assert caller
    assert "700000004" not in caller

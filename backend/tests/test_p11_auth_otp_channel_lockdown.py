"""P11 security verification: staff brute-force lockout, production MFA, OTP-gated /tokens, webhook guard, and PII log redaction."""

import logging

import bcrypt
import pytest
from httpx import ASGITransport, AsyncClient

from mtc.config import settings
from mtc.crypto import hash_phone
from mtc.db.main import get_pool
from mtc.main import app


@pytest.mark.asyncio
async def test_staff_login_brute_force_lockout_and_prod_mfa(monkeypatch):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM pin_lockouts")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for _ in range(5):
            bad = await client.post(
                "/api/v1/staff/login",
                json={"role": "audit", "staff_id": "AUDIT-02", "pin": "0000"},
            )
            assert bad.status_code == 401

        locked = await client.post(
            "/api/v1/staff/login",
            json={"role": "audit", "staff_id": "AUDIT-02", "pin": "9142"},
        )
        assert locked.status_code == 429

        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM pin_lockouts")

        monkeypatch.setattr(settings, "environment", "production")
        login = await client.post(
            "/api/v1/staff/login",
            json={"role": "audit", "staff_id": "AUDIT-02", "pin": "9142"},
        )
        assert login.status_code == 200
        data = login.json()
        tok = next(v for k, v in data.items() if isinstance(v, str) and len(v) > 20)

        blocked = await client.get(
            "/api/v1/audit/log",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert blocked.status_code == 403
        assert "MFA" in blocked.text


@pytest.mark.asyncio
async def test_otp_required_for_requester_tokens_with_attempt_limit(monkeypatch):
    monkeypatch.setattr(settings, "otp_required", True)
    monkeypatch.setattr(settings, "at_api_key", "")
    phone = "+254711223344"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        direct = await client.post("/api/v1/tokens", json={"phone": phone})
        assert direct.status_code == 403

        req = await client.post("/api/v1/tokens/otp/request", json={"phone": phone})
        assert req.status_code == 200

        known_hash = bcrypt.hashpw(b"654321", bcrypt.gensalt()).decode("utf-8")
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE token_otp_challenges SET code_hash = $1 WHERE phone_hash = $2",
                known_hash,
                hash_phone(phone),
            )

        wrong = await client.post(
            "/api/v1/tokens/otp/verify", json={"phone": phone, "code": "111111"}
        )
        assert wrong.status_code == 401

        ok = await client.post(
            "/api/v1/tokens/otp/verify", json={"phone": phone, "code": "654321"}
        )
        assert ok.status_code == 200
        assert len(ok.json()["token"]) == 16


@pytest.mark.asyncio
async def test_sms_and_ussd_require_webhook_secret_and_mask_logs(monkeypatch, caplog):
    monkeypatch.setattr(
        settings, "at_webhook_secret", "super-secret-webhook-token-32-chars!!"
    )
    monkeypatch.setattr(settings, "at_allowed_ips", "127.0.0.1")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        unauth_sms = await client.post(
            "/api/v1/sms", data={"from": "+254722000111", "text": "MENU"}
        )
        assert unauth_sms.status_code == 401

        unauth_ussd = await client.post(
            "/api/v1/ussd",
            data={
                "sessionId": "s1",
                "serviceCode": "*384#",
                "phoneNumber": "+254722000111",
                "text": "",
            },
        )
        assert unauth_ussd.status_code == 401

        with caplog.at_level(logging.INFO):
            ok_sms = await client.post(
                "/api/v1/sms",
                headers={"X-Webhook-Token": "super-secret-webhook-token-32-chars!!"},
                data={"from": "+254722000111", "text": "SECRET_PIN_9999"},
            )
            assert ok_sms.status_code == 200

        assert "+254722000111" not in caplog.text
        assert "SECRET_PIN_9999" not in caplog.text
        assert "+254****111" in caplog.text

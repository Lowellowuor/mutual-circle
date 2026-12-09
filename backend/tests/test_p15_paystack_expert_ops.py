"""P15 verification: Paystack-Signature replay protection, automated Paybill B2B transfer + fee double-entry, liquidity circuit breaker & balance reconciliation."""

import hashlib
import hmac
import json
import time
from uuid import uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

import mtc.paystack.client as ps_client
from mtc.auth.session import create_session
from mtc.config import settings
from mtc.db.main import get_pool
from mtc.ledger.post import post_transaction
from mtc.ledger.reconcile import reconcile
from mtc.main import app


def _sign_v2(secret: str, ts: int, body: bytes) -> str:
    mac = hmac.new(
        secret.encode("utf-8"), f"{ts}.".encode() + body, hashlib.sha512
    ).hexdigest()
    return f"t={ts},v1={mac}"


@pytest.mark.asyncio
async def test_paystack_signature_timestamp_replay_protection(monkeypatch):
    monkeypatch.setattr(
        settings, "paystack_webhook_secret", "whsec_test_secret_32_characters_long!!"
    )
    monkeypatch.setattr(settings, "min_pool_reserve_pence", 0)
    payload = json.dumps(
        {"event": "charge.success", "data": {"id": 999001, "reference": "unknown-ref"}}
    ).encode("utf-8")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Stale timestamp (> 300s old) must be rejected with 401
        stale_sig = _sign_v2(
            "whsec_test_secret_32_characters_long!!", int(time.time()) - 600, payload
        )
        r_stale = await client.post(
            "/paystack/webhook",
            content=payload,
            headers={
                "Paystack-Signature": stale_sig,
                "Content-Type": "application/json",
            },
        )
        assert r_stale.status_code == 401

        # Fresh timestamp within 300s is accepted
        fresh_sig = _sign_v2(
            "whsec_test_secret_32_characters_long!!", int(time.time()), payload
        )
        r_fresh = await client.post(
            "/paystack/webhook",
            content=payload,
            headers={
                "Paystack-Signature": fresh_sig,
                "Content-Type": "application/json",
            },
        )
        assert r_fresh.status_code == 200
        assert r_fresh.json()["status"] == "unknown_reference"


@pytest.mark.asyncio
async def test_automated_institutional_transfer_and_double_entry_settlement(
    monkeypatch,
):
    monkeypatch.setattr(
        settings, "paystack_secret_key", "sk_test_1234567890abcdef1234567890abcdef"
    )
    monkeypatch.setattr(
        settings, "paystack_webhook_secret", "whsec_test_secret_32_characters_long!!"
    )
    monkeypatch.setattr(settings, "min_pool_reserve_pence", 0)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/transferrecipient":
            return httpx.Response(
                201,
                json={
                    "status": True,
                    "message": "Recipient created",
                    "data": {"recipient_code": "RCP_kplc_888880"},
                },
            )
        if request.url.path == "/transfer":
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "message": "Transfer queued",
                    "data": {"transfer_code": "TRF_kplc_001", "status": "pending"},
                },
            )
        return httpx.Response(404, json={"status": False, "message": "Not found"})

    monkeypatch.setattr(ps_client, "_transport", httpx.MockTransport(mock_handler))

    pool = await get_pool()
    async with pool.acquire() as conn:
        await post_transaction(
            conn,
            object_hash=f"seed-p15-pool-{uuid4().hex[:12]}",
            category="donation",
            amount_pence=50000000,
            settled_by_hash="donor-p15-seed",
            postings=[("CASH", 50000000), ("DONATIONS_IN", -50000000)],
        )
        sess = await create_session(
            conn, staff_id="FULF-01", role="fulfilment", mfa_verified=True
        )
        headers = {"Authorization": f"Bearer {sess['session_token']}"}

        req_id = await conn.fetchval(
            """INSERT INTO requests (token_hash, type, category, hashed_object_id, amount_pence, tier, status)
               VALUES ('tok-p15-kplc', 'pool', 'utility', 'meter-p15-001', 120000, 1, 'verified')
               RETURNING id"""
        )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Register institution -> creates Paystack recipient_code
        r_inst = await client.post(
            "/admin/institutions",
            json={
                "name": "Kenya Power Prepaid",
                "type": "utility",
                "paybill_number": "888880",
                "bank_code": "MPESA",
            },
            headers=headers,
        )
        assert r_inst.status_code == 200
        inst_data = r_inst.json()
        assert inst_data["paystack_recipient_code"] == "RCP_kplc_888880"

        # Seed dual approval so the new gate passes
        async with pool.acquire() as _setup_conn:
            await _setup_conn.execute(
                """INSERT INTO payout_approvals
                   (request_id, requested_by, amount_pence, recipient,
                    approved_by, approved_at, status)
                   SELECT id, 'TEST-SETUP', amount_pence, $2,
                          'FULF-01', now(), 'approved'
                   FROM requests WHERE id = $1""",
                req_id, str(inst_data["id"]),
            )

        # 2. Disburse institutional payment -> initiates Paystack Transfer
        r_disb = await client.post(
            f"/admin/institutional-payments/{req_id}/disburse?institution_id={inst_data['id']}",
            headers=headers,
        )
        assert r_disb.status_code == 200
        disb = r_disb.json()
        assert disb["status"] == "processing"
        assert disb["transfer_code"] == "TRF_kplc_001"

        # 3. Simulate Paystack transfer.success webhook -> settles request + posts principal & fee
        wh_body = json.dumps(
            {
                "event": "transfer.success",
                "data": {"id": 777001, "reference": disb["transfer_reference"]},
            }
        ).encode("utf-8")
        sig = _sign_v2(
            "whsec_test_secret_32_characters_long!!", int(time.time()), wh_body
        )
        r_wh = await client.post(
            "/paystack/webhook",
            content=wh_body,
            headers={"Paystack-Signature": sig, "Content-Type": "application/json"},
        )
        assert r_wh.status_code == 200
        assert r_wh.json()["status"] == "transfer_paid"

    async with pool.acquire() as conn:
        req_status = await conn.fetchval(
            "SELECT status FROM requests WHERE id = $1", req_id
        )
        assert req_status == "fulfilled"
        rec = await reconcile(conn)
        assert rec["reconciled"] is True

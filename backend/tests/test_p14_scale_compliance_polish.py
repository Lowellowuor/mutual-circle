"""P14 verification: append-only audit_log trigger, double-entry voucher/KPLC postings, weekly salt fallback, security headers & health v1.0.0."""

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient

from mtc.audit.log import append_audit
from mtc.config import settings
from mtc.db.main import get_pool
from mtc.ledger.reconcile import reconcile
from mtc.main import app
from mtc.passwords import hash_secret
from mtc.tokens.hmac import derive_token, resolve_requester_token
from mtc.vouchers.redeem import redeem_voucher


@pytest.mark.asyncio
async def test_audit_log_is_append_only_at_db_layer():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await append_audit(
            conn,
            actor_role="audit",
            actor_id="AUDIT-02",
            action="P14 immutability check",
            target_hash="deadbeef00001111",
        )
        row_id = await conn.fetchval(
            "SELECT id FROM audit_log ORDER BY created_at DESC LIMIT 1"
        )
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            await conn.execute(
                "UPDATE audit_log SET action = 'tampered' WHERE id = $1", row_id
            )
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            await conn.execute("DELETE FROM audit_log WHERE id = $1", row_id)


@pytest.mark.asyncio
async def test_weekly_token_salt_rotation_fallback(monkeypatch):
    monkeypatch.setattr(
        settings, "token_hmac_key_previous", "old-weekly-salt-32-chars-minimum!!"
    )
    monkeypatch.setattr(
        settings, "token_hmac_key_current", "new-weekly-salt-32-chars-minimum!!"
    )
    phone = "+254712345678"
    old_tok = derive_token(phone, "old-weekly-salt-32-chars-minimum!!")

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO requesters (token_hash, phone_encrypted, phone_hash)
               VALUES ($1, 'enc-stub', 'hash-stub')
               ON CONFLICT (token_hash) DO NOTHING""",
            old_tok,
        )
        resolved = await resolve_requester_token(conn, phone)
        assert resolved == old_tok


@pytest.mark.asyncio
async def test_voucher_redemption_posts_double_entry_and_reconciles():
    pool = await get_pool()
    async with pool.acquire() as conn:
        pin_hash = await hash_secret("314159")
        req_id = await conn.fetchval(
            """INSERT INTO requests (token_hash, type, category, hashed_object_id, amount_pence, tier, status)
               VALUES ('tok-p14-voucher', 'pool', 'food', 'obj-p14-voucher', 250000, 1, 'verified')
               RETURNING id"""
        )
        await conn.execute(
            """INSERT INTO vouchers
               (request_id, token_hash, partner_name, partner_type, description, max_value_pence, pin_hash, pin_last4, expires_at, issued_by)
               VALUES ($1, 'tok-p14-voucher', 'Naivas Test', 'retailer', 'food', 250000, $2, '4159', now() + interval '7 days', 'FULF-01')""",
            req_id,
            pin_hash,
        )
        res = await redeem_voucher(
            conn, pin="314159", partner_name="Naivas Test", amount_pence=150000
        )
        assert res["ok"] is True

        rec = await reconcile(conn)
        assert rec["reconciled"] is True


@pytest.mark.asyncio
async def test_security_headers_and_health_v1():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/health")
        assert r.status_code == 200
        assert r.json()["version"] == "1.0.0"
        assert r.headers.get("X-Content-Type-Options") == "nosniff"
        assert r.headers.get("X-Frame-Options") == "DENY"
        assert r.headers.get("Referrer-Policy") == "no-referrer"

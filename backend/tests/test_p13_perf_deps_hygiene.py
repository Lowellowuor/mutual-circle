"""P13 verification: /metrics auth guard, /ledger/public pagination + TTL cache, and PyJWT session lifecycle."""

import pytest
from httpx import ASGITransport, AsyncClient

from mtc.auth.session import create_session, revoke_session, verify_session_token
from mtc.config import settings
from mtc.db.main import get_pool
from mtc.main import app
from mtc.routes.ledger_public import invalidate_public_ledger_cache


@pytest.mark.asyncio
async def test_metrics_requires_bearer_token_or_audit_session(monkeypatch):
    monkeypatch.setattr(
        settings, "metrics_token", "prom-scrape-secret-token-32-chars!!"
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        unauth = await client.get("/metrics")
        assert unauth.status_code == 401

        bad = await client.get(
            "/metrics", headers={"Authorization": "Bearer wrong-token"}
        )
        assert bad.status_code == 403

        ok = await client.get(
            "/metrics",
            headers={"Authorization": "Bearer prom-scrape-secret-token-32-chars!!"},
        )
        assert ok.status_code == 200
        assert "mtc_http_requests_total" in ok.text


@pytest.mark.asyncio
async def test_public_ledger_pagination_and_cache():
    invalidate_public_ledger_cache()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.get("/api/v1/ledger/public?limit=5&offset=0")
        assert r1.status_code == 200
        body = r1.json()
        assert body["limit"] == 5
        assert body["offset"] == 0
        assert "has_more" in body
        assert "latest_anchor" in body

        # Second identical request hits TTL cache cleanly
        r2 = await client.get("/api/v1/ledger/public?limit=5&offset=0")
        assert r2.status_code == 200
        assert r2.json() == body


@pytest.mark.asyncio
async def test_pyjwt_session_create_verify_and_revoke():
    pool = await get_pool()
    async with pool.acquire() as conn:
        created = await create_session(
            conn, staff_id="AUDIT-02", role="audit", mfa_verified=True
        )
        tok = created["session_token"]
        verified = await verify_session_token(conn, tok)
        assert verified is not None
        assert verified["staff_id"] == "AUDIT-02"
        assert verified["mfa_verified"] is True

        await revoke_session(conn, created["session_id"])
        assert await verify_session_token(conn, tok) is None

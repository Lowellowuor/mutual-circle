"""Phase P10 API v1 contract, OpenAPI security schemes, and error envelope tests."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.main import app


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_openapi_schema_exposes_v1_routes_and_security_schemes(client):
    res = await client.get("/openapi.json")
    assert res.status_code == 200
    spec = res.json()
    assert spec["info"]["version"] == "1.0.0"

    schemes = spec["components"]["securitySchemes"]
    assert "StaffBearerAuth" in schemes
    assert "RequesterTokenAuth" in schemes
    assert "PartnerHmacAuth" in schemes

    paths = spec["paths"]
    for expected in (
        "/api/v1/requests/swap",
        "/api/v1/requests/pool",
        "/api/v1/staff/login",
        "/api/v1/fulfilment/queue",
        "/api/v1/privacy/export",
        "/api/v1/privacy/erase",
        "/api/v1/stats/donated",
    ):
        assert expected in paths, f"Missing versioned route in OpenAPI: {expected}"


@pytest.mark.asyncio
async def test_v1_routes_parity_and_uniform_error_envelope(client):
    r_v1 = await client.get("/api/v1/stats/impact")
    r_legacy = await client.get("/stats/impact")
    assert r_v1.status_code == r_legacy.status_code == 200
    assert r_v1.json() == r_legacy.json()
    # Public impact stats carry outcome counts only: no money-in or balance figure.
    assert "total_pooled_pence" not in r_legacy.json()

    donated_v1 = await client.get("/api/v1/stats/donated")
    donated_legacy = await client.get("/stats/donated")
    assert donated_v1.status_code == donated_legacy.status_code == 401

    unauth = await client.get("/api/v1/requests/mine", headers={"X-Token": "invalid"})
    assert unauth.status_code == 401
    body = unauth.json()
    assert body["ok"] is False
    assert body["status"] == 401
    assert isinstance(body["reason"], str) and len(body["reason"]) > 0


def test_every_route_is_served_under_v1():
    """The docs give one base path. Only the root and health checks sit outside it."""
    paths = set(app.openapi()["paths"])
    plain = {p for p in paths if not p.startswith("/api/v1")}
    missing = {p for p in plain if f"/api/v1{p}" not in paths}
    assert missing == {"/", "/health", "/ready"}


@pytest.mark.asyncio
async def test_donor_sign_in_is_served_where_the_website_calls_it(client):
    """The website uses the paths without /api/v1. These once existed only under it."""
    for path in ("otp/request", "otp/verify"):
        for base in ("", "/api/v1"):
            r = await client.post(f"{base}/donor-auth/{path}", json={})
            assert r.status_code == 422, (base, path)

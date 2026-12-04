"""Phase P8 Observability, X-Request-ID tracing, and Prometheus /metrics tests."""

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
async def test_request_id_generated_and_propagated(client):
    r1 = await client.get("/health")
    assert r1.status_code == 200
    assert len(r1.headers["x-request-id"]) == 32

    r2 = await client.get("/health", headers={"X-Request-ID": "trace-abc-123"})
    assert r2.status_code == 200
    assert r2.headers["x-request-id"] == "trace-abc-123"

    r3 = await client.get("/health", headers={"X-Request-ID": "bad\nheader value"})
    assert len(r3.headers["x-request-id"]) == 32


@pytest.mark.asyncio
async def test_prometheus_metrics_endpoint_exposes_http_and_db_gauges(client):
    await client.get("/health")
    from mtc.config import settings as _obs_s

    _obs_s.metrics_token = (
        _obs_s.metrics_token or "ci-metrics-token-32-chars-minimum-0000"
    )
    m = await client.get(
        "/metrics", headers={"Authorization": f"Bearer {_obs_s.metrics_token}"}
    )
    assert m.status_code == 200
    assert m.headers["content-type"].startswith("text/plain")
    for metric_name in (
        "mtc_http_requests_total",
        "mtc_http_request_duration_seconds_bucket",
        'mtc_outbox_queue_depth{status="pending"}',
        'mtc_outbox_queue_depth{status="dead_letter"}',
        "mtc_ledger_entries_total",
        "mtc_active_pin_lockouts_total",
        "mtc_active_staff_sessions_total",
    ):
        assert metric_name in m.text, f"Missing Prometheus metric: {metric_name}"

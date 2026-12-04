"""Correlation ID middleware, structured JSON logging, and Prometheus /metrics."""

import hmac
import json
import logging
import re
import threading
import time
import uuid
from collections import defaultdict

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from mtc.auth.session import verify_session_token
from mtc.config import settings
from mtc.db.main import get_conn

logger = logging.getLogger("mtc.access")
router = APIRouter(tags=["observability"])

_SAFE_REQ_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_LATENCY_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


class MetricsRegistry:
    """In-process thread-safe Prometheus metric collector."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._request_counts: dict[tuple[str, str, int], int] = defaultdict(int)
        self._duration_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._duration_count: dict[tuple[str, str], int] = defaultdict(int)
        self._duration_buckets: dict[tuple[str, str, float], int] = defaultdict(int)

    def observe_http(
        self, *, method: str, route: str, status_code: int, duration_seconds: float
    ) -> None:
        with self._lock:
            self._request_counts[(method, route, status_code)] += 1
            self._duration_sum[(method, route)] += duration_seconds
            self._duration_count[(method, route)] += 1
            for le in _LATENCY_BUCKETS:
                if duration_seconds <= le:
                    self._duration_buckets[(method, route, le)] += 1

    def render_http_metrics(self) -> list[str]:
        lines = [
            "# HELP mtc_http_requests_total Total HTTP requests processed by route and status.",
            "# TYPE mtc_http_requests_total counter",
        ]
        with self._lock:
            for (method, route, status), count in sorted(self._request_counts.items()):
                lines.append(
                    f'mtc_http_requests_total{{method="{method}",route="{route}",status="{status}"}} {count}'
                )
            lines.extend(
                [
                    "# HELP mtc_http_request_duration_seconds HTTP request latency histogram in seconds.",
                    "# TYPE mtc_http_request_duration_seconds histogram",
                ]
            )
            for (method, route), total_count in sorted(self._duration_count.items()):
                for le in _LATENCY_BUCKETS:
                    b_count = self._duration_buckets.get((method, route, le), 0)
                    lines.append(
                        f'mtc_http_request_duration_seconds_bucket{{method="{method}",route="{route}",le="{le}"}} {b_count}'
                    )
                lines.append(
                    f'mtc_http_request_duration_seconds_bucket{{method="{method}",route="{route}",le="+Inf"}} {total_count}'
                )
                lines.append(
                    f'mtc_http_request_duration_seconds_sum{{method="{method}",route="{route}"}} {self._duration_sum[(method, route)]:.6f}'
                )
                lines.append(
                    f'mtc_http_request_duration_seconds_count{{method="{method}",route="{route}"}} {total_count}'
                )
        return lines


registry = MetricsRegistry()


def _resolve_request_id(raw_header: str | None) -> str:
    if raw_header:
        candidate = raw_header.strip()
        if _SAFE_REQ_ID.match(candidate):
            return candidate
    return uuid.uuid4().hex


def _route_label(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


class RequestObservabilityMiddleware(BaseHTTPMiddleware):
    """Attach X-Request-ID, record Prometheus metrics, and emit PII-free JSON access logs."""

    async def dispatch(self, request: Request, call_next) -> Response:
        req_id = _resolve_request_id(request.headers.get("X-Request-ID"))
        request.state.request_id = req_id
        start = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception:
            duration = time.perf_counter() - start
            route = _route_label(request)
            registry.observe_http(
                method=request.method,
                route=route,
                status_code=500,
                duration_seconds=duration,
            )
            logger.error(
                json.dumps(
                    {
                        "event": "http_request",
                        "request_id": req_id,
                        "method": request.method,
                        "route": route,
                        "status_code": 500,
                        "duration_ms": round(duration * 1000, 2),
                    }
                )
            )
            raise

        duration = time.perf_counter() - start
        route = _route_label(request)
        registry.observe_http(
            method=request.method,
            route=route,
            status_code=response.status_code,
            duration_seconds=duration,
        )
        response.headers["X-Request-ID"] = req_id

        if route != "/metrics":
            logger.info(
                json.dumps(
                    {
                        "event": "http_request",
                        "request_id": req_id,
                        "method": request.method,
                        "route": route,
                        "status_code": response.status_code,
                        "duration_ms": round(duration * 1000, 2),
                    }
                )
            )
        return response


async def _require_metrics_access(
    authorization: str | None = Header(None, alias="Authorization"),
    conn: asyncpg.Connection = Depends(get_conn),
) -> None:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Bearer token required for /metrics")
    bearer = authorization[7:].strip()
    if settings.metrics_token and hmac.compare_digest(
        bearer.encode("utf-8"), settings.metrics_token.encode("utf-8")
    ):
        return
    session = await verify_session_token(conn, bearer)
    if session and session.get("role") == "audit":
        if settings.environment == "production" and not session.get("mfa_verified"):
            raise HTTPException(
                403, "MFA required for audit metrics access in production"
            )
        return
    raise HTTPException(403, "Invalid metrics token or insufficient role")


@router.get("/metrics", include_in_schema=False)
async def prometheus_metrics(
    _: None = Depends(_require_metrics_access),
    conn: asyncpg.Connection = Depends(get_conn),
) -> Response:
    """Expose HTTP counters/histograms plus live PostgreSQL ledger & outbox gauges."""
    lines = registry.render_http_metrics()

    outbox_rows = await conn.fetch(
        "SELECT status, count(*)::bigint AS cnt FROM outbox GROUP BY status"
    )
    counts_by_status = {r["status"]: int(r["cnt"]) for r in outbox_rows}
    lines.extend(
        [
            "# HELP mtc_outbox_queue_depth Number of transactional outbox items by status.",
            "# TYPE mtc_outbox_queue_depth gauge",
        ]
    )
    for st in ("pending", "processing", "delivered", "dead_letter"):
        lines.append(
            f'mtc_outbox_queue_depth{{status="{st}"}} {counts_by_status.get(st, 0)}'
        )

    ledger_total = (
        await conn.fetchval("SELECT count(*)::bigint FROM ledger_entries") or 0
    )
    active_lockouts = (
        await conn.fetchval(
            "SELECT count(*)::bigint FROM pin_lockouts WHERE locked_until IS NOT NULL AND locked_until > now()"
        )
        or 0
    )
    active_sessions = (
        await conn.fetchval(
            "SELECT count(*)::bigint FROM staff_sessions WHERE revoked_at IS NULL AND expires_at > now()"
        )
        or 0
    )

    lines.extend(
        [
            "# HELP mtc_ledger_entries_total Total immutable double-entry ledger postings.",
            "# TYPE mtc_ledger_entries_total gauge",
            f"mtc_ledger_entries_total {int(ledger_total)}",
            "# HELP mtc_active_pin_lockouts_total Active locker PIN brute-force lockouts.",
            "# TYPE mtc_active_pin_lockouts_total gauge",
            f"mtc_active_pin_lockouts_total {int(active_lockouts)}",
            "# HELP mtc_active_staff_sessions_total Non-revoked unexpired staff sessions.",
            "# TYPE mtc_active_staff_sessions_total gauge",
            f"mtc_active_staff_sessions_total {int(active_sessions)}",
        ]
    )

    return Response(
        content="\n".join(lines) + "\n",
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )

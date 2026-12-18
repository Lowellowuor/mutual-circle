"""Mutual Circle API — main entrypoint."""

import logging
import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from mtc.api_v1 import configure_openapi, v1_router
from mtc.config import settings
from mtc.cors import RouteCORSMiddleware, origin_allowed
from mtc.db.main import close_pool, get_pool, health_check
from mtc.observability.metrics import RequestObservabilityMiddleware
from mtc.observability.metrics import router as observability_router
from mtc.observability.sentry import start_if_configured
from mtc.routes.admin import router as admin_router
from mtc.routes.admin_partners import router as admin_partners_router
from mtc.routes.admin_payouts import router as admin_payouts_router
from mtc.routes.admin_staff import router as admin_staff_router
from mtc.routes.audit import router as audit_router
from mtc.routes.campaigns import router as campaigns_router
from mtc.routes.console_auth import router as console_auth_router
from mtc.routes.console_staff import router as console_staff_router
from mtc.routes.console_work import router as console_work_router
from mtc.routes.delivery_reports import router as delivery_reports_router
from mtc.routes.donor_account import router as donor_account_router
from mtc.routes.donor_auth import router as donor_auth_router
from mtc.routes.donors import router as donors_router
from mtc.routes.enrolment import router as enrolment_router
from mtc.routes.evidence_access import router as evidence_access_router
from mtc.routes.fulfilment import router as fulfilment_router
from mtc.routes.helplines import router as helplines_router
from mtc.routes.institutional import router as institutional_router
from mtc.routes.ledger_anchors import router as ledger_anchors_router
from mtc.routes.ledger_public import router as ledger_public_router
from mtc.routes.locker import router as locker_router
from mtc.routes.me import router as me_router
from mtc.routes.notifications import router as notifications_router
from mtc.routes.opportunities import router as opportunities_router
from mtc.routes.partner import router as partner_router
from mtc.routes.partners import router as partners_router
from mtc.routes.payments import router as payments_router
from mtc.routes.pledges import router as pledges_router
from mtc.routes.privacy import router as privacy_router
from mtc.routes.public import router as public_router
from mtc.routes.reconciliation import router as reconciliation_router
from mtc.routes.requester import router as requester_router
from mtc.routes.sms import router as sms_router
from mtc.routes.staff import router as staff_router
from mtc.routes.stats import router as stats_router
from mtc.routes.surveys import router as surveys_router
from mtc.routes.ussd import router as ussd_router
from mtc.routes.webhooks import router as webhooks_router
from mtc.routes.whatsapp_webhook import router as whatsapp_router
from mtc.utils.client_ip import trusted_networks

logging.basicConfig(level=settings.log_level.upper())
logger = logging.getLogger(__name__)

# Before the app is created, so Sentry can hook into it.
start_if_configured(logger)


_REQUIRED_SECRETS = (
    "JWT_SECRET",
    "LEDGER_HMAC_KEY",
    "TOKEN_HMAC_KEY_CURRENT",
    "PARTNER_HMAC_KEY",
    "CHUI_WEBHOOK_SECRET",
    "PAYSTACK_SECRET_KEY",
    "AT_API_KEY",
    "AT_WEBHOOK_SECRET",
    "METRICS_TOKEN",
)


def _validate_secrets() -> None:
    """Fail-fast on missing or weak secrets in production.

    Development keeps working with empty values -- safe locally, and
    useful for testing without real credentials. Production refuses to
    start if any security-critical secret is empty or shorter than 32
    characters. An empty JWT_SECRET in production means forgeable staff
    tokens; an empty TOKEN_HMAC_KEY_CURRENT means requester tokens are
    computable from a phone number; an empty LEDGER_HMAC_KEY means the
    tamper-evident ledger is not tamper-evident.
    """
    values = {
        "JWT_SECRET": settings.jwt_secret,
        "LEDGER_HMAC_KEY": settings.ledger_hmac_key,
        "TOKEN_HMAC_KEY_CURRENT": settings.token_hmac_key_current,
        "PARTNER_HMAC_KEY": settings.partner_hmac_key,
        "CHUI_WEBHOOK_SECRET": settings.chui_webhook_secret,
        "PAYSTACK_SECRET_KEY": settings.paystack_secret_key,
        "AT_API_KEY": settings.at_api_key,
        "AT_WEBHOOK_SECRET": settings.at_webhook_secret,
        "METRICS_TOKEN": settings.metrics_token,
    }
    missing = [
        name for name in _REQUIRED_SECRETS if not values[name] or len(values[name]) < 32
    ]

    if settings.environment == "production":
        if missing:
            raise RuntimeError(
                "Cannot start in production without strong values for: "
                + ", ".join(missing)
                + ". Each must be at least 32 characters. "
                + "Set them in .env before deploying."
            )
    elif missing:
        logger.warning(
            "Running in %s mode with weak or empty secrets: %s. "
            "Fine for local development. Production will refuse to start.",
            settings.environment,
            ", ".join(missing),
        )


def _log_integration_status() -> None:
    """Log which external integrations are configured (no fail-fast).

    Production fail-fast for these keys lives in _validate_secrets. In
    development, empty values are logged here so it is obvious why a
    payment or SMS call fails.
    """
    integrations = {
        "Paystack (donations + pledges)": bool(settings.paystack_secret_key),
        "Africa's Talking (SMS)": all(
            [
                settings.at_api_key,
                settings.at_username,
            ]
        ),
    }
    for name, configured in integrations.items():
        if configured:
            logger.info("Integration configured: %s", name)
        else:
            logger.warning(
                "Integration NOT configured: %s. Related routes will fail if called.",
                name,
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting in %s mode", settings.environment)
    _validate_secrets()
    _check_console_config()
    _check_proxy_config()
    _log_integration_status()
    try:
        await get_pool()
    except Exception as exc:
        logger.warning("Database not connected at startup: %s", exc)
    yield
    await close_pool()
    logger.info("Shutdown complete")


def _check_proxy_config() -> None:
    """Per-IP limits and AT_ALLOWED_IPS depend on knowing the visitor's address."""
    networks = trusted_networks(settings.trusted_proxies)  # ValueError stops a bad value
    if settings.environment not in ("staging", "production"):
        return
    if not networks:
        logger.warning(
            "TRUSTED_PROXIES is empty, so X-Forwarded-For is ignored. Behind a proxy or a "
            "hosting platform, everyone then shares one set of IP limits (docs/deploy.md)."
        )
    # Uvicorn can rewrite the peer address from the same header before we see it.
    if os.getenv("FORWARDED_ALLOW_IPS") != "" and "--no-proxy-headers" not in sys.argv:
        logger.warning(
            "Uvicorn may be reading X-Forwarded-For itself. Start it with --no-proxy-headers, "
            "or set FORWARDED_ALLOW_IPS to an empty value."
        )


def _check_console_config() -> None:
    """Staff sign in with individual accounts; shared env-var IDs are dev/test only."""
    legacy_ids = (settings.staff_enrol_id, settings.staff_fulf_id, settings.staff_audit_id)
    if settings.legacy_staff_logins_allowed():
        return
    if any(legacy_ids):
        logger.warning(
            "STAFF_*_ID / STAFF_*_PIN_HASH are ignored in %s and can be removed. "
            "Create staff accounts instead (docs/deploy.md).",
            settings.environment,
        )
    origins = settings.console_origins()
    if not origins:
        logger.warning("CONSOLE_ORIGIN is not set: the staff console cannot connect.")
    insecure = [o for o in origins if not o.startswith("https://")]
    if insecure:
        raise RuntimeError("CONSOLE_ORIGIN must use https:// outside development")


_IS_PROD = settings.environment == "production"
app = FastAPI(
    title="Mutual Circle API",
    version="1.0.0",
    description="Anonymized resource-sharing network - R.U.T.H prototype backend",
    docs_url=None if _IS_PROD else "/docs",
    redoc_url=None if _IS_PROD else "/redoc",
    openapi_url=None if _IS_PROD else "/openapi.json",
    lifespan=lifespan,
)

# ─── Unhandled-exception handler with CORS headers ─────────────────────────
# FastAPI's default 500 response does not include Access-Control-Allow-Origin
# because the CORSMiddleware's response wrapper runs before this handler. Browsers
# then report the 500 as a "CORS error", which is misleading. This handler
# manually adds CORS headers so the client sees the actual HTTP 500.

@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    origin = request.headers.get("origin")
    cors_headers = {}
    if origin and origin_allowed(request.url.path, origin):
        cors_headers["Access-Control-Allow-Origin"] = origin
        cors_headers["Access-Control-Allow-Credentials"] = "true"
    # Sentry, when it is on, reports this from the log.
    logger.exception(
        "Unhandled exception on %s %s: %s",
        request.method,
        request.url.path,
        type(exc).__name__,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "path": request.url.path},
        headers=cors_headers,
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Normalize every HTTPException into {ok: false, reason, status}.

    Every ``raise HTTPException(...)`` in the codebase now returns a
    consistent JSON envelope instead of FastAPI's default ``{"detail": ...}``.
    HTTP status codes preserved so clients can still branch on 4xx/5xx.
    """
    extra: dict[str, object] = {}
    if isinstance(exc.detail, dict):
        # Structured errors: {"reason": code, "message": text to show, ...}
        extra = {k: v for k, v in exc.detail.items() if k not in ("ok", "status")}
    reason = str(extra.get("reason") or exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content={**extra, "ok": False, "reason": reason, "status": exc.status_code},
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Same envelope for FastAPI's automatic 422 validation errors.

    FastAPI's default is ``{"detail": [{"loc": [...], "msg": "...", "type": "..."}]}``.
    We surface a human-readable ``reason`` (first error's msg) plus the full
    ``errors`` array for clients that want to render field-specific feedback.
    """

    # Pydantic v2 stores raw exception objects in `ctx` for custom
    # validators (e.g. ValueError). Those are not JSON serializable, so
    # stringify every non-primitive before handing the list to JSONResponse.
    def _safe(v):
        if isinstance(v, (str, int, float, bool, type(None))):
            return v
        if isinstance(v, (list, tuple)):
            return [_safe(x) for x in v]
        if isinstance(v, dict):
            return {str(k): _safe(x) for k, x in v.items()}
        return str(v)

    # Leave out `input`: it repeats what was sent, which may be a password.
    errors = [
        _safe({k: v for k, v in e.items() if k != "input"}) for e in exc.errors()
    ]
    first = errors[0] if errors else {"msg": "Validation failed"}
    reason = first.get("msg", "Validation failed")
    return JSONResponse(
        status_code=422,
        content={"ok": False, "reason": reason, "status": 422, "errors": errors},
    )


from starlette.middleware.base import BaseHTTPMiddleware as _SecBaseMiddleware


class SecurityHeadersMiddleware(_SecBaseMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        if settings.environment == "production":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
            )
        return response


app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestObservabilityMiddleware)

app.add_middleware(RouteCORSMiddleware)

app.include_router(public_router)
app.include_router(requester_router)
app.include_router(staff_router)
app.include_router(console_auth_router)
app.include_router(console_staff_router)
app.include_router(console_work_router)
app.include_router(fulfilment_router)
app.include_router(audit_router)
app.include_router(partner_router)
app.include_router(enrolment_router)
app.include_router(campaigns_router)
app.include_router(donors_router)
app.include_router(donor_auth_router)
app.include_router(pledges_router)
app.include_router(institutional_router)
app.include_router(webhooks_router)
app.include_router(surveys_router)
app.include_router(admin_router)
app.include_router(admin_staff_router)
app.include_router(admin_payouts_router)
app.include_router(admin_partners_router)
app.include_router(evidence_access_router)
app.include_router(delivery_reports_router)
app.include_router(reconciliation_router)
app.include_router(opportunities_router)
app.include_router(helplines_router)
app.include_router(stats_router)
app.include_router(notifications_router)
app.include_router(ledger_public_router)
app.include_router(ledger_anchors_router)
app.include_router(partners_router)
app.include_router(payments_router)
app.include_router(sms_router)
app.include_router(ussd_router)
app.include_router(whatsapp_router)
app.include_router(locker_router)
app.include_router(me_router)
app.include_router(donor_account_router)
app.include_router(privacy_router)
app.include_router(observability_router)
app.include_router(v1_router)
configure_openapi(app)


@app.get("/")
async def root():
    return {"service": "mutual-circle-api", "version": "1.0.0"}


@app.get("/health")
async def health():
    db = await health_check()
    return {"ok": True, "environment": settings.environment, "version": "1.0.0", **db}


@app.get("/ready")
async def ready():
    db = await health_check()
    return {"ready": db.get("db") == "connected", **db}

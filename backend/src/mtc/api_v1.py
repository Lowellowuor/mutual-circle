"""Versioned /api/v1 API router and OpenAPI schema enrichment for frontend SDKs."""

from fastapi import APIRouter
from fastapi.openapi.utils import get_openapi
from pydantic import BaseModel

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


class ApiErrorEnvelope(BaseModel):
    ok: bool = False
    reason: str
    status: int


v1_router = APIRouter(
    prefix="/api/v1",
    responses={
        400: {"model": ApiErrorEnvelope, "description": "Bad request"},
        401: {
            "model": ApiErrorEnvelope,
            "description": "Missing or invalid credentials",
        },
        403: {
            "model": ApiErrorEnvelope,
            "description": "Insufficient role permissions",
        },
        404: {"model": ApiErrorEnvelope, "description": "Resource not found"},
        409: {
            "model": ApiErrorEnvelope,
            "description": "State conflict or duplicate settlement",
        },
        422: {"model": ApiErrorEnvelope, "description": "Validation error"},
        429: {
            "model": ApiErrorEnvelope,
            "description": "Rate limit or PIN lockout active",
        },
    },
)

for _r in (
    public_router,
    requester_router,
    staff_router,
    console_auth_router,
    console_staff_router,
    console_work_router,
    fulfilment_router,
    audit_router,
    partner_router,
    enrolment_router,
    campaigns_router,
    donors_router,
    donor_auth_router,
    pledges_router,
    institutional_router,
    webhooks_router,
    surveys_router,
    admin_router,
    opportunities_router,
    helplines_router,
    stats_router,
    notifications_router,
    ledger_public_router,
    ledger_anchors_router,
    partners_router,
    payments_router,
    sms_router,
    ussd_router,
    locker_router,
    privacy_router,
    me_router,
    donor_account_router,
    admin_partners_router,
    admin_payouts_router,
    admin_staff_router,
    delivery_reports_router,
    evidence_access_router,
    reconciliation_router,
    whatsapp_router,
):
    v1_router.include_router(_r)


def configure_openapi(app) -> None:
    """Attach clean Bearer JWT, Requester X-Token, and Partner HMAC security schemes to OpenAPI."""

    def custom_openapi():
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title="Mutual Circle API",
            version="1.0.0",
            description="Institutional-grade, privacy-preserving mutual aid & disbursement API.",
            routes=app.routes,
        )
        schemes = schema.setdefault("components", {}).setdefault("securitySchemes", {})
        schemes["StaffBearerAuth"] = {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }
        schemes["ConsoleSessionAuth"] = {
            "type": "apiKey",
            "in": "cookie",
            "name": "__Host-mtc_console",
        }
        schemes["DonorSessionAuth"] = {
            "type": "apiKey",
            "in": "header",
            "name": "X-Donor-Session",
        }
        schemes["RequesterTokenAuth"] = {
            "type": "apiKey",
            "in": "header",
            "name": "X-Token",
        }
        schemes["PartnerHmacAuth"] = {
            "type": "apiKey",
            "in": "header",
            "name": "X-Partner-Signature",
        }
        app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = custom_openapi

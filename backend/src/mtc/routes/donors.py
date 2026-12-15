"""Donor contributions — blind pooled giving, leaderboard, profile."""

import logging
import uuid
from typing import Literal

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field, model_validator

from mtc import idempotency
from mtc.auth.donor import require_donor_session
from mtc.db.main import get_conn
from mtc.paystack.client import PaystackError
from mtc.paystack.payments import PaymentConflict, start_payment
from mtc.rate_limit.counter import RateLimitExceeded, check_ip_rate_limit
from mtc.routes.payments import PaystackPayBody
from mtc.utils.client_ip import get_client_ip

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/donations", tags=["donors"])


class DonateBody(BaseModel):
    amount_pence: int = Field(..., gt=0, le=100_000_000)
    is_anonymous: bool = True
    opt_in_ledger: bool = False
    # Where it goes: one cause, one campaign, or neither for "anywhere".
    category: (
        Literal["swap_bundle", "utility", "school_fee", "hospital_invoice"] | None
    ) = None
    campaign_id: uuid.UUID | None = None
    monthly: bool = False

    @model_validator(mode="after")
    def _one_target(self):
        if self.category and self.campaign_id:
            raise ValueError("Choose a category or a campaign, not both")
        return self


class ProfileBody(BaseModel):
    display_name: str = Field(default="", max_length=60)
    opt_in_ledger: bool = False


@router.post("")
async def create_donation(
    body: DonateBody,
    donor_hash: str = Depends(require_donor_session),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    conn: asyncpg.Connection = Depends(get_conn),
):
    cached = await idempotency.check_or_claim(
        conn, idempotency_key, "donation", donor_hash
    )
    if cached is not None:
        return cached

    try:
        if body.campaign_id and not await conn.fetchval(
            "SELECT 1 FROM campaigns WHERE id = $1 AND NOT is_closed", body.campaign_id
        ):
            raise HTTPException(422, "That campaign is not open for gifts")
        # Payments review #2: explicitly set status='unpaid' instead of
        # relying on the column default. The old default was 'paid', which
        # made every new donation immediately report "already paid".
        row = await conn.fetchrow(
            """INSERT INTO donor_contributions
                   (donor_hash, amount_pence, is_anonymous, opt_in_ledger, status,
                    category, campaign_id, monthly)
               VALUES ($1, $2, $3, $4, 'unpaid', $5, $6, $7) RETURNING id, created_at""",
            donor_hash,
            body.amount_pence,
            body.is_anonymous,
            body.opt_in_ledger,
            body.category,
            body.campaign_id,
            body.monthly,
        )
        response = {
            "id": str(row["id"]),
            "amount_pence": body.amount_pence,
            "is_anonymous": body.is_anonymous,
            "opt_in_ledger": body.opt_in_ledger,
            "category": body.category,
            "campaign_id": str(body.campaign_id) if body.campaign_id else None,
            "monthly": body.monthly,
            "status": "unpaid",
            "created_at": row["created_at"].isoformat(),
        }
        await idempotency.complete(
            conn, idempotency_key, "donation", donor_hash, response
        )
        return response
    except Exception:
        await idempotency.release(conn, idempotency_key, "donation", donor_hash)
        raise


@router.get("/mine")
async def my_donations(
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    rows = await conn.fetch(
        """SELECT dc.*, c.title AS campaign_title,
                  (SELECT p.reference FROM paystack_payments p
                   WHERE p.target_table = 'donor_contributions' AND p.target_id = dc.id
                   ORDER BY p.status = 'paid' DESC, p.created_at DESC LIMIT 1) AS reference
           FROM donor_contributions dc LEFT JOIN campaigns c ON c.id = dc.campaign_id
           WHERE dc.donor_hash = $1 ORDER BY dc.created_at DESC LIMIT 50""",
        donor_hash,
    )
    return {
        "donations": [
            {
                "id": str(r["id"]),
                "amount_pence": r["amount_pence"],
                "is_anonymous": r["is_anonymous"],
                "opt_in_ledger": r["opt_in_ledger"],
                "status": r["status"],
                "mpesa_receipt": r.get("mpesa_receipt", None),
                "reference": r["reference"],
                "category": r["category"],
                "campaign_id": str(r["campaign_id"]) if r["campaign_id"] else None,
                "campaign_title": r["campaign_title"],
                "monthly": r["monthly"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/leaderboard")
async def leaderboard(
    limit: int = 20,
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Public leaderboard — opt-in donors only, aggregate totals only.

    Per R.U.T.H 4.6, the recognition ledger must be aggregate and non-
    identifying. We show display name (or 'Anonymous Contributor') plus
    total given and number of gifts. No category breakdown, no recipient
    linkage, no per-donation timestamps. A gift given anonymously is left out,
    unless the donor opted that gift in.
    """
    limit = max(1, min(limit, 100))
    rows = await conn.fetch(
        """
        SELECT
            CASE
                WHEN dp.display_name IS NULL OR dp.display_name = '' THEN 'Anonymous Contributor'
                ELSE dp.display_name
            END AS display_name,
            SUM(dc.amount_pence) AS total_pence,
            COUNT(dc.id) AS gift_count
        FROM donor_contributions dc
        JOIN donor_profiles dp ON dp.donor_hash = dc.donor_hash
        WHERE dp.opt_in_ledger = TRUE AND dc.status = 'paid'
          AND (dc.opt_in_ledger OR NOT dc.is_anonymous)
        GROUP BY dc.donor_hash, dp.display_name
        ORDER BY total_pence DESC, display_name ASC
        LIMIT $1
        """,
        limit,
    )
    return {
        "leaderboard": [
            {
                "display_name": r["display_name"],
                "total_pence": r["total_pence"],
                "gift_count": r["gift_count"],
            }
            for r in rows
        ]
    }


@router.get("/profile")
async def get_profile(
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await conn.fetchrow(
        "SELECT display_name, opt_in_ledger FROM donor_profiles WHERE donor_hash = $1",
        donor_hash,
    )
    if row is None:
        return {"display_name": "", "opt_in_ledger": False, "has_profile": False}
    return {
        "display_name": row["display_name"] or "",
        "opt_in_ledger": row["opt_in_ledger"],
        "has_profile": True,
    }


@router.post("/profile")
async def update_profile(
    body: ProfileBody,
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await conn.fetchrow(
        """
        INSERT INTO donor_profiles (donor_hash, display_name, opt_in_ledger)
        VALUES ($1, $2, $3)
        ON CONFLICT (donor_hash) DO UPDATE
        SET display_name = EXCLUDED.display_name,
            opt_in_ledger = EXCLUDED.opt_in_ledger,
            updated_at = now()
        RETURNING display_name, opt_in_ledger
        """,
        donor_hash,
        body.display_name.strip(),
        body.opt_in_ledger,
    )
    return {
        "display_name": row["display_name"] or "",
        "opt_in_ledger": row["opt_in_ledger"],
    }


@router.post("/{donation_id}/pay")
async def pay_donation(
    donation_id: str,
    request: Request,
    body: PaystackPayBody | None = None,
    donor_hash: str = Depends(require_donor_session),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Open a Paystack checkout for a donation.

    Returns ``authorization_url`` (redirect the donor there) and
    ``reference``. The pending payment row is saved before Paystack is
    called. 409 if already paid or a checkout is in progress.
    """
    try:
        donation_uuid = uuid.UUID(donation_id)
    except ValueError:
        raise HTTPException(404, "Donation not found")

    try:
        await check_ip_rate_limit(
            conn,
            ip_address=get_client_ip(request),
            endpoint="pay",
        )
    except RateLimitExceeded as e:
        raise HTTPException(429, detail=e.reason)

    cached = await idempotency.check_or_claim(
        conn, idempotency_key, "donation_pay", donor_hash
    )
    if cached is not None:
        return cached

    try:
        row = await conn.fetchrow(
            "SELECT id, amount_pence, status FROM donor_contributions WHERE id = $1 AND donor_hash = $2",
            donation_uuid,
            donor_hash,
        )
        if not row:
            raise HTTPException(404, "Donation not found")
        if row["status"] == "paid":
            raise HTTPException(409, "Donation already paid")

        checkout = await start_payment(
            conn,
            target_table="donor_contributions",
            target_id=row["id"],
            donor_hash=donor_hash,
            amount_pence=row["amount_pence"],
            email=body.email if body else None,
        )
        response = {"ok": True, **checkout}
        await idempotency.complete(
            conn, idempotency_key, "donation_pay", donor_hash, response
        )
        return response
    except PaymentConflict as e:
        await idempotency.release(conn, idempotency_key, "donation_pay", donor_hash)
        raise HTTPException(409, str(e))
    except PaystackError as e:
        logger.warning("Donation %s: Paystack initialize failed: %s", donation_id, e)
        await idempotency.release(conn, idempotency_key, "donation_pay", donor_hash)
        raise HTTPException(503, "Payment provider unavailable. Please try again.")
    except HTTPException:
        await idempotency.release(conn, idempotency_key, "donation_pay", donor_hash)
        raise
    except Exception:
        logger.exception("Donation %s: payment initiation failed", donation_id)
        await idempotency.release(conn, idempotency_key, "donation_pay", donor_hash)
        raise HTTPException(500, "Payment initiation failed")

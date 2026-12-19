"""Aggregate stats Ã¢â‚¬â€ driven entirely by database state.

Every number here is computed from real tables. If the ledger is empty,
returns zeros. If donations exist, sums reflect them. No mocks.

Visibility rule: public responses never carry money donated in or any
pool balance (available, held or committed). The total donated is only
returned by ``GET /stats/donated`` to a signed-in donor or audit staff.
"""

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response

from mtc.auth.deps import get_current_session, require_role
from mtc.auth.donor import require_donor_session
from mtc.db.main import get_conn

router = APIRouter(prefix="/stats", tags=["stats"])

# Staff role allowed to read money-in totals (financial oversight).
DONATED_TOTAL_STAFF_ROLE = "audit"


async def require_donor_or_staff(
    request: Request,
    x_donor_session: str | None = Header(None, alias="X-Donor-Session"),
    authorization: str | None = Header(None, alias="Authorization"),
    conn: asyncpg.Connection = Depends(get_conn),
) -> str:
    """A valid donor session, or an audit staff session. Anything else is 401/403.

    Reuses the existing donor and staff checks so expiry, revocation and the
    production MFA rule behave exactly as on every other protected route.
    """
    if x_donor_session:
        await require_donor_session(x_donor_session=x_donor_session, conn=conn)
        return "donor"
    if authorization:
        session = await get_current_session(request=request, authorization=authorization, conn=conn)
        await require_role(DONATED_TOTAL_STAFF_ROLE)(session=session)
        return "staff"
    raise HTTPException(401, "Sign in as a donor or staff member to see this figure")


@router.get("/impact")
async def impact_stats(conn: asyncpg.Connection = Depends(get_conn)):
    """Public outcome counts only. No money-in or balance figures."""
    bundles = (
        await conn.fetchval(
            "SELECT COUNT(*) FROM requests WHERE type = 'swap' AND status IN ('collected', 'verified')"
        )
        or 0
    )
    utility_meters = (
        await conn.fetchval(
            "SELECT COUNT(*) FROM requests WHERE category = 'utility' AND status IN ('submitted_to_partner', 'voucher_issued', 'fulfilled')"
        )
        or 0
    )
    students = (
        await conn.fetchval(
            "SELECT COUNT(*) FROM requests WHERE category = 'school_fee' AND status IN ('submitted_to_partner', 'voucher_issued', 'fulfilled')"
        )
        or 0
    )
    return {
        "bundles_delivered": int(bundles),
        "utility_meters_paid": int(utility_meters),
        "student_terms_paid": int(students),
    }


@router.get("/donated")
async def donated_stats(
    response: Response,
    _viewer: str = Depends(require_donor_or_staff),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Total money donated into the circle (paid gifts only). Donors and audit staff only."""
    row = await conn.fetchrow(
        """SELECT COALESCE(SUM(amount_pence), 0)::bigint AS total,
                  COUNT(*)::bigint AS gifts,
                  COUNT(DISTINCT donor_hash)::bigint AS donors
           FROM donor_contributions
           WHERE status = 'paid'"""
    )
    response.headers["Cache-Control"] = "private, no-store"
    return {
        "total_donated_pence": int(row["total"]) if row else 0,
        "gift_count": int(row["gifts"]) if row else 0,
        "donor_count": int(row["donors"]) if row else 0,
    }


@router.get("/distribution")
async def distribution_stats(conn: asyncpg.Connection = Depends(get_conn)):
    """Public split of money paid OUT by category (payout ledger categories only)."""
    rows = await conn.fetch(
        """
        SELECT category, COUNT(*) AS cnt, SUM(amount_pence) AS total
        FROM ledger_entries
        GROUP BY category
        """
    )
    totals = {
        "swap_bundle": 0,
        "utility": 0,
        "school_fee": 0,
        "hospital_invoice": 0,
    }
    counts = {k: 0 for k in totals}
    for r in rows:
        if r["category"] in totals:
            totals[r["category"]] = int(r["total"] or 0)
            counts[r["category"]] = int(r["cnt"] or 0)

    grand = sum(totals.values())

    def pct(x):
        return round((x / grand * 100), 1) if grand > 0 else 0.0

    return {
        "total_pence": grand,
        "by_category": [
            {
                "category": "swap_bundle",
                "label": "Food & hygiene",
                "count": counts["swap_bundle"],
                "total_pence": totals["swap_bundle"],
                "percentage": pct(totals["swap_bundle"]),
            },
            {
                "category": "utility",
                "label": "Utility bills",
                "count": counts["utility"],
                "total_pence": totals["utility"],
                "percentage": pct(totals["utility"]),
            },
            {
                "category": "school_fee",
                "label": "School fees",
                "count": counts["school_fee"],
                "total_pence": totals["school_fee"],
                "percentage": pct(totals["school_fee"]),
            },
            {
                "category": "hospital_invoice",
                "label": "Hospital bills",
                "count": counts["hospital_invoice"],
                "total_pence": totals["hospital_invoice"],
                "percentage": pct(totals["hospital_invoice"]),
            },
        ],
    }


@router.get("/week")
async def week_stats(
    response: Response,
    _viewer: str = Depends(require_donor_or_staff),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """The circle over the last 7 days. Carries money in, so donors and audit only."""
    given = await conn.fetchval(
        """SELECT COALESCE(SUM(amount_pence), 0)::bigint FROM donor_contributions
           WHERE status = 'paid' AND created_at >= now() - interval '7 days'"""
    )
    # Erased requests all carry the same token, so each counts as its own family.
    row = await conn.fetchrow(
        """SELECT COUNT(DISTINCT CASE WHEN r.token_hash = 'REDACTED' THEN r.id::text
                                      ELSE r.token_hash END) AS families,
                  COUNT(DISTINCT r.id) FILTER (WHERE r.category = 'utility') AS tokens,
                  COUNT(DISTINCT r.id) FILTER (WHERE r.type = 'swap') AS bundles
           FROM request_status_history h JOIN requests r ON r.id = h.request_id
           WHERE h.status IN ('fulfilled', 'collected') AND h.status = r.status
             AND h.changed_at >= now() - interval '7 days'"""
    )
    response.headers["Cache-Control"] = "private, no-store"
    return {
        "given_pence": int(given),
        "families_helped": int(row["families"]),
        "tokens_sent": int(row["tokens"]),
        "bundles_collected": int(row["bundles"]),
    }

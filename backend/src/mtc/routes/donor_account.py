"""The signed-in donor's own account: home, impact, monthly gift, inbox, delete.

Everything is scoped to the donor behind X-Donor-Session.
"""

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, model_validator

from mtc.audit.log import append_audit
from mtc.auth.donor import require_donor_session
from mtc.db.main import get_conn
from mtc.db.rls import donor_rls_scope
from mtc.routes.campaigns import campaign_dict

router = APIRouter(prefix="/donors/me", tags=["donor-account"])

CATEGORIES = ("swap_bundle", "utility", "school_fee", "hospital_invoice")
CIRCLE_KEEPER_PENCE = 2_500_000

# Erased requests all carry the same token, so each counts as its own family.
_FAMILY = "CASE WHEN r.token_hash = 'REDACTED' THEN r.id::text ELSE r.token_hash END"


class MonthlyBody(BaseModel):
    amount_pence: int | None = Field(None, ge=100, le=100_000_000)
    paused: bool | None = None

    @model_validator(mode="after")
    def _something_to_change(self):
        if self.amount_pence is None and self.paused is None:
            raise ValueError("Send amount_pence or paused")
        return self


async def _families_helped(conn: asyncpg.Connection, donor_hash: str) -> int:
    """Families the circle has helped since this donor's first paid gift.

    Gifts are pooled and never traced to a person (R.U.T.H 4.6), so this is what
    the circle did while the donor was part of it, not a share of their money.
    """
    return int(
        await conn.fetchval(
            f"""SELECT COUNT(DISTINCT {_FAMILY})
                FROM request_status_history h JOIN requests r ON r.id = h.request_id
                WHERE h.status IN ('fulfilled', 'collected') AND h.status = r.status
                  AND h.changed_at >= (
                      SELECT MIN(created_at) FROM donor_contributions
                      WHERE donor_hash = $1 AND status = 'paid')""",
            donor_hash,
        )
        or 0
    )


@router.get("/home")
async def donor_home(
    response: Response,
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    response.headers["Cache-Control"] = "private, no-store"
    given = await conn.fetchval(
        """SELECT COALESCE(SUM(amount_pence), 0)::bigint FROM donor_contributions
           WHERE donor_hash = $1 AND status = 'paid'
             AND created_at >= date_trunc('year', now() AT TIME ZONE 'Africa/Nairobi')
                               AT TIME ZONE 'Africa/Nairobi'""",
        donor_hash,
    )
    pledges = await conn.fetchval(
        "SELECT COUNT(*) FROM pledges WHERE donor_hash = $1 AND status <> 'settled'",
        donor_hash,
    )
    return {
        "given_this_year_pence": int(given),
        "families_helped": await _families_helped(conn, donor_hash),
        "active_pledges": int(pledges),
    }


@router.get("/impact")
async def donor_impact(
    response: Response,
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    response.headers["Cache-Control"] = "private, no-store"
    rows = await conn.fetch(
        """SELECT COALESCE(dc.category, c.category) AS category,
                  SUM(dc.amount_pence)::bigint AS total
           FROM donor_contributions dc LEFT JOIN campaigns c ON c.id = dc.campaign_id
           WHERE dc.donor_hash = $1 AND dc.status = 'paid'
           GROUP BY 1""",
        donor_hash,
    )
    by_category = dict.fromkeys(CATEGORIES, 0)
    for r in rows:
        if r["category"]:
            by_category[r["category"]] += int(r["total"])
        else:
            # Gifts to "anywhere in the circle" are shared over the four causes.
            share, rest = divmod(int(r["total"]), len(CATEGORIES))
            for i, category in enumerate(CATEGORIES):
                by_category[category] += share + (1 if i < rest else 0)
    total = sum(int(r["total"]) for r in rows)
    school = any(r["category"] == "school_fee" for r in rows)
    streak = await conn.fetchval(
        """WITH months AS (
               SELECT DISTINCT date_trunc('month', created_at) AS m
               FROM donor_contributions
               WHERE donor_hash = $1 AND status = 'paid' AND monthly)
           SELECT EXISTS (
               SELECT 1 FROM months a
               JOIN months b ON b.m = a.m + interval '1 month'
               JOIN months c ON c.m = a.m + interval '2 months')""",
        donor_hash,
    )
    return {
        "total_pence": total,
        "families_helped": await _families_helped(conn, donor_hash),
        "by_category": by_category,
        "badges": {
            "first_gift": total > 0,
            "monthly_giver": bool(streak),
            "school_friend": school,
            "circle_keeper": total >= CIRCLE_KEEPER_PENCE,
        },
    }


@router.get("/campaigns")
async def donor_campaigns(
    response: Response,
    _donor: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Campaigns with live progress.

    The public GET /campaigns shows only the figure staff entered: money coming
    in is for signed-in donors (see routes/stats.py).
    """
    response.headers["Cache-Control"] = "private, no-store"
    rows = await conn.fetch(
        """SELECT c.*, (SELECT COALESCE(SUM(dc.amount_pence), 0)
                        FROM donor_contributions dc
                        WHERE dc.campaign_id = c.id AND dc.status = 'paid') AS gifts
           FROM campaigns c ORDER BY c.created_at ASC"""
    )
    return {
        "campaigns": [
            campaign_dict(r, r["pooled_amount_pence"] + int(r["gifts"])) for r in rows
        ]
    }


async def _plan(conn: asyncpg.Connection, donor_hash: str) -> dict:
    async with donor_rls_scope(conn, donor_hash):
        row = await conn.fetchrow(
            """SELECT amount_pence, category, campaign_id, paused, next_charge_at,
                      authorization_encrypted IS NOT NULL AS automatic
               FROM donor_monthly_plans WHERE donor_hash = $1""",
            donor_hash,
        )
    if row is None:
        raise HTTPException(404, "No monthly gift")
    title = None
    if row["campaign_id"]:
        title = await conn.fetchval(
            "SELECT title FROM campaigns WHERE id = $1", row["campaign_id"]
        )
    return {
        "amount_pence": row["amount_pence"],
        "category": row["category"],
        "campaign_id": str(row["campaign_id"]) if row["campaign_id"] else None,
        "campaign_title": title,
        "paused": row["paused"],
        "next_charge_at": row["next_charge_at"].isoformat(),
        # False for M-Pesa and bank gifts: the donor is reminded, not charged.
        "automatic": row["automatic"],
    }


@router.get("/monthly")
async def get_monthly(
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return await _plan(conn, donor_hash)


@router.patch("/monthly")
async def update_monthly(
    body: MonthlyBody,
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Change the amount, pause or resume.

    Resuming keeps the day of the month and never charges for paused months.
    """
    async with donor_rls_scope(conn, donor_hash):
        await conn.execute(
            """UPDATE donor_monthly_plans
               SET amount_pence = COALESCE($2, amount_pence),
                   next_charge_at = CASE
                       WHEN paused AND $3 IS FALSE AND next_charge_at <= now()
                       THEN next_charge_at + make_interval(months => (
                           EXTRACT(YEAR FROM age(now(), next_charge_at)) * 12
                           + EXTRACT(MONTH FROM age(now(), next_charge_at)) + 1)::int)
                       ELSE next_charge_at END,
                   failed_charges = CASE WHEN paused AND $3 IS FALSE THEN 0
                                         ELSE failed_charges END,
                   paused = COALESCE($3, paused),
                   updated_at = now()
               WHERE donor_hash = $1""",
            donor_hash,
            body.amount_pence,
            body.paused,
        )
    return await _plan(conn, donor_hash)


@router.delete("/monthly")
async def cancel_monthly(
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Stop monthly giving and forget the saved card authorisation."""
    async with donor_rls_scope(conn, donor_hash):
        await conn.execute(
            "DELETE FROM donor_monthly_plans WHERE donor_hash = $1", donor_hash
        )
    return {"ok": True}


@router.get("/notifications")
async def donor_notifications(
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    async with donor_rls_scope(conn, donor_hash):
        rows = await conn.fetch(
            """SELECT id, kind, title, content, created_at, read_at
               FROM donor_notifications WHERE donor_hash = $1
               ORDER BY created_at DESC LIMIT 50""",
            donor_hash,
        )
    return {
        "notifications": [
            {
                "id": str(r["id"]),
                "kind": r["kind"],
                "title": r["title"],
                "content": r["content"],
                "created_at": r["created_at"].isoformat(),
                "read_at": r["read_at"].isoformat() if r["read_at"] else None,
            }
            for r in rows
        ]
    }


@router.patch("/notifications/read-all")
async def read_donor_notifications(
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    async with donor_rls_scope(conn, donor_hash):
        result = await conn.execute(
            """UPDATE donor_notifications SET read_at = now()
               WHERE donor_hash = $1 AND read_at IS NULL""",
            donor_hash,
        )
    return {"ok": True, "marked": int(result.split()[-1])}


@router.delete("")
async def delete_donor(
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Delete the donor account.

    The profile, phone link, sessions, monthly gift and inbox go. Past gifts stay
    as accounting records under a random id that nothing connects to a person.
    """
    async with conn.transaction():
        phone_hash = await conn.fetchval(
            "SELECT phone_hash FROM donor_profiles WHERE donor_hash = $1", donor_hash
        )
        # Sessions, the monthly plan and the inbox go with the profile.
        await conn.execute(
            "DELETE FROM donor_profiles WHERE donor_hash = $1", donor_hash
        )
        await conn.execute(
            "DELETE FROM donor_otp_challenges WHERE phone_hash = $1", phone_hash
        )
        await append_audit(
            conn,
            actor_role="system",
            actor_id="donor-account-erasure",
            action="Donor account deleted",
            target_hash=donor_hash,
        )
    return {"ok": True}

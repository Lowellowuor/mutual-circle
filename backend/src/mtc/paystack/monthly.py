"""Monthly giving.

A plan starts when a gift marked monthly is paid. If the donor paid by card,
Paystack returns a reusable authorisation, kept encrypted, and the worker
charges it once a month. M-Pesa and bank payments cannot be charged again
without the donor, so on those plans the worker only leaves a reminder.

Each renewal follows the same rules as any payment (see payments.py): the
pending row is committed before Paystack is called, and only Paystack's verify
answer marks it paid. The plan moves to its next date in that same commit, so a
crash can never charge a month twice.
"""

import json
import logging
from typing import Any

import asyncpg

from mtc.config import settings
from mtc.crypto import decrypt_phone, encrypt_phone
from mtc.notifications.donor import notify_donor
from mtc.paystack import payments
from mtc.paystack.client import (
    PaystackError,
    charge_authorization,
    verify_transaction,
)

logger = logging.getLogger(__name__)

MAX_FAILED_CHARGES = 3
RETRY_DAYS = 3
SETTLE_AFTER_MINUTES = 10
_BATCH = 20


def _reusable_authorization(tx: dict[str, Any]) -> str | None:
    """Paystack's authorisation, encrypted, or None if it cannot be reused."""
    auth = tx.get("authorization")
    if not isinstance(auth, dict) or auth.get("reusable") is not True:
        return None
    customer = tx.get("customer")
    code = auth.get("authorization_code")
    email = customer.get("email") if isinstance(customer, dict) else None
    if not isinstance(code, str) or not isinstance(email, str):
        return None
    return encrypt_phone(json.dumps({"code": code, "email": email}))


async def on_gift_paid(
    conn: asyncpg.Connection, gift_id: Any, payment: Any, tx: dict[str, Any]
) -> None:
    """What follows a paid gift. Runs inside mark_paid's transaction."""
    await conn.execute(
        """INSERT INTO donor_monthly_plans
               (donor_hash, amount_pence, category, campaign_id, is_anonymous,
                next_charge_at, authorization_encrypted)
           SELECT dc.donor_hash, dc.amount_pence, dc.category, dc.campaign_id,
                  dc.is_anonymous, now() + interval '1 month', $2
           FROM donor_contributions dc
           JOIN donor_profiles dp ON dp.donor_hash = dc.donor_hash
           WHERE dc.id = $1 AND dc.monthly AND NOT dc.monthly_renewal
           ON CONFLICT (donor_hash) DO UPDATE SET
               amount_pence = EXCLUDED.amount_pence,
               category = EXCLUDED.category,
               campaign_id = EXCLUDED.campaign_id,
               is_anonymous = EXCLUDED.is_anonymous,
               next_charge_at = EXCLUDED.next_charge_at,
               authorization_encrypted = EXCLUDED.authorization_encrypted,
               paused = FALSE, failed_charges = 0, updated_at = now()""",
        gift_id,
        _reusable_authorization(tx),
    )
    await conn.execute(
        """UPDATE donor_monthly_plans p SET failed_charges = 0, updated_at = now()
           FROM donor_contributions dc
           WHERE dc.id = $1 AND dc.monthly_renewal AND p.donor_hash = dc.donor_hash""",
        gift_id,
    )
    await notify_donor(
        conn,
        payment["donor_hash"],
        "payment",
        "Your gift arrived",
        f"KSh {payment['amount_pence'] // 100:,} is now in the circle. Thank you.",
    )


async def run_monthly_giving(conn: asyncpg.Connection) -> dict[str, int]:
    """Worker job: settle unfinished renewals, then charge the plans that are due."""
    summary = {"charged": 0, "failed": 0, "reminded": 0, "pending": 0}
    if not settings.paystack_secret_key:
        return summary

    stuck = await conn.fetch(
        """SELECT p.reference, p.target_table, p.target_id, p.donor_hash,
                  p.amount_pence, p.currency, p.status
           FROM paystack_payments p
           JOIN donor_contributions dc ON dc.id = p.target_id
           WHERE p.target_table = 'donor_contributions' AND p.status = 'pending'
             AND dc.monthly_renewal
             AND p.updated_at < now() - make_interval(mins => $1)
           ORDER BY p.updated_at LIMIT $2""",
        SETTLE_AFTER_MINUTES,
        _BATCH,
    )
    for payment in stuck:
        # Goes to the back of the queue if Paystack still has no answer.
        await conn.execute(
            """UPDATE paystack_payments SET updated_at = now()
               WHERE reference = $1 AND status = 'pending'""",
            payment["reference"],
        )
        summary[await _settle(conn, payment)] += 1

    due = await conn.fetch(
        """SELECT donor_hash FROM donor_monthly_plans
           WHERE NOT paused AND next_charge_at <= now()
           ORDER BY next_charge_at LIMIT $1""",
        _BATCH,
    )
    for row in due:
        outcome = await _renew(conn, row["donor_hash"])
        if outcome:
            summary[outcome] += 1
    return summary


async def _renew(conn: asyncpg.Connection, donor_hash: str) -> str | None:
    async with conn.transaction():
        plan = await conn.fetchrow(
            """SELECT p.amount_pence, p.category, p.is_anonymous,
                      p.authorization_encrypted,
                      CASE WHEN c.is_closed THEN NULL ELSE p.campaign_id END AS campaign_id
               FROM donor_monthly_plans p
               LEFT JOIN campaigns c ON c.id = p.campaign_id
               WHERE p.donor_hash = $1 AND NOT p.paused AND p.next_charge_at <= now()
               FOR UPDATE OF p SKIP LOCKED""",
            donor_hash,
        )
        if plan is None:
            return None  # cancelled, paused, or taken by another worker
        # One month on. If the worker was down for longer, skip the missed
        # months instead of taking several gifts at once.
        await conn.execute(
            """UPDATE donor_monthly_plans
               SET next_charge_at = CASE
                       WHEN next_charge_at + interval '1 month' > now()
                       THEN next_charge_at + interval '1 month'
                       ELSE now() + interval '1 month' END,
                   campaign_id = $2, updated_at = now()
               WHERE donor_hash = $1""",
            donor_hash,
            plan["campaign_id"],
        )
        if plan["authorization_encrypted"] is None:
            await notify_donor(
                conn,
                donor_hash,
                "payment",
                "Your monthly gift is due",
                f"KSh {plan['amount_pence'] // 100:,} this month. M-Pesa and bank "
                "gifts need your approval each time, so open Give to send it.",
            )
            return "reminded"

        gift_id = await conn.fetchval(
            """INSERT INTO donor_contributions
                   (donor_hash, amount_pence, is_anonymous, opt_in_ledger, status,
                    category, campaign_id, monthly, monthly_renewal)
               VALUES ($1, $2, $3, NOT $3, 'pending_payment', $4, $5, TRUE, TRUE)
               RETURNING id""",
            donor_hash,
            plan["amount_pence"],
            plan["is_anonymous"],
            plan["category"],
            plan["campaign_id"],
        )
        payment = {
            "reference": payments.new_reference("donor_contributions"),
            "target_table": "donor_contributions",
            "target_id": gift_id,
            "donor_hash": donor_hash,
            "amount_pence": plan["amount_pence"],
            "currency": settings.paystack_currency.upper(),
        }
        await conn.execute(
            """INSERT INTO paystack_payments
                   (reference, target_table, target_id, donor_hash, amount_pence, currency)
               VALUES ($1, $2, $3, $4, $5, $6)""",
            *payment.values(),
        )

    try:
        auth = json.loads(decrypt_phone(plan["authorization_encrypted"]))
        await charge_authorization(
            authorization_code=auth["code"],
            email=auth["email"],
            amount_minor=payment["amount_pence"],
            reference=payment["reference"],
            currency=payment["currency"],
        )
    except PaystackError as exc:
        # A refusal can still have been recorded, and a timeout may have gone
        # through, so in every case the verify below decides.
        logger.warning("Monthly gift %s: charge call: %s", payment["reference"], exc)
    except (ValueError, KeyError):
        logger.error(
            "Monthly gift %s: saved authorisation is unreadable", payment["reference"]
        )
        return await _failed(conn, payment)
    return await _settle(conn, payment)


async def _settle(conn: asyncpg.Connection, payment: Any) -> str:
    """Ask Paystack how a renewal ended and record it."""
    try:
        tx = await verify_transaction(payment["reference"])
    except PaystackError as exc:
        if exc.status_code in (400, 404):  # Paystack never took this charge
            return await _failed(conn, payment)
        return "pending"
    outcome = await payments.apply_transaction(
        conn, payment, tx, record_failure=False
    )
    if outcome in ("paid", "duplicate"):
        return "charged"
    if str(tx.get("status") or "").lower() in ("failed", "reversed", "abandoned"):
        return await _failed(conn, payment)
    return "pending"


async def _failed(conn: asyncpg.Connection, payment: Any) -> str:
    """Close the payment, then try again in a few days or pause the plan."""
    async with conn.transaction():
        await payments.mark_unsuccessful(conn, payment["reference"], "failed")
        paused = await conn.fetchval(
            """UPDATE donor_monthly_plans
               SET failed_charges = failed_charges + 1,
                   paused = failed_charges + 1 >= $2,
                   next_charge_at = CASE WHEN failed_charges + 1 >= $2 THEN next_charge_at
                                         ELSE now() + make_interval(days => $3) END,
                   updated_at = now()
               WHERE donor_hash = $1 RETURNING paused""",
            payment["donor_hash"],
            MAX_FAILED_CHARGES,
            RETRY_DAYS,
        )
        if paused is None:
            return "failed"  # cancelled in the meantime
        await notify_donor(
            conn,
            payment["donor_hash"],
            "payment",
            "Your monthly gift did not go through",
            "We paused it. Start a new monthly gift to use another card."
            if paused
            else f"No money was taken. We will try again in {RETRY_DAYS} days.",
        )
    return "failed"

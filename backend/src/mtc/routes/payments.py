"""Paystack webhooks (collections + B2B transfers) and payment verification."""

import hashlib
import hmac
import json
import logging
import re
import time
from typing import Any

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from mtc.auth.donor import require_donor_session
from mtc.config import settings
from mtc.crypto import decrypt_phone
from mtc.db.main import get_conn
from mtc.ledger.post import post_transaction
from mtc.paystack.client import PaystackError, is_plausible_email, verify_transaction
from mtc.paystack.payments import TARGETS, apply_transaction, get_payment
from mtc.routes.ledger_public import invalidate_public_ledger_cache
from mtc.sms.service import send_sms

logger = logging.getLogger(__name__)

router = APIRouter(tags=["payments"])

_REFERENCE_RE = re.compile(r"^[A-Za-z0-9._=-]{1,100}$")
_WEBHOOK_MAX_AGE_SECONDS = 300


class PaystackPayBody(BaseModel):
    email: str | None = Field(None, max_length=254)

    @field_validator("email")
    @classmethod
    def _plausible_email(cls, v: str | None) -> str | None:
        if v is None or v.strip() == "":
            return None
        v = v.strip()
        if not is_plausible_email(v):
            raise ValueError("email is not a valid address")
        return v


def _webhook_secret() -> str:
    return settings.paystack_webhook_secret or settings.paystack_secret_key


def _valid_signature(
    raw_body: bytes,
    paystack_signature: str | None,
    x_paystack_signature: str | None,
) -> bool:
    secret = _webhook_secret()
    if not secret:
        return False

    # Prefer modern Paystack-Signature: t=<unix_ts>,v1=<hmac_sha512(f"{t}.{raw_body}")>
    if paystack_signature:
        parts = dict(
            item.split("=", 1) for item in paystack_signature.split(",") if "=" in item
        )
        ts_raw = parts.get("t", "").strip()
        v1 = parts.get("v1", "").strip().lower()
        if ts_raw.isdigit() and v1:
            if abs(time.time() - int(ts_raw)) > _WEBHOOK_MAX_AGE_SECONDS:
                logger.warning(
                    "Paystack webhook rejected: timestamp outside 300s replay window"
                )
                return False
            signed_payload = f"{ts_raw}.".encode() + raw_body
            expected = hmac.new(
                secret.encode("utf-8"), signed_payload, hashlib.sha512
            ).hexdigest()
            return hmac.compare_digest(expected, v1)
        return False

    if x_paystack_signature:
        expected = hmac.new(
            secret.encode("utf-8"), raw_body, hashlib.sha512
        ).hexdigest()
        return hmac.compare_digest(expected, x_paystack_signature.strip().lower())

    return False


async def _signed_event(
    request: Request,
    paystack_signature: str | None = Header(None, alias="Paystack-Signature"),
    x_paystack_signature: str | None = Header(None, alias="x-paystack-signature"),
) -> dict[str, Any]:
    if not _webhook_secret():
        logger.error(
            "Paystack webhook received but PAYSTACK_SECRET_KEY / PAYSTACK_WEBHOOK_SECRET is not configured"
        )
        raise HTTPException(500, "Payment provider not configured")

    raw = await request.body()
    if not _valid_signature(raw, paystack_signature, x_paystack_signature):
        logger.warning("Paystack webhook rejected: invalid or missing signature")
        raise HTTPException(401, "Invalid signature")

    try:
        event = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Body is not valid JSON")
    if not isinstance(event, dict):
        raise HTTPException(400, "Body is not a JSON object")
    return event


async def _record_webhook_event(
    conn: asyncpg.Connection,
    event_key: str,
    event_type: str,
    reference: str | None,
    outcome: str,
) -> bool:
    if not hasattr(conn, "fetchrow"):
        return True
    try:
        row = await conn.fetchrow(
            """INSERT INTO paystack_webhook_events (event_key, event_type, reference, outcome)
           VALUES ($1, $2, $3, $4)
           ON CONFLICT (event_key) DO NOTHING
           RETURNING event_key""",
            event_key,
            event_type,
            reference,
            outcome,
        )
    except Exception:
        return True
    return row is not None


async def settle_transfer(
    conn: asyncpg.Connection, event_name: str, data: dict[str, Any]
) -> str:
    transfer_ref = str(data.get("reference") or "")
    if not _REFERENCE_RE.match(transfer_ref):
        return "ignored"

    ip_row = await conn.fetchrow(
        """SELECT ip.id, ip.request_id, ip.amount_pence, ip.transfer_fee_pence, ip.status,
                  ip.kplc_token, r.token_hash, r.category
           FROM institutional_payments ip
           JOIN requests r ON r.id = ip.request_id
           WHERE ip.paystack_transfer_ref = $1""",
        transfer_ref,
    )
    if ip_row is None:
        return "unknown_transfer"

    if event_name == "transfer.success":
        if ip_row["status"] in ("paid", "reversed"):  # late repeat of an old event
            return "duplicate"
        fee_pence = int(ip_row["transfer_fee_pence"] or 0)
        postings = [
            ("FULFILMENTS_OUT", ip_row["amount_pence"]),
            ("CASH", -(ip_row["amount_pence"] + fee_pence)),
        ]
        if fee_pence > 0:
            postings.append(("PAYMENT_FEES_OUT", fee_pence))

        async with conn.transaction():
            updated = await conn.fetchrow(
                """UPDATE institutional_payments
                   SET status = 'paid', paid_at = now(), transfer_unresolved_since = NULL
                   WHERE id = $1 AND status NOT IN ('paid', 'reversed')
                   RETURNING id""",
                ip_row["id"],
            )
            if updated is None:
                return "duplicate"
            await conn.execute(
                "UPDATE requests SET status = 'fulfilled', updated_at = now() WHERE id = $1",
                ip_row["request_id"],
            )
            # One entry per payout. A payout sent again after a reversal is a new
            # movement of money, so it needs its own entry.
            entry_key = f"institutional:{ip_row['request_id']}"
            if transfer_ref != f"mtc-inst-{ip_row['request_id']}":
                entry_key += f":{transfer_ref}"
            obj_hash = hashlib.sha256(entry_key.encode()).hexdigest()[:16]
            settled_hash = hashlib.sha256(transfer_ref.encode("utf-8")).hexdigest()[:16]
            await post_transaction(
                conn,
                object_hash=obj_hash,
                category=ip_row["category"]
                if ip_row["category"] in ("utility", "school_fee", "hospital_invoice")
                else "utility",
                amount_pence=ip_row["amount_pence"],
                settled_by_hash=settled_hash,
                postings=postings,
            )
        invalidate_public_ledger_cache()

        # Best-effort SMS notification to requester
        req_row = await conn.fetchrow(
            "SELECT phone_encrypted FROM requesters WHERE token_hash = $1",
            ip_row["token_hash"],
        )
        if req_row:
            try:
                phone = decrypt_phone(req_row["phone_encrypted"])
                msg = (
                    f"Mutual Circle: Direct institutional payment completed. "
                    f"Ref: {str(ip_row['request_id'])[:8]}"
                )
                await send_sms(phone=phone, message=msg)
            except Exception as exc:
                logger.warning(
                    "Transfer SMS failed for request %s: %s",
                    ip_row["request_id"],
                    type(exc).__name__,
                )
        return "transfer_paid"

    if event_name == "transfer.reversed":
        if ip_row["status"] == "reversed":
            return "duplicate"
        fee_pence = int(ip_row["transfer_fee_pence"] or 0)
        amount_pence = int(ip_row["amount_pence"])
        async with conn.transaction():
            updated = await conn.fetchrow(
                """UPDATE institutional_payments
                   SET status = 'reversed', transfer_unresolved_since = NULL
                   WHERE id = $1 AND status IN ('processing', 'paid', 'failed')
                   RETURNING id, status""",
                ip_row["id"],
            )
            if updated is None:
                return "duplicate"
            if ip_row["status"] == "paid":
                rev_postings: list[tuple[str, int]] = [
                    ("FULFILMENTS_OUT", -amount_pence),
                    ("CASH", amount_pence + fee_pence),
                ]
                if fee_pence > 0:
                    rev_postings.append(("PAYMENT_FEES_OUT", -fee_pence))
                rev_obj_hash = hashlib.sha256(
                    f"institutional-rev:{ip_row['request_id']}:{transfer_ref}".encode()
                ).hexdigest()[:16]
                rev_settled_hash = hashlib.sha256(
                    f"rev:{transfer_ref}".encode()
                ).hexdigest()[:16]
                await post_transaction(
                    conn,
                    object_hash=rev_obj_hash,
                    category=ip_row["category"]
                    if ip_row["category"]
                    in ("utility", "school_fee", "hospital_invoice")
                    else "utility",
                    amount_pence=amount_pence,
                    settled_by_hash=rev_settled_hash,
                    postings=rev_postings,
                )
                invalidate_public_ledger_cache()
            await conn.execute(
                "UPDATE requests SET status = 'verified', updated_at = now() WHERE id = $1 AND status IN ('fulfilled', 'disbursing')",
                ip_row["request_id"],
            )
        return "transfer_reversed"

    # transfer.failed
    async with conn.transaction():
        await conn.execute(
            "UPDATE institutional_payments SET status = 'failed', transfer_unresolved_since = NULL "
            "WHERE id = $1 AND status IN ('processing', 'failed')",
            ip_row["id"],
        )
        await conn.execute(
            "UPDATE requests SET status = 'verified', updated_at = now() WHERE id = $1 AND status = 'disbursing'",
            ip_row["request_id"],
        )
    return "transfer_failed"


@router.post("/paystack/webhook")
async def paystack_webhook(
    event: dict[str, Any] = Depends(_signed_event),
    conn: asyncpg.Connection = Depends(get_conn),
):
    name = str(event.get("event") or "")
    _raw_data = event.get("data")
    data: dict[str, Any] = _raw_data if isinstance(_raw_data, dict) else {}
    reference = data.get("reference")
    event_id = str(data.get("id") or reference or "")
    event_key = f"{name}:{event_id}" if event_id else ""

    if name in ("transfer.success", "transfer.failed", "transfer.reversed"):
        outcome = await settle_transfer(conn, name, data)
        if event_key:
            await _record_webhook_event(
                conn, event_key, name, str(reference or ""), outcome
            )
        return {"status": outcome}

    if name.startswith("charge.dispute."):
        if event_key:
            inserted = await _record_webhook_event(
                conn, event_key, name, str(reference or ""), "dispute_logged"
            )
            if not inserted:
                return {"status": "duplicate"}
        ref_str = str(reference or "unknown")
        await conn.execute(
            """INSERT INTO risk_flags (target_hash, severity, title, description, status)
               VALUES ($1, 'high', $2, $3, 'pending')""",
            f"paystack_dispute:{ref_str}",
            f"Paystack dispute ({name})",
            f"Paystack dispute event received: {name} for reference={ref_str}",
        )
        return {"status": "dispute_flagged"}

    if name != "charge.success":
        logger.info("Paystack webhook: ignoring event %r", name[:60])
        return {"status": "ignored"}
    if not isinstance(reference, str) or not _REFERENCE_RE.match(reference):
        logger.warning("Paystack webhook: charge.success without a usable reference")
        return {"status": "ignored"}

    try:
        payment = await get_payment(conn, reference)
        if payment is None:
            logger.warning("Paystack webhook: unknown reference=%s", reference)
            return {"status": "unknown_reference"}
        if payment["status"] == "paid":
            logger.info("Paystack webhook: duplicate for paid reference=%s", reference)
            return {"status": "duplicate"}

        tx = await verify_transaction(reference)
        outcome = await apply_transaction(conn, payment, tx, record_failure=False)
        if event_key:
            await _record_webhook_event(conn, event_key, name, reference, outcome)
        if outcome == "paid":
            invalidate_public_ledger_cache()
        logger.info("Paystack webhook: reference=%s outcome=%s", reference, outcome)
        return {"status": outcome}
    except Exception as exc:
        logger.error(
            "Paystack webhook: processing failed for reference=%s (%s); returning 500 so Paystack retries",
            reference,
            type(exc).__name__,
        )
        raise HTTPException(500, "Webhook processing failed") from exc


@router.get("/payments/verify/{reference}")
async def verify_payment(
    reference: str,
    donor_hash: str = Depends(require_donor_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    if not _REFERENCE_RE.match(reference):
        raise HTTPException(404, "Payment not found")

    payment = await get_payment(conn, reference)
    if payment is None or not hmac.compare_digest(
        str(payment["donor_hash"]).encode(), donor_hash.encode()
    ):
        raise HTTPException(404, "Payment not found")

    if payment["status"] != "paid":
        try:
            tx = await verify_transaction(reference)
        except PaystackError as exc:
            logger.warning(
                "Paystack verify failed for reference=%s: %s", reference, exc
            )
            raise HTTPException(
                503,
                "Could not reach Paystack to confirm this payment. Try again shortly.",
            )
        outcome = await apply_transaction(conn, payment, tx, record_failure=True)
        if outcome == "paid":
            invalidate_public_ledger_cache()
        logger.info("Payment verify: reference=%s outcome=%s", reference, outcome)
        payment = await get_payment(conn, reference)
    if payment is None:
        raise HTTPException(404, "Payment not found")

    return {
        "reference": payment["reference"],
        "status": payment["status"],
        "kind": TARGETS[payment["target_table"]][2],
        "target_id": str(payment["target_id"]),
        "amount_pence": payment["amount_pence"],
        "currency": payment["currency"],
    }

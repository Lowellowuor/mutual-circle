from uuid import UUID

"""Institutional payments — direct KPLC / school / hospital disbursement.

R.U.T.H 4.3: The Pool pays institutions directly. The requester never
receives cash for bills. This module handles the admin-side flow:

  1. Requester submits a utility bill request (existing route)
  2. Audit approves it (existing route)
  3. Fulfilment staff performs a bank transfer to the institution
  4. Staff records the payment + KPLC token via POST /admin/institutional-payments
  5. System sends the KPLC token to the requester via SMS
  6. Request is marked 'fulfilled'

Payments review #2 (no requester-pays) is enforced here: only fulfilment
staff can trigger a payment. Requesters cannot.
"""
import hashlib
import logging
import uuid
from typing import Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from mtc.audit.log import append_audit
from mtc.auth.deps import require_role
from mtc.config import settings
from mtc.crypto import decrypt_phone
from mtc.db.main import get_conn
from mtc.ledger.append import DuplicateObjectError
from mtc.ledger.post import post_transaction
from mtc.payouts.approval import has_valid_approval
from mtc.paystack.client import (
    PaystackError,
    create_transfer_recipient,
    initiate_transfer,
)
from mtc.paystack.liquidity import (
    estimate_paystack_transfer_fee_pence,
    get_available_liquidity_pence,
)
from mtc.routes.ledger_public import invalidate_public_ledger_cache
from mtc.sms.service import send_sms

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin-institutional"])
require_fulfilment = require_role("fulfilment")


# ─── Schemas ────────────────────────────────────────────────────────────────


class InstitutionBody(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    type: Literal["utility", "school", "hospital"]
    paybill_number: str | None = Field(None, max_length=20)
    account_number: str | None = Field(None, max_length=40)
    bank_code: str = Field("MPESA", max_length=32)
    recipient_type: str = Field("mobile_money", max_length=32)


class ConfirmPaymentBody(BaseModel):
    bank_transaction_ref: str = Field(..., min_length=3, max_length=64)
    kplc_token: str = Field(..., min_length=4, max_length=64)
    institution_id: UUID | None = None


# ─── Institutions (needed before any payments can run) ──────────────────────


@router.post("/institutions")
async def create_institution(
    body: InstitutionBody,
    session: dict = Depends(require_fulfilment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Register an institution (KPLC, school, hospital). One-time setup."""
    recipient_code: str | None = None
    target_acct = body.paybill_number or body.account_number
    if settings.paystack_secret_key and target_acct:
        try:
            rcp = await create_transfer_recipient(
                name=body.name,
                account_number=target_acct,
                bank_code=body.bank_code,
                recipient_type=body.recipient_type,
            )
            recipient_code = rcp["recipient_code"]
        except PaystackError as exc:
            raise HTTPException(
                502, f"Paystack transfer recipient registration failed: {exc}"
            ) from exc

    row = await conn.fetchrow(
        """INSERT INTO institutions (name, type, paybill_number, account_number, paystack_recipient_code)
           VALUES ($1, $2, $3, $4, $5)
           RETURNING id, name, type, paystack_recipient_code, created_at""",
        body.name,
        body.type,
        body.paybill_number,
        body.account_number,
        recipient_code,
    )
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "type": row["type"],
        "paystack_recipient_code": row["paystack_recipient_code"],
        "created_at": row["created_at"].isoformat(),
    }


@router.get("/institutions")
async def list_institutions(
    session: dict = Depends(require_fulfilment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    rows = await conn.fetch(
        "SELECT id, name, type, paybill_number, account_number, active, created_at "
        "FROM institutions ORDER BY created_at ASC"
    )
    return {
        "institutions": [
            {
                "id": str(r["id"]),
                "name": r["name"],
                "type": r["type"],
                "paybill_number": r["paybill_number"],
                "account_number": r["account_number"],
                "active": r["active"],
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ]
    }


# ─── Institutional payment queue ────────────────────────────────────────────


@router.get("/institutional-payments/queue")
async def institutional_queue(
    session: dict = Depends(require_fulfilment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Pending utility requests + in-progress payments + recently completed.

    The admin uses this to know what to pay. Sorted oldest-first for pending.
    """
    pending = await conn.fetch(
        """SELECT r.id, r.amount_pence, r.category, r.hashed_object_id,
                  r.tier, r.status, r.created_at,
                  r.metadata->>'raw_object_id' AS raw_object_id
           FROM requests r
           LEFT JOIN institutional_payments ip ON ip.request_id = r.id
           WHERE r.status IN ('verified', 'pending_check')
             AND r.category = 'utility'
             AND ip.id IS NULL
           ORDER BY r.created_at ASC"""
    )

    in_progress = await conn.fetch(
        """SELECT r.id AS request_id, ip.id AS payment_id, ip.amount_pence,
                  ip.status, ip.bank_transaction_ref, ip.kplc_token,
                  ip.paid_at, ip.created_at
           FROM institutional_payments ip
           JOIN requests r ON r.id = ip.request_id
           WHERE ip.status = 'pending'
           ORDER BY ip.created_at ASC"""
    )

    recent = await conn.fetch(
        """SELECT r.id AS request_id, ip.id AS payment_id, ip.amount_pence,
                  ip.status, ip.bank_transaction_ref, ip.kplc_token,
                  ip.paid_at
           FROM institutional_payments ip
           JOIN requests r ON r.id = ip.request_id
           WHERE ip.status = 'paid'
           ORDER BY ip.paid_at DESC LIMIT 20"""
    )

    return {
        "pending": [
            {
                "request_id": str(p["id"]),
                "amount_pence": p["amount_pence"],
                "amount_kes": p["amount_pence"] // 100,
                "raw_object_id": p["raw_object_id"],
                "tier": p["tier"],
                "status": p["status"],
                "created_at": p["created_at"].isoformat(),
            }
            for p in pending
        ],
        "in_progress": [
            {
                "payment_id": str(p["payment_id"]),
                "request_id": str(p["request_id"]),
                "amount_pence": p["amount_pence"],
                "status": p["status"],
                "bank_transaction_ref": p["bank_transaction_ref"],
                "created_at": p["created_at"].isoformat(),
            }
            for p in in_progress
        ],
        "recent": [
            {
                "payment_id": str(p["payment_id"]),
                "request_id": str(p["request_id"]),
                "amount_pence": p["amount_pence"],
                "bank_transaction_ref": p["bank_transaction_ref"],
                "paid_at": p["paid_at"].isoformat() if p["paid_at"] else None,
            }
            for p in recent
        ],
    }


# ─── Confirm a payment (the core flow) ──────────────────────────────────────


@router.post("/institutional-payments/{request_id}/confirm")
async def confirm_payment(
    request_id: str,
    body: ConfirmPaymentBody,
    session: dict = Depends(require_fulfilment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Admin enters bank ref + KPLC token. System records payment, sends SMS, fulfils request."""
    payment: Any = None
    institution_id = (
        str(body.institution_id) if body.institution_id is not None else None
    )
    if institution_id is None:
        inst = await conn.fetchrow(
            "SELECT id FROM institutions WHERE type = 'utility' AND active = true "
            "ORDER BY created_at ASC LIMIT 1"
        )
        if not inst:
            raise HTTPException(
                409,
                "No utility institution registered. Create one first via "
                "POST /admin/institutions with type='utility'.",
            )
        institution_id = str(inst["id"])

    try:
        async with conn.transaction():
            await conn.execute("SET LOCAL lock_timeout = '2000ms'")
            request = await conn.fetchrow(
                "SELECT id, token_hash, amount_pence, category, status FROM requests WHERE id = $1 FOR UPDATE",
                request_id,
            )
            if not request:
                raise HTTPException(404, "Request not found")
            if request["category"] != "utility":
                raise HTTPException(
                    400,
                    f"Only utility requests can be confirmed via institutional payment "
                    f"(request category is '{request['category']}')",
                )
            if request["status"] not in ("verified", "pending_check"):
                raise HTTPException(
                    409,
                    f"Cannot confirm payment for request in status '{request['status']}'. "
                    f"Only 'verified' or 'pending_check' are payable.",
                )
            existing_pay = await conn.fetchrow(
                "SELECT id, status, paystack_transfer_ref FROM institutional_payments WHERE request_id = $1 FOR UPDATE",
                request_id,
            )
            if existing_pay and existing_pay["status"] in ("processing", "paid"):
                raise HTTPException(
                    409,
                    f"Cannot manually confirm payment while institutional payment is '{existing_pay['status']}'",
                )

            requester = await conn.fetchrow(
                "SELECT phone_encrypted FROM requesters WHERE token_hash = $1",
                request["token_hash"],
            )
            if not requester:
                raise HTTPException(
                    409,
                    "No phone on file for this requester. Cannot deliver KPLC token. "
                    "Requester must initiate via a channel that saves the phone first.",
                )

            try:
                phone = decrypt_phone(requester["phone_encrypted"])
            except Exception as exc:
                logger.error(
                    "Cannot decrypt requester phone for request %s: %r", request_id, exc
                )
                raise HTTPException(500, "Phone decryption failed") from exc

            if not await has_valid_approval(
                conn, request_id, session["staff_id"],
                request["amount_pence"], str(body.institution_id or ""),
            ):
                raise HTTPException(
                    403, "Dual approval required for institutional confirmation"
                )

            payment = await conn.fetchrow(
                """INSERT INTO institutional_payments
                       (request_id, institution_id, amount_pence, status,
                        bank_transaction_ref, kplc_token, paid_at)
                   VALUES ($1, $2, $3, 'paid', $4, $5, now())
                   ON CONFLICT (request_id) DO UPDATE SET
                       status = 'paid',
                       bank_transaction_ref = EXCLUDED.bank_transaction_ref,
                       kplc_token = EXCLUDED.kplc_token,
                       paid_at = now()
                   WHERE institutional_payments.status NOT IN ('processing', 'paid')
                   RETURNING id, paid_at""",
                request_id,
                institution_id,
                request["amount_pence"],
                body.bank_transaction_ref,
                body.kplc_token,
            )
            if not payment:
                raise HTTPException(409, "Payment already in progress or completed")
            await conn.execute(
                "UPDATE requests SET status = 'fulfilled', updated_at = now() WHERE id = $1",
                request_id,
            )
            obj_hash = hashlib.sha256(
                f"institutional:{request_id}".encode()
            ).hexdigest()[:16]
            settled_hash = hashlib.sha256(
                body.bank_transaction_ref.encode("utf-8")
            ).hexdigest()[:16]
            try:
                await post_transaction(
                    conn,
                    object_hash=obj_hash,
                    category="utility",
                    amount_pence=request["amount_pence"],
                    settled_by_hash=settled_hash,
                    postings=[
                        ("FULFILMENTS_OUT", request["amount_pence"]),
                        ("CASH", -request["amount_pence"]),
                    ],
                )
            except DuplicateObjectError as exc:
                raise HTTPException(409, "Payment already settled in ledger") from exc
    except (TimeoutError, asyncpg.exceptions.LockNotAvailableError) as exc:
        raise HTTPException(503, "Payment confirmation busy; retry") from exc
    invalidate_public_ledger_cache()

    # Send SMS (best-effort, outside transaction — never roll back a payment over SMS failure)
    sms_body = (
        f"Mutual Circle: KPLC token for your bill is {body.kplc_token}. "
        f"Load it on your meter. Ref: {request_id[:8]}"
    )
    sms_ok = False
    sms_error = None
    try:
        result = await send_sms(phone=phone, message=sms_body)
        sms_ok = bool(result.get("ok"))
        if not sms_ok:
            sms_error = result.get("error") or "AT rejected"
            logger.warning(
                "KPLC token SMS rejected by AT for request %s: %s",
                request_id,
                sms_error,
            )
    except Exception as exc:
        sms_error = f"{type(exc).__name__}: {exc}"
        logger.error("KPLC token SMS raised for request %s: %r", request_id, exc)

    return {
        "ok": True,
        "payment_id": str(payment.get("id", ""))
        if isinstance(payment, dict)
        else (str(payment["id"]) if payment is not None else ""),
        "request_id": request_id,
        "amount_pence": request["amount_pence"],
        "bank_transaction_ref": body.bank_transaction_ref,
        "sms_delivered": sms_ok,
        "sms_error": sms_error,
    }


@router.get("/institutional-payments/{request_id}")
async def get_payment(
    request_id: str,
    session: dict = Depends(require_fulfilment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await conn.fetchrow(
        """SELECT ip.id, ip.request_id, ip.amount_pence, ip.status,
                  ip.bank_transaction_ref, ip.kplc_token, ip.paid_at, ip.created_at
           FROM institutional_payments ip
           WHERE ip.request_id = $1""",
        request_id,
    )
    if not row:
        raise HTTPException(404, "No payment recorded for this request")
    return {
        "payment_id": str(row["id"]),
        "request_id": str(row["request_id"]),
        "amount_pence": row["amount_pence"],
        "status": row["status"],
        "bank_transaction_ref": row["bank_transaction_ref"],
        "kplc_token": row["kplc_token"],
        "paid_at": row["paid_at"].isoformat() if row["paid_at"] else None,
        "created_at": row["created_at"].isoformat(),
    }


@router.post("/institutional-payments/{request_id}/disburse")
async def disburse_institutional_via_paystack(
    request_id: str,
    institution_id: UUID | None = None,
    session: dict = Depends(require_fulfilment),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Initiate an automated Paystack B2B Transfer to a registered institution (Paybill/Till/Bank)."""
    async with conn.transaction():
        req = await conn.fetchrow(
            "SELECT id, amount_pence, category, status FROM requests WHERE id = $1 FOR UPDATE",
            request_id,
        )
        if not req:
            raise HTTPException(404, "Request not found")
        if req["category"] not in ("utility", "school_fee", "hospital_invoice"):
            raise HTTPException(
                400, f"Unsupported institutional category: {req['category']}"
            )
        if req["status"] not in ("verified", "pending_check"):
            raise HTTPException(
                409, f"Request in status '{req['status']}' is not payable"
            )

        if not await has_valid_approval(
            conn, request_id, session["staff_id"],
            req["amount_pence"], str(institution_id or ""),
        ):
            raise HTTPException(
                403, "Dual approval required for institutional disbursement"
            )

        existing_pay = await conn.fetchrow(
            "SELECT id, status, paystack_transfer_ref FROM institutional_payments WHERE request_id = $1 FOR UPDATE",
            request_id,
        )
        if existing_pay and existing_pay["status"] in ("processing", "paid"):
            raise HTTPException(
                409,
                f"Disbursement already '{existing_pay['status']}' for request '{request_id}'",
            )

        if institution_id:
            inst = await conn.fetchrow(
                "SELECT id, name, paystack_recipient_code FROM institutions WHERE id = $1 AND active = true",
                institution_id,
            )
        else:
            inst_type = (
                "utility"
                if req["category"] == "utility"
                else ("school" if req["category"] == "school_fee" else "hospital")
            )
            inst = await conn.fetchrow(
                "SELECT id, name, paystack_recipient_code FROM institutions WHERE type = $1 AND active = true ORDER BY created_at ASC LIMIT 1",
                inst_type,
            )
        if not inst or not inst["paystack_recipient_code"]:
            raise HTTPException(
                409, "No active institution with a registered Paystack recipient_code"
            )

        fee_pence = estimate_paystack_transfer_fee_pence(req["amount_pence"])
        total_outflow = req["amount_pence"] + fee_pence
        retry_suffix = (
            f"-r{uuid.uuid4().hex[:8]}"
            if existing_pay and existing_pay["status"] in ("failed", "reversed")
            else ""
        )
        transfer_ref = f"mtc-inst-{request_id}{retry_suffix}"

        liq = await get_available_liquidity_pence(conn)
        if liq["available_pence"] < total_outflow:
            raise HTTPException(
                409,
                f"Insufficient uncommitted pool liquidity ({liq['available_pence']} pence available, {total_outflow} required)",
            )

        await conn.execute(
            "UPDATE requests SET status = 'disbursing', updated_at = now() WHERE id = $1",
            request_id,
        )
        await conn.execute(
            """INSERT INTO institutional_payments
                   (request_id, institution_id, amount_pence, transfer_fee_pence, status, paystack_transfer_ref)
               VALUES ($1, $2, $3, $4, 'processing', $5)
               ON CONFLICT (request_id) DO UPDATE SET
                   institution_id = EXCLUDED.institution_id,
                   transfer_fee_pence = EXCLUDED.transfer_fee_pence,
                   status = 'processing',
                   paystack_transfer_ref = EXCLUDED.paystack_transfer_ref""",
            request_id,
            str(inst["id"]),
            req["amount_pence"],
            fee_pence,
            transfer_ref,
        )
        await append_audit(
            conn,
            actor_role=session.get("role") or "fulfilment",
            actor_id=session.get("sub") or session.get("actor_id"),
            action="institutional_disburse_initiated",
            metadata={
                "request_id": request_id,
                "institution_id": str(inst["id"]),
                "amount_pence": req["amount_pence"],
                "transfer_fee_pence": fee_pence,
                "transfer_ref": transfer_ref,
            },
        )

    try:
        tx = await initiate_transfer(
            amount_minor=req["amount_pence"],
            recipient_code=inst["paystack_recipient_code"],
            reference=transfer_ref,
            reason=f"Mutual Circle {req['category']} {request_id[:8]}",
        )
    except (PaystackError, ValueError) as exc:
        async with conn.transaction():
            await conn.execute(
                "UPDATE institutional_payments SET status = 'failed' WHERE request_id = $1 AND status = 'processing'",
                request_id,
            )
            await conn.execute(
                "UPDATE requests SET status = $2, updated_at = now() WHERE id = $1 AND status = 'disbursing'",
                request_id,
                req["status"],
            )
        raise HTTPException(502, f"Paystack transfer initiation failed: {exc}") from exc

    await conn.execute(
        "UPDATE institutional_payments SET paystack_transfer_code = $2 WHERE request_id = $1",
        request_id,
        tx.get("transfer_code"),
    )
    return {
        "ok": True,
        "request_id": request_id,
        "status": "processing",
        "transfer_reference": transfer_ref,
        "transfer_code": tx.get("transfer_code"),
        "amount_pence": req["amount_pence"],
        "estimated_fee_pence": fee_pence,
    }

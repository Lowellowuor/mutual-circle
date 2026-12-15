"""Dispatch + OCR + audit log tests."""

import pytest
import pytest_asyncio

from mtc.admin.dispatch import DispatchConflict, dispatch_pool_request
from mtc.admin.ocr import OcrConflict, complete_ocr
from mtc.audit.log import list_audit
from mtc.db.main import get_pool
from mtc.payouts.approval import ApprovalError
from mtc.requests_.pool import create_pool
from mtc.tokens.hmac import issue_token
from tests.payout_helpers import approved


@pytest_asyncio.fixture
async def clean_conn():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE requests, ledger_entries RESTART IDENTITY CASCADE")
        try:
            yield conn
        finally:
            try:
                await conn.execute(
                    "TRUNCATE requests, ledger_entries RESTART IDENTITY CASCADE"
                )
            except Exception:
                pass


async def _approve(
    conn, request_id: str, staff_id: str = "FULF-08", approver_role: str = "fulfilment"
) -> None:
    await approved(conn, request_id, staff_id, role=approver_role)


async def _force_verified(conn, request_id: str) -> None:
    """Force a request to 'verified' status.

    Tier 2 pool requests now start in 'pending_evidence' (R.U.T.H photo
    evidence flow). Dispatch and voucher tests need a 'verified' request to
    exercise their logic; the photo flow is tested separately in
    test_create_pool_tier_2.
    """
    await conn.execute(
        "UPDATE requests SET status = 'verified' WHERE id = $1", request_id
    )


async def test_dispatch_verified_pool(clean_conn):
    conn = clean_conn
    token = issue_token("+254700111222")
    created = await create_pool(
        conn,
        token_hash=token,
        category="utility",
        hashed_object_id="objhash-dispatch-1",
        amount_pence=350_000,
    )
    await _force_verified(conn, created["id"])
    await _approve(conn, created["id"], "FULF-08")
    result = await dispatch_pool_request(
        conn, request_id=created["id"], staff_id="FULF-08"
    )
    assert result["receipt"].startswith("MPESA-")
    assert result["status"] == "submitted_to_partner"

    req_row = await conn.fetchrow(
        "SELECT hashed_object_id FROM requests WHERE id = $1", created["id"]
    )
    ledger_row = await conn.fetchrow(
        "SELECT object_hash, amount_pence FROM ledger_entries WHERE object_hash = $1",
        req_row["hashed_object_id"],
    )
    assert ledger_row is not None
    assert ledger_row["amount_pence"] == 350_000

    logs = await list_audit(conn)
    assert any(
        "Dispatched" in e["action"] and e["actor_role"] == "fulfilment" for e in logs
    )


async def test_dispatch_pending_check_rejected(clean_conn):
    conn = clean_conn
    token = issue_token("+254700333444")
    created = await create_pool(
        conn,
        token_hash=token,
        category="hospital_invoice",
        hashed_object_id="objhash-dispatch-2",
        amount_pence=1_200_000,
    )
    with pytest.raises(DispatchConflict):
        await dispatch_pool_request(conn, request_id=created["id"], staff_id="FULF-08")


async def test_dispatch_duplicate_object_blocked(clean_conn, monkeypatch):
    from mtc.requests_ import pool as _pool_mod

    async def _noop_fairness(*args, **kwargs):
        return None

    monkeypatch.setattr(_pool_mod, "enforce_bill_fairness", _noop_fairness)
    conn = clean_conn
    token = issue_token("+254700555666")
    a = await create_pool(
        conn,
        token_hash=token,
        category="utility",
        hashed_object_id="objhash-same",
        amount_pence=350_000,
    )
    await _force_verified(conn, a["id"])
    b = await create_pool(
        conn,
        token_hash=issue_token("+254700777888"),
        category="utility",
        hashed_object_id="objhash-same",
        amount_pence=350_000,
    )
    await _force_verified(conn, b["id"])
    await _approve(conn, a["id"], "FULF-08")
    await _approve(conn, b["id"], "FULF-08")
    await dispatch_pool_request(conn, request_id=a["id"], staff_id="FULF-08")
    with pytest.raises(DispatchConflict):
        await dispatch_pool_request(conn, request_id=b["id"], staff_id="FULF-08")


async def test_ocr_completes_pending_to_verified(clean_conn):
    conn = clean_conn
    token = issue_token("+254700999000")
    created = await create_pool(
        conn,
        token_hash=token,
        category="hospital_invoice",
        hashed_object_id="objhash-ocr-1",
        amount_pence=1_200_000,
    )
    assert created["status"] == "pending_check"

    result = await complete_ocr(conn, request_id=created["id"], staff_id="AUDIT-02")
    assert result["status"] == "verified"

    # KES 12,000 is a large payout: a fulfilment approval is not enough.
    with pytest.raises(ApprovalError, match="finance or admin"):
        await _approve(conn, created["id"], "FULF-08")
    with pytest.raises(DispatchConflict, match="dual approval"):
        await dispatch_pool_request(
            conn, request_id=created["id"], staff_id="FULF-08"
        )
    await conn.execute(
        "DELETE FROM payout_approvals WHERE request_id = $1", created["id"]
    )
    await _approve(conn, created["id"], "FULF-08", approver_role="finance")
    dispatch = await dispatch_pool_request(
        conn, request_id=created["id"], staff_id="FULF-08"
    )
    assert dispatch["status"] == "submitted_to_partner"


async def test_ocr_on_non_pending_rejected(clean_conn):
    conn = clean_conn
    token = issue_token("+254700123123")
    created = await create_pool(
        conn,
        token_hash=token,
        category="utility",
        hashed_object_id="objhash-ocr-2",
        amount_pence=350_000,
    )
    with pytest.raises(OcrConflict):
        await complete_ocr(conn, request_id=created["id"], staff_id="AUDIT-02")

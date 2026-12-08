"""Payout approval dual-control workflow tests."""
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.admin.dispatch import DispatchConflict, dispatch_pool_request
from mtc.db.main import get_pool
from mtc.main import app
from mtc.payouts import approval as svc


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def clean_approvals():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE payout_approvals, ledger_postings, ledger_entries, "
            "requests RESTART IDENTITY CASCADE"
        )
    yield


async def _seed_verified_request(conn) -> str:
    rid = str(uuid.uuid4())
    await conn.execute(
        """INSERT INTO requests (id, token_hash, type, category, amount_pence,
                                  tier, hashed_object_id, status)
           VALUES ($1, $2, 'pool', 'utility', 50000, 2, $3, 'verified')""",
        rid, f"tok-{rid[:8]}", f"obj-{rid[:8]}",
    )
    return rid


async def test_dispatch_refused_without_approval(clean_approvals):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rid = await _seed_verified_request(conn)
        with pytest.raises(DispatchConflict, match="dual approval"):
            await dispatch_pool_request(conn, request_id=rid, staff_id="LOADTEST-A")


async def test_self_approval_forbidden(clean_approvals):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rid = await _seed_verified_request(conn)
        await svc.request_approval(conn, request_id=rid, requested_by="LOADTEST-A")
        with pytest.raises(svc.ApprovalError, match="Self-approval"):
            await svc.approve(conn, request_id=rid, approver_staff_id="LOADTEST-A")


async def test_approve_then_dispatch_succeeds(clean_approvals):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rid = await _seed_verified_request(conn)
        await svc.request_approval(conn, request_id=rid, requested_by="LOADTEST-A")
        approved = await svc.approve(conn, request_id=rid, approver_staff_id="LOADTEST-B")
        assert approved["status"] == "approved"
        assert approved["approved_by"] == "LOADTEST-B"

        dispatch = await dispatch_pool_request(conn, request_id=rid, staff_id="LOADTEST-B")
        assert dispatch["status"] == "submitted_to_partner"
        assert dispatch["receipt"].startswith("MPESA-")


async def test_dispatch_by_wrong_staff_rejected(clean_approvals):
    """Approver B approves; staff C tries to dispatch. C should be refused."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rid = await _seed_verified_request(conn)
        await svc.request_approval(conn, request_id=rid, requested_by="LOADTEST-A")
        await svc.approve(conn, request_id=rid, approver_staff_id="LOADTEST-B")
        with pytest.raises(DispatchConflict, match="dual approval"):
            await dispatch_pool_request(conn, request_id=rid, staff_id="LOADTEST-C")


async def test_duplicate_approval_request_refused(clean_approvals):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rid = await _seed_verified_request(conn)
        await svc.request_approval(conn, request_id=rid, requested_by="LOADTEST-A")
        with pytest.raises(svc.ApprovalError, match="already exists"):
            await svc.request_approval(conn, request_id=rid, requested_by="LOADTEST-B")


async def test_reject_blocks_dispatch(clean_approvals):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rid = await _seed_verified_request(conn)
        await svc.request_approval(conn, request_id=rid, requested_by="LOADTEST-A")
        rejected = await svc.reject(
            conn, request_id=rid, rejector_staff_id="LOADTEST-B",
            reason="Suspicious amount",
        )
        assert rejected["status"] == "rejected"
        # Dispatch should still fail (no approved record)
        with pytest.raises(DispatchConflict, match="dual approval"):
            await dispatch_pool_request(conn, request_id=rid, staff_id="LOADTEST-B")


async def test_list_pending(clean_approvals):
    pool = await get_pool()
    async with pool.acquire() as conn:
        r1 = await _seed_verified_request(conn)
        r2 = await _seed_verified_request(conn)
        await svc.request_approval(conn, request_id=r1, requested_by="LOADTEST-A")
        await svc.request_approval(conn, request_id=r2, requested_by="LOADTEST-A")
        pending = await svc.list_pending(conn)
        assert len(pending) == 2
        assert {p["request_id"] for p in pending} == {r1, r2}

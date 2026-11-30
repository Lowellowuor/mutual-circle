"""Double-entry postings tests (Phase 1a + 1b-1 revenue framing)."""
import asyncpg
import pytest
import pytest_asyncio

from mtc.db.main import get_pool
from mtc.ledger.append import DuplicateObjectError
from mtc.ledger.post import post_transaction
from mtc.ledger.reconcile import reconcile


@pytest_asyncio.fixture
async def clean_ledger():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE ledger_postings, ledger_entries RESTART IDENTITY CASCADE"
        )
    yield


async def test_post_transaction_creates_balanced_entries(clean_ledger):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await post_transaction(
            conn,
            object_hash="obj-1",
            category="utility",
            amount_pence=1000,
            settled_by_hash="staff-1",
            postings=[("CASH", 1000), ("DONATIONS_IN", -1000)],
        )
        rows = await conn.fetch(
            "SELECT account_code, amount_pence FROM ledger_postings ORDER BY account_code"
        )
        assert [(r["account_code"], r["amount_pence"]) for r in rows] == [
            ("CASH", 1000),
            ("DONATIONS_IN", -1000),
        ]


async def test_unbalanced_rejected_in_python(clean_ledger):
    pool = await get_pool()
    async with pool.acquire() as conn:
        with pytest.raises(ValueError, match="sum to zero"):
            await post_transaction(
                conn,
                object_hash="obj-2",
                category="utility",
                amount_pence=1000,
                settled_by_hash="staff-1",
                postings=[("CASH", 1000), ("DONATIONS_IN", -999)],
            )


async def test_empty_postings_rejected(clean_ledger):
    pool = await get_pool()
    async with pool.acquire() as conn:
        with pytest.raises(ValueError, match="must not be empty"):
            await post_transaction(
                conn,
                object_hash="obj-empty",
                category="utility",
                amount_pence=1000,
                settled_by_hash="staff-1",
                postings=[],
            )


async def test_unbalanced_rejected_by_db_trigger(clean_ledger):
    """Bypass post_transaction and INSERT directly - the DB must catch it."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        entry = await conn.fetchrow(
            """INSERT INTO ledger_entries
               (object_hash, category, amount_pence, settled_by_hash,
                previous_entry_hash, entry_hash)
               VALUES ('obj-3', 'utility', 1000, 'staff-1', 'GENESIS', 'fake-hash')
               RETURNING id"""
        )
        with pytest.raises(asyncpg.exceptions.CheckViolationError):
            async with conn.transaction():
                await conn.execute(
                    "INSERT INTO ledger_postings (entry_id, account_code, amount_pence) "
                    "VALUES ($1, 'CASH', 1000)",
                    entry["id"],
                )


async def test_reconcile_empty(clean_ledger):
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await reconcile(conn)
        assert result["reconciled"] is True
        assert result["total_pence"] == 0
        assert result["cash_pence"] == 0
        assert result["donations_in_pence"] == 0
        assert result["fulfilments_out_pence"] == 0


async def test_reconcile_after_donation(clean_ledger):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await post_transaction(
            conn,
            object_hash="don-1",
            category="utility",
            amount_pence=1000,
            settled_by_hash="donor-x",
            postings=[("CASH", 1000), ("DONATIONS_IN", -1000)],
        )
        result = await reconcile(conn)
        assert result["reconciled"] is True
        assert result["cash_pence"] == 1000
        assert result["donations_in_pence"] == 1000
        assert result["fulfilments_out_pence"] == 0
        assert result["cash_delta_pence"] == 0


async def test_reconcile_donation_plus_fulfilment(clean_ledger):
    """The core identity: CASH == donations_in - fulfilments_out."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await post_transaction(
            conn,
            object_hash="don-1",
            category="utility",
            amount_pence=1000,
            settled_by_hash="donor-x",
            postings=[("CASH", 1000), ("DONATIONS_IN", -1000)],
        )
        await post_transaction(
            conn,
            object_hash="bill-1",
            category="utility",
            amount_pence=800,
            settled_by_hash="staff-1",
            postings=[("FULFILMENTS_OUT", 800), ("CASH", -800)],
        )
        result = await reconcile(conn)
        assert result["reconciled"] is True
        assert result["cash_pence"] == 200
        assert result["donations_in_pence"] == 1000
        assert result["fulfilments_out_pence"] == 800
        assert result["expected_cash_pence"] == 200
        assert result["cash_delta_pence"] == 0


async def test_duplicate_object_rejected(clean_ledger):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await post_transaction(
            conn, object_hash="dup-1", category="utility",
            amount_pence=500, settled_by_hash="s1",
            postings=[("CASH", 500), ("DONATIONS_IN", -500)],
        )
        with pytest.raises(DuplicateObjectError):
            await post_transaction(
                conn, object_hash="dup-1", category="utility",
                amount_pence=500, settled_by_hash="s1",
                postings=[("CASH", 500), ("DONATIONS_IN", -500)],
            )

# --- Dispatch integration tests (Phase 1b-2a) ---

async def test_dispatch_posts_to_ledger(clean_ledger):
    """Dispatch a pool request - assert reconcile shows the fulfilment."""
    import json
    import uuid

    from mtc.admin.dispatch import dispatch_pool_request

    pool = await get_pool()
    async with pool.acquire() as conn:
        # Seed a request in 'verified' state ready for dispatch
        rid = str(uuid.uuid4())
        await conn.execute(
            """INSERT INTO requests
               (id, token_hash, type, category, amount_pence, tier,
                hashed_object_id, status)
               VALUES ($1, 'tok-dispatch-1', 'pool', 'utility', 80000,
                       2, 'obj-dispatch-1', 'verified')""",
            rid,
        )
        try:
            await dispatch_pool_request(conn, request_id=rid, staff_id="staff-1")
            result = await reconcile(conn)
            assert result["reconciled"] is True
            assert result["fulfilments_out_pence"] == 80000
            assert result["cash_pence"] == -80000
            assert result["cash_delta_pence"] == 0
        finally:
            await conn.execute(
                "DELETE FROM requests WHERE id = $1", rid
            )


async def test_dispatch_duplicate_object_still_rejected(clean_ledger):
    """After switching to post_transaction, duplicate detection still works."""
    import uuid

    from mtc.admin.dispatch import DispatchConflict, dispatch_pool_request

    pool = await get_pool()
    async with pool.acquire() as conn:
        # First dispatch succeeds
        rid1 = str(uuid.uuid4())
        await conn.execute(
            """INSERT INTO requests
               (id, token_hash, type, category, amount_pence, tier,
                hashed_object_id, status)
               VALUES ($1, 'tok-dup-1', 'pool', 'utility', 50000, 2,
                       'obj-dup-1', 'verified')""",
            rid1,
        )
        rid2 = str(uuid.uuid4())
        await conn.execute(
            """INSERT INTO requests
               (id, token_hash, type, category, amount_pence, tier,
                hashed_object_id, status)
               VALUES ($1, 'tok-dup-2', 'pool', 'utility', 50000, 2,
                       'obj-dup-1', 'verified')""",
            rid2,
        )
        try:
            await dispatch_pool_request(conn, request_id=rid1, staff_id="staff-1")
            # Second dispatch with same object_hash must fail
            with pytest.raises(DispatchConflict):
                await dispatch_pool_request(conn, request_id=rid2, staff_id="staff-1")
        finally:
            await conn.execute("DELETE FROM requests WHERE id = ANY($1)", [rid1, rid2])

# --- mark_paid integration (Phase 2.4) ---

async def test_mark_paid_donation_posts_to_ledger(clean_ledger):
    """A successful donation payment must create a balanced journal entry."""
    import uuid

    from mtc.paystack.payments import mark_paid

    pool = await get_pool()
    async with pool.acquire() as conn:
        # Seed a donor_contribution and its paystack_payments row
        contrib_id = str(uuid.uuid4())
        await conn.execute(
            """INSERT INTO donor_contributions
               (id, donor_hash, amount_pence, status)
               VALUES ($1, 'donor-test-p24', 50000, 'pending_payment')""",
            contrib_id,
        )
        reference = f"mc-don-{uuid.uuid4().hex[:12]}"
        await conn.execute(
            """INSERT INTO paystack_payments
               (reference, target_table, target_id, donor_hash,
                amount_pence, currency, status)
               VALUES ($1, 'donor_contributions', $2, 'donor-test-p24',
                       50000, 'KES', 'pending')""",
            reference, contrib_id,
        )
        try:
            payment = await conn.fetchrow(
                "SELECT reference, target_table, target_id, donor_hash, "
                "amount_pence, currency, status "
                "FROM paystack_payments WHERE reference = $1",
                reference,
            )
            tx = {
                "id": 999,
                "status": "success",
                "reference": reference,
                "amount": 50000,
                "currency": "KES",
                "channel": "card",
            }
            marked = await mark_paid(conn, payment, tx)
            assert marked is True

            result = await reconcile(conn)
            assert result["reconciled"] is True
            assert result["donations_in_pence"] == 50000
            assert result["cash_pence"] == 50000
            assert result["fulfilments_out_pence"] == 0
            assert result["cash_delta_pence"] == 0
        finally:
            await conn.execute(
                "DELETE FROM paystack_payments WHERE reference = $1", reference,
            )
            await conn.execute(
                "DELETE FROM donor_contributions WHERE id = $1", contrib_id,
            )

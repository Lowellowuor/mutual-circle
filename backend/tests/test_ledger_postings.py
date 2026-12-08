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
            conn,
            object_hash="dup-1",
            category="utility",
            amount_pence=500,
            settled_by_hash="s1",
            postings=[("CASH", 500), ("DONATIONS_IN", -500)],
        )
        with pytest.raises(DuplicateObjectError):
            await post_transaction(
                conn,
                object_hash="dup-1",
                category="utility",
                amount_pence=500,
                settled_by_hash="s1",
                postings=[("CASH", 500), ("DONATIONS_IN", -500)],
            )


# --- Dispatch integration tests (Phase 1b-2a) ---


async def test_dispatch_posts_to_ledger(clean_ledger):
    """Dispatch a pool request - assert reconcile shows the fulfilment."""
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
            await conn.execute(
                """INSERT INTO payout_approvals (request_id, requested_by, approved_by, approved_at, status)
                   VALUES ($1, 'staff-0', 'staff-1', now(), 'approved')""",
                rid,
            )
            await dispatch_pool_request(conn, request_id=rid, staff_id="staff-1")
            result = await reconcile(conn)
            assert result["reconciled"] is True
            assert result["fulfilments_out_pence"] == 80000
            assert result["cash_pence"] == -80000
            assert result["cash_delta_pence"] == 0
        finally:
            await conn.execute("DELETE FROM requests WHERE id = $1", rid)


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
            await conn.execute(
                """INSERT INTO payout_approvals (request_id, requested_by, approved_by, approved_at, status)
                   VALUES ($1, 'staff-0', 'staff-1', now(), 'approved')""",
                rid1,
            )
            await conn.execute(
                """INSERT INTO payout_approvals (request_id, requested_by, approved_by, approved_at, status)
                   VALUES ($1, 'staff-0', 'staff-1', now(), 'approved')""",
                rid2,
            )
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
            reference,
            contrib_id,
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
                "DELETE FROM paystack_payments WHERE reference = $1",
                reference,
            )
            await conn.execute(
                "DELETE FROM donor_contributions WHERE id = $1",
                contrib_id,
            )


# --- Pledge accounting (Phase 2.5) ---


async def test_pledge_payment_posts_to_ledger(clean_ledger):
    """A paid pledge must post a balanced journal entry AND show up in reconcile."""
    import uuid

    from mtc.paystack.payments import mark_paid

    pool = await get_pool()
    async with pool.acquire() as conn:
        pledge_id = str(uuid.uuid4())
        await conn.execute(
            """INSERT INTO pledges
               (id, donor_hash, type, description, locality,
                max_value_pence, status, payment_status)
               VALUES ($1, 'donor-pledge-p25', 'service_credit',
                       'Test pledge', 'Nairobi', 30000,
                       'awaiting_match', 'unpaid')""",
            pledge_id,
        )
        reference = f"mc-plg-{uuid.uuid4().hex[:12]}"
        await conn.execute(
            """INSERT INTO paystack_payments
               (reference, target_table, target_id, donor_hash,
                amount_pence, currency, status)
               VALUES ($1, 'pledges', $2, 'donor-pledge-p25',
                       30000, 'KES', 'pending')""",
            reference,
            pledge_id,
        )
        try:
            payment = await conn.fetchrow(
                "SELECT reference, target_table, target_id, donor_hash, "
                "amount_pence, currency, status "
                "FROM paystack_payments WHERE reference = $1",
                reference,
            )
            tx = {
                "id": 1001,
                "status": "success",
                "reference": reference,
                "amount": 30000,
                "currency": "KES",
                "channel": "card",
            }
            marked = await mark_paid(conn, payment, tx)
            assert marked is True

            # Pledge payment_status should be 'paid' now (updated by mark_paid)
            pledge_status = await conn.fetchval(
                "SELECT payment_status FROM pledges WHERE id = $1",
                pledge_id,
            )
            assert pledge_status == "paid"

            result = await reconcile(conn)
            assert result["reconciled"] is True
            assert result["donations_in_pence"] == 30000
            assert result["cash_pence"] == 30000
            assert result["fulfilments_out_pence"] == 0
            assert result["pledges_reserved_pence"] == 30000
            assert result["pledges_matched_pence"] == 0
            assert result["cash_delta_pence"] == 0
        finally:
            await conn.execute(
                "DELETE FROM paystack_payments WHERE reference = $1",
                reference,
            )
            await conn.execute("DELETE FROM pledges WHERE id = $1", pledge_id)


async def test_reconcile_pledge_matched(clean_ledger):
    """A paid pledge whose status is 'matched' shows in pledges_matched."""
    import uuid

    pool = await get_pool()
    async with pool.acquire() as conn:
        pledge_id = str(uuid.uuid4())
        # Seed directly in 'matched' state (no need to run match_pledge flow)
        await conn.execute(
            """INSERT INTO pledges
               (id, donor_hash, type, description, locality,
                max_value_pence, status, payment_status)
               VALUES ($1, 'donor-pledge-matched', 'service_credit',
                       'Matched pledge', 'Nairobi', 40000,
                       'matched', 'paid')""",
            pledge_id,
        )
        try:
            result = await reconcile(conn)
            assert result["pledges_reserved_pence"] == 0
            assert result["pledges_matched_pence"] == 40000
        finally:
            await conn.execute("DELETE FROM pledges WHERE id = $1", pledge_id)


async def test_pledge_donation_fulfilment_compose(clean_ledger):
    """Full cycle: donation + pledge + fulfilment reconcile together."""
    import uuid

    from mtc.admin.dispatch import dispatch_pool_request
    from mtc.paystack.payments import mark_paid

    pool = await get_pool()
    async with pool.acquire() as conn:
        # --- Seed donation (paid) ---
        contrib_id = str(uuid.uuid4())
        await conn.execute(
            """INSERT INTO donor_contributions
               (id, donor_hash, amount_pence, status)
               VALUES ($1, 'donor-compose-d', 50000, 'pending_payment')""",
            contrib_id,
        )
        ref_d = f"mc-don-{uuid.uuid4().hex[:12]}"
        await conn.execute(
            """INSERT INTO paystack_payments
               (reference, target_table, target_id, donor_hash,
                amount_pence, currency, status)
               VALUES ($1, 'donor_contributions', $2, 'donor-compose-d',
                       50000, 'KES', 'pending')""",
            ref_d,
            contrib_id,
        )

        # --- Seed pledge (paid) ---
        pledge_id = str(uuid.uuid4())
        await conn.execute(
            """INSERT INTO pledges
               (id, donor_hash, type, description, locality,
                max_value_pence, status, payment_status)
               VALUES ($1, 'donor-compose-p', 'service_credit',
                       'Compose pledge', 'Nairobi', 30000,
                       'awaiting_match', 'unpaid')""",
            pledge_id,
        )
        ref_p = f"mc-plg-{uuid.uuid4().hex[:12]}"
        await conn.execute(
            """INSERT INTO paystack_payments
               (reference, target_table, target_id, donor_hash,
                amount_pence, currency, status)
               VALUES ($1, 'pledges', $2, 'donor-compose-p',
                       30000, 'KES', 'pending')""",
            ref_p,
            pledge_id,
        )

        # --- Seed a verified pool request ready to dispatch ---
        request_id = str(uuid.uuid4())
        await conn.execute(
            """INSERT INTO requests
               (id, token_hash, type, category, amount_pence, tier,
                hashed_object_id, status)
               VALUES ($1, 'tok-compose', 'pool', 'utility', 20000, 2,
                       $2, 'verified')""",
            request_id,
            f"obj-compose-{uuid.uuid4().hex[:8]}",
        )

        try:
            # 1. Mark donation paid
            payment_d = await conn.fetchrow(
                "SELECT reference, target_table, target_id, donor_hash, "
                "amount_pence, currency, status "
                "FROM paystack_payments WHERE reference = $1",
                ref_d,
            )
            tx_d = {
                "id": 2001,
                "status": "success",
                "reference": ref_d,
                "amount": 50000,
                "currency": "KES",
                "channel": "card",
            }
            await mark_paid(conn, payment_d, tx_d)

            # 2. Mark pledge paid
            payment_p = await conn.fetchrow(
                "SELECT reference, target_table, target_id, donor_hash, "
                "amount_pence, currency, status "
                "FROM paystack_payments WHERE reference = $1",
                ref_p,
            )
            tx_p = {
                "id": 2002,
                "status": "success",
                "reference": ref_p,
                "amount": 30000,
                "currency": "KES",
                "channel": "card",
            }
            await mark_paid(conn, payment_p, tx_p)

            # 3. Dispatch the request
            await conn.execute(
                """INSERT INTO payout_approvals (request_id, requested_by, approved_by, approved_at, status)
                   VALUES ($1, 'staff-0', 'staff-1', now(), 'approved')""",
                request_id,
            )
            await dispatch_pool_request(conn, request_id=request_id, staff_id="staff-1")

            result = await reconcile(conn)
            assert result["reconciled"] is True
            assert result["donations_in_pence"] == 80000  # 500 + 300
            assert result["fulfilments_out_pence"] == 20000  # 200
            assert result["cash_pence"] == 60000  # 800 - 200
            assert result["pledges_reserved_pence"] == 30000  # pledge still unmatched
            assert result["pledges_matched_pence"] == 0
            assert result["cash_delta_pence"] == 0
        finally:
            await conn.execute(
                "DELETE FROM paystack_payments WHERE reference = ANY($1)",
                [ref_d, ref_p],
            )
            await conn.execute("DELETE FROM requests WHERE id = $1", request_id)
            await conn.execute(
                "DELETE FROM donor_contributions WHERE id = $1", contrib_id
            )
            await conn.execute("DELETE FROM pledges WHERE id = $1", pledge_id)

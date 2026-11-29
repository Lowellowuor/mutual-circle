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

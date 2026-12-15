"""Phase P5 Transactional Outbox & Worker tests."""

import hashlib
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

from mtc.admin.dispatch import dispatch_pool_request
from mtc.db.main import get_pool
from mtc.notifications.service import notify
from mtc.outbox.store import enqueue_outbox
from mtc.tokens.hmac import issue_token
from mtc.workers.failures import failures
from mtc.workers.outbox_worker import process_outbox_batch, run_maintenance_jobs


@pytest.fixture(autouse=True)
def _no_earlier_failures():
    failures._reported.clear()


@pytest_asyncio.fixture
async def clean_p5():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE outbox, job_runs, notifications, requests, ledger_entries, "
            "partner_nonces, pin_lockouts, staff_sessions RESTART IDENTITY CASCADE"
        )
    yield


@pytest.mark.asyncio
async def test_dispatch_enqueues_outbox_atomically_and_idempotently(clean_p5):
    pool = await get_pool()
    async with pool.acquire() as conn:
        tok = issue_token("+254700555111")
        obj_hash = hashlib.sha256(b"utility:12345678").hexdigest()
        req_id = await conn.fetchval(
            """INSERT INTO requests (token_hash, type, category, hashed_object_id, amount_pence, tier, status)
               VALUES ($1, 'pool', 'utility', $2, 150000, 2, 'verified')
               RETURNING id""",
            tok,
            obj_hash,
        )

        # Seed dual approval so dispatch_pool_request accepts it
        await conn.execute(
            """INSERT INTO payout_approvals
               (request_id, requested_by, approved_by, approved_at, status)
               VALUES ($1, 'LOADTEST-REQ', 'FULF-08', now(), 'approved')""",
            req_id,
        )

        res = await dispatch_pool_request(
            conn, request_id=str(req_id), staff_id="FULF-08"
        )
        assert res["status"] == "submitted_to_partner"

        # Duplicate enqueue with same idempotency_key is ignored
        dup_id = await enqueue_outbox(
            conn,
            idempotency_key=f"pool_dispatched:{req_id}",
            topic="pool_dispatched",
            payload={"request_id": str(req_id), "receipt": res["receipt"]},
        )
        assert dup_id is None

        outbox_count = await conn.fetchval("SELECT count(*) FROM outbox")
        assert outbox_count == 1

        summary = await process_outbox_batch(conn)
        assert summary == {"claimed": 1, "delivered": 1, "retried": 0, "dead_letter": 0}

        # Second pass claims nothing (idempotent)
        summary2 = await process_outbox_batch(conn)
        assert summary2["claimed"] == 0


@pytest.mark.asyncio
async def test_worker_recovers_from_transient_sms_failure(clean_p5):
    """Phase E: notify() enqueues, worker dispatches via SmsAdapter -> send_sms.

    The failure path moved: notify() can no longer fail on SMS delivery, because
    it doesn't attempt delivery. All retries live in the worker. This test proves
    the worker retries a transient provider failure and eventually delivers.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        tok = issue_token("+254700555333")

        # notify() enqueues an sms_delivery row without attempting delivery
        await notify(
            conn, tok, None, "swap_submitted",
            {"location": "Kibera Hub", "pin": "4321"},
            phone="+254700555333", channels=["sms"],
        )

        notif = await conn.fetchrow(
            "SELECT id, status FROM notifications WHERE token_hash = $1", tok
        )
        assert notif is not None
        assert notif["status"] != "sent"

        pending = await conn.fetchval(
            "SELECT count(*) FROM outbox WHERE status = 'pending' AND topic = 'sms_delivery'"
        )
        assert pending == 1

        # Worker pass 1: AT is down -> retried
        with patch(
            "mtc.channel.sms.send_sms",
            new=AsyncMock(side_effect=RuntimeError("AT timeout")),
        ):
            s1 = await process_outbox_batch(conn)
            assert s1["retried"] == 1
            assert s1["delivered"] == 0

        # Make due immediately for the retry
        await conn.execute(
            "UPDATE outbox SET next_attempt_at = now() - interval '1 second'"
        )

        # Worker pass 2: AT is up -> delivered
        mock_send = AsyncMock(return_value={"ok": True, "message_id": "ATX-999"})
        with patch("mtc.channel.sms.send_sms", new=mock_send):
            s2 = await process_outbox_batch(conn)
            assert s2["delivered"] == 1
            assert mock_send.await_count == 1

            # Re-running worker does not re-send
            s3 = await process_outbox_batch(conn)
            assert s3["claimed"] == 0
            assert mock_send.await_count == 1

        updated_status = await conn.fetchval(
            "SELECT status FROM notifications WHERE id = $1", notif["id"]
        )
        assert updated_status == "sent"


@pytest.mark.asyncio
async def test_outbox_exponential_backoff_and_dead_letter(clean_p5, caplog):
    pool = await get_pool()
    async with pool.acquire() as conn:
        oid = await enqueue_outbox(
            conn,
            idempotency_key="test:dead-letter-1",
            topic="failing_topic",
            payload={"x": 1},
            max_attempts=2,
        )
        assert oid is not None

        async def always_fail(_conn, _payload):
            raise RuntimeError("downstream 503 for +254712000001")

        handlers = {"failing_topic": always_fail}

        # Attempt 1 -> retried with future next_attempt_at
        s1 = await process_outbox_batch(conn, handlers=handlers)
        assert s1 == {"claimed": 1, "delivered": 0, "retried": 1, "dead_letter": 0}
        row1 = await conn.fetchrow(
            "SELECT status, attempts, next_attempt_at > now() AS in_future FROM outbox WHERE id = $1",
            oid,
        )
        assert row1["status"] == "pending"
        assert row1["attempts"] == 1
        assert row1["in_future"] is True
        assert "Worker job" not in caplog.text  # it will try again

        # Make due immediately for attempt 2 -> reaches max_attempts=2 -> dead_letter
        await conn.execute(
            "UPDATE outbox SET next_attempt_at = now() - interval '1 second' WHERE id = $1",
            oid,
        )
        s2 = await process_outbox_batch(conn, handlers=handlers)
        assert s2 == {"claimed": 1, "delivered": 0, "retried": 0, "dead_letter": 1}
        row2 = await conn.fetchrow(
            "SELECT status, attempts, last_error FROM outbox WHERE id = $1", oid
        )
        assert row2["status"] == "dead_letter"
        assert row2["attempts"] == 2
        assert "downstream 503" in row2["last_error"]
        [log] = [r for r in caplog.records if "Worker job failed" in r.message]
        assert log.levelname == "ERROR"  # so Sentry gets it
        assert "failing_topic" in log.message
        assert "254712000001" not in caplog.text


@pytest.mark.asyncio
async def test_an_sms_outage_is_one_report_not_one_per_message(clean_p5, caplog):
    pool = await get_pool()
    async with pool.acquire() as conn:

        async def send(*names: str) -> None:
            for name in names:
                await enqueue_outbox(
                    conn,
                    idempotency_key=f"test:outage-{name}",
                    topic="sms",
                    payload={"works": name.startswith("ok")},
                    max_attempts=1,
                )

            async def handler(_conn, payload):
                if not payload["works"]:
                    raise RuntimeError("provider is down")

            await process_outbox_batch(conn, handlers={"sms": handler})

        def reports() -> int:
            return sum(r.levelname == "ERROR" for r in caplog.records)

        await send("a", "b", "c")
        await send("d")
        assert reports() == 1
        assert "still failing: sending sms (RuntimeError), 3 times since" in caplog.text
        await send("ok-1", "e")  # some get through, some do not: not over yet
        assert reports() == 1
        await send("ok-2")
        await send("f")
        assert reports() == 2
        assert await conn.fetchval(
            "SELECT COUNT(*) FROM outbox WHERE status = 'dead_letter'"
        ) == 6


@pytest.mark.asyncio
async def test_maintenance_jobs_purge_expired_and_record_job_run(clean_p5):
    pool = await get_pool()
    now = datetime.now(UTC)
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO partner_nonces (partner_id, nonce, seen_at, expires_at)
               VALUES ('P1', 'expired-nonce', $1, $2), ('P1', 'active-nonce', $1, $3)""",
            now,
            now - timedelta(minutes=1),
            now + timedelta(minutes=5),
        )
        await conn.execute(
            """INSERT INTO pin_lockouts (scope_key, failed_attempts, locked_until)
               VALUES ('expired-lock', 3, $1), ('active-lock', 3, $2)""",
            now - timedelta(minutes=1),
            now + timedelta(minutes=10),
        )

        res = await run_maintenance_jobs(conn)
        assert res["status"] == "success"
        assert res["deleted_nonces"] == 1
        assert res["deleted_lockouts"] == 1

        remaining_nonces = await conn.fetchval("SELECT count(*) FROM partner_nonces")
        remaining_locks = await conn.fetchval("SELECT count(*) FROM pin_lockouts")
        assert remaining_nonces == 1
        assert remaining_locks == 1

        job_row = await conn.fetchrow(
            "SELECT job_name, status, processed_count FROM job_runs WHERE id = $1",
            res["job_run_id"],
        )
        assert job_row["job_name"] == "security_housekeeping"
        assert job_row["status"] == "success"
        # The maintenance job also purges expired staff_sessions and stale evidence
    # files. Other tests in the suite may leave such rows behind, so the
    # absolute count is not deterministic across the full run. What must be
    # true is that the reported count equals the sum of its parts.
    assert job_row["processed_count"] == (
        res["deleted_nonces"]
        + res["deleted_lockouts"]
        + res["deleted_sessions"]
        + res["purged_evidence_files"]
    )

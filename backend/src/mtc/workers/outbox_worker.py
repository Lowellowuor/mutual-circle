"""Idempotent transactional outbox worker and scheduled maintenance runner."""

import json
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import asyncpg

from mtc.channel.registry_default import get_default_registry
from mtc.config import settings
from mtc.outbox.dispatcher import dispatch_outbox_row
from mtc.workers.failures import failures

logger = logging.getLogger(__name__)

HandlerFn = Callable[[asyncpg.Connection, dict[str, Any]], Awaitable[None]]


async def _already_delivered(
    conn: asyncpg.Connection, payload: dict[str, Any]
) -> bool:
    notification_id = payload.get("notification_id")
    if notification_id is None:
        return False
    already = await conn.fetchval(
        "SELECT status = 'sent' FROM notifications WHERE id = $1",
        str(notification_id),
    )
    return bool(already)


async def _mark_notification_sent(
    conn: asyncpg.Connection, payload: dict[str, Any]
) -> None:
    notification_id = payload.get("notification_id")
    if notification_id is None:
        return
    await conn.execute(
        "UPDATE notifications SET status = 'sent', sent_at = now() WHERE id = $1",
        str(notification_id),
    )


async def _dispatch_and_mark(
    conn: asyncpg.Connection, topic: str, payload: dict[str, Any]
) -> None:
    if await _already_delivered(conn, payload):
        return
    result = await dispatch_outbox_row(
        payload, topic=topic, registry=get_default_registry()
    )
    if not result.ok:
        raise RuntimeError(f"Channel rejected ({topic}): {result.error}")
    await _mark_notification_sent(conn, payload)


async def _handle_sms_delivery(
    conn: asyncpg.Connection, payload: dict[str, Any]
) -> None:
    await _dispatch_and_mark(conn, "sms_delivery", payload)


async def _handle_whatsapp_send(
    conn: asyncpg.Connection, payload: dict[str, Any]
) -> None:
    await _dispatch_and_mark(conn, "whatsapp_send", payload)


async def _handle_pool_dispatched(
    conn: asyncpg.Connection, payload: dict[str, Any]
) -> None:
    request_id = payload.get("request_id")
    receipt = payload.get("receipt")
    if not request_id or not receipt:
        raise ValueError("pool_dispatched payload requires request_id and receipt")
    logger.info(
        "Outbox acknowledged pool dispatch request=%s receipt=%s", request_id, receipt
    )


DEFAULT_HANDLERS: dict[str, HandlerFn] = {
    "sms_delivery": _handle_sms_delivery,
    "whatsapp_send": _handle_whatsapp_send,
    "pool_dispatched": _handle_pool_dispatched,
}


def _given_up(outbox_id: int, topic: str, error: str, attempts: int) -> None:
    # Not the error text: it can repeat the phone number. It is in last_error.
    failures.failed(
        f"sending {topic}",
        error,
        detail=f"Gave up after {attempts} attempts, outbox id {outbox_id}. "
        "See last_error in the outbox table.",
    )


def _backoff_seconds(attempts: int) -> int:
    # Exponential backoff: 30s, 60s, 120s, 240s, capped at 3600s
    return min(30 * (2 ** max(attempts - 1, 0)), 3600)


async def process_outbox_batch(
    conn: asyncpg.Connection,
    *,
    limit: int = 50,
    handlers: dict[str, HandlerFn] | None = None,
) -> dict[str, int]:
    """Claim due pending outbox rows with SKIP LOCKED and execute idempotently."""
    active_handlers = handlers if handlers is not None else DEFAULT_HANDLERS

    async with conn.transaction():
        rows = await conn.fetch(
            """SELECT id, idempotency_key, topic, payload, attempts, max_attempts
               FROM outbox
               WHERE status = 'pending' AND next_attempt_at <= now()
               ORDER BY next_attempt_at ASC, id ASC
               LIMIT $1
               FOR UPDATE SKIP LOCKED""",
            limit,
        )
        if not rows:
            return {"claimed": 0, "delivered": 0, "retried": 0, "dead_letter": 0}

        ids = [r["id"] for r in rows]
        await conn.execute(
            "UPDATE outbox SET status = 'processing' WHERE id = ANY($1::bigint[])",
            ids,
        )

    delivered = 0
    retried = 0
    dead_letter = 0
    sent_topics: set[str] = set()
    failed_topics: set[str] = set()

    for row in rows:
        oid = row["id"]
        topic = row["topic"]
        raw_payload = row["payload"]
        payload = (
            json.loads(raw_payload)
            if isinstance(raw_payload, str)
            else dict(raw_payload)
        )
        next_attempt = int(row["attempts"]) + 1
        max_attempts = int(row["max_attempts"])

        handler = active_handlers.get(topic)
        if handler is None:
            await conn.execute(
                """UPDATE outbox
                   SET status = 'dead_letter', attempts = $2,
                       last_error = $3
                   WHERE id = $1""",
                oid,
                next_attempt,
                f"No handler registered for topic {topic!r}",
            )
            _given_up(oid, topic, "NoHandler", next_attempt)
            failed_topics.add(topic)
            dead_letter += 1
            continue

        try:
            await handler(conn, payload)
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"[:500]
            failed_topics.add(topic)
            if next_attempt >= max_attempts:
                await conn.execute(
                    """UPDATE outbox
                       SET status = 'dead_letter', attempts = $2, last_error = $3
                       WHERE id = $1""",
                    oid,
                    next_attempt,
                    err_msg,
                )
                _given_up(oid, topic, type(exc).__name__, next_attempt)
                dead_letter += 1
            else:
                delay = _backoff_seconds(next_attempt)
                await conn.execute(
                    """UPDATE outbox
                       SET status = 'pending',
                           attempts = $2,
                           last_error = $3,
                           next_attempt_at = now() + make_interval(secs => $4)
                       WHERE id = $1""",
                    oid,
                    next_attempt,
                    err_msg,
                    float(delay),
                )
                retried += 1
        else:
            await conn.execute(
                """UPDATE outbox
                   SET status = 'delivered',
                       attempts = $2,
                       last_error = NULL,
                       delivered_at = now()
                   WHERE id = $1""",
                oid,
                next_attempt,
            )
            delivered += 1
            sent_topics.add(topic)

    # A topic works again when messages went out and none of them failed.
    for topic in sent_topics - failed_topics:
        failures.worked(f"sending {topic}")

    return {
        "claimed": len(rows),
        "delivered": delivered,
        "retried": retried,
        "dead_letter": dead_letter,
    }


async def run_maintenance_jobs(conn: asyncpg.Connection) -> dict[str, Any]:
    """Run scheduled housekeeping (expired nonces + expired PIN lockouts) with job_runs telemetry."""
    run_id = await conn.fetchval(
        """INSERT INTO job_runs (job_name, status)
           VALUES ('security_housekeeping', 'running')
           RETURNING id"""
    )
    try:
        nonces_res = await conn.execute(
            "DELETE FROM partner_nonces WHERE expires_at <= now()"
        )
        lockouts_res = await conn.execute(
            "DELETE FROM pin_lockouts WHERE locked_until IS NOT NULL AND locked_until <= now()"
        )
        sessions_res = await conn.execute(
            "DELETE FROM staff_sessions WHERE expires_at <= now() - interval '30 days'"
        )
        # Sessions and codes that can no longer be used.
        await conn.execute("DELETE FROM requester_sessions WHERE expires_at <= now()")
        await conn.execute(
            """DELETE FROM requester_phone_changes
               WHERE expires_at <= now()
                 AND window_started_at <= now() - interval '1 hour'"""
        )
        code_limits_res = await conn.execute(
            "DELETE FROM phone_code_limits WHERE updated_at <= now() - interval '1 day'"
        )
        for table in ("token_otp_challenges", "donor_otp_challenges"):
            await conn.execute(f"DELETE FROM {table} WHERE expires_at <= now()")
        deleted_nonces = int(nonces_res.split()[-1])
        deleted_lockouts = int(lockouts_res.split()[-1])
        deleted_sessions = int(sessions_res.split()[-1])
        deleted_code_limits = int(code_limits_res.split()[-1])

        purged_evidence_files = 0
        evidence_dir = Path(settings.evidence_storage_dir)
        if evidence_dir.exists():
            cutoff = time.time() - (settings.evidence_retention_days * 86400)
            for item in evidence_dir.iterdir():
                if item.is_file() and item.stat().st_mtime < cutoff:
                    item.unlink(missing_ok=True)
                    purged_evidence_files += 1

        total_cleaned = (
            deleted_nonces
            + deleted_lockouts
            + deleted_sessions
            + deleted_code_limits
            + purged_evidence_files
        )

        await conn.execute(
            """UPDATE job_runs
               SET status = 'success',
                   processed_count = $2,
                   finished_at = now()
               WHERE id = $1""",
            run_id,
            total_cleaned,
        )
        return {
            "job_run_id": run_id,
            "status": "success",
            "deleted_nonces": deleted_nonces,
            "deleted_lockouts": deleted_lockouts,
            "deleted_sessions": deleted_sessions,
            "deleted_code_limits": deleted_code_limits,
            "purged_evidence_files": purged_evidence_files,
        }
    except Exception as exc:
        await conn.execute(
            """UPDATE job_runs
               SET status = 'failed',
                   error_summary = $2,
                   finished_at = now()
               WHERE id = $1""",
            run_id,
            str(exc)[:500],
        )
        raise

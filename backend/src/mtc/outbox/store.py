"""Transactional outbox enqueue helpers.

Callers pass the active `asyncpg.Connection` (inside their existing DB
transaction) so outbox insertion commits or rolls back atomically with
the primary state change.
"""

import json
from typing import Any

import asyncpg


async def enqueue_outbox(
    conn: asyncpg.Connection,
    *,
    idempotency_key: str,
    topic: str,
    payload: dict[str, Any],
    max_attempts: int = 5,
) -> int | None:
    """Insert an outbox event idempotently. Returns outbox row id or None if duplicate."""
    return await conn.fetchval(
        """INSERT INTO outbox (idempotency_key, topic, payload, max_attempts)
           VALUES ($1, $2, $3::jsonb, $4)
           ON CONFLICT (idempotency_key) DO NOTHING
           RETURNING id""",
        idempotency_key,
        topic,
        json.dumps(payload),
        max_attempts,
    )

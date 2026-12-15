"""Personal data that an ODPC erasure removes besides the request rows.

routes/privacy.py owns the flow and the in-flight rule; this module holds the
rows and files that hang off a requester's account.
"""

import logging

import asyncpg
from fastapi import HTTPException

from mtc.db.rls import system_rls_scope
from mtc.storage.backends import get_backend
from mtc.storage.evidence import _EVIDENCE_DIR

logger = logging.getLogger(__name__)


async def lock_for_erasure(
    conn: asyncpg.Connection, token_hash: str, in_flight: tuple[str, ...]
) -> None:
    """Repeat the in-flight check with the rows locked, inside the transaction.

    Otherwise staff could verify a request between the first check and the erasure.
    """
    async with system_rls_scope(conn):
        rows = await conn.fetch(
            "SELECT status FROM requests WHERE token_hash = $1 FOR UPDATE", token_hash
        )
    if any(r["status"] in in_flight for r in rows):
        raise HTTPException(
            409,
            "Cannot erase subject records while a verified or dispatched request is in flight",
        )


async def erase_personal_rows(
    conn: asyncpg.Connection, token_hash: str
) -> list[tuple[str | None, str | None]]:
    """Delete the account's rows. Call inside the erasure transaction, before the
    requests lose their owner. Returns the bill photos to delete after commit."""
    async with system_rls_scope(conn):
        photos = await conn.fetch(
            """SELECT evidence_photo_path, evidence_storage_key FROM requests
               WHERE token_hash = $1
                 AND (evidence_photo_path IS NOT NULL OR evidence_storage_key IS NOT NULL)""",
            token_hash,
        )
        phone_hash = await conn.fetchval(
            "SELECT phone_hash FROM requesters WHERE token_hash = $1", token_hash
        )
        await conn.execute(
            """DELETE FROM pickup_pins WHERE request_id IN
                   (SELECT id FROM requests WHERE token_hash = $1)""",
            token_hash,
        )
        await conn.execute(
            """UPDATE requests
               SET evidence_photo_path = NULL, evidence_storage_key = NULL,
                   metadata = metadata - 'institution' - 'decline_reason'
               WHERE token_hash = $1""",
            token_hash,
        )
        await conn.execute(
            "UPDATE vouchers SET token_hash = 'REDACTED' WHERE token_hash = $1",
            token_hash,
        )
        # Messages not sent yet still carry the phone number in clear text,
        # and sent ones keep it until the row goes.
        await conn.execute(
            "DELETE FROM outbox WHERE payload->>'token_hash' = $1", token_hash
        )
        for table in (
            "requester_profiles",
            "requester_phone_changes",
            "requester_sessions",
            "intake_surveys",
            "sms_sessions",
            "requesters",
        ):
            await conn.execute(
                f"DELETE FROM {table} WHERE token_hash = $1", token_hash
            )
        if phone_hash:
            await conn.execute(
                "DELETE FROM token_otp_challenges WHERE phone_hash = $1", phone_hash
            )
    return [(r["evidence_photo_path"], r["evidence_storage_key"]) for r in photos]


def erase_photos(photos: list[tuple[str | None, str | None]]) -> None:
    """Delete bill photos once the erasure has committed. Failures are logged."""
    for path, key in photos:
        try:
            if path:
                (_EVIDENCE_DIR / path).unlink(missing_ok=True)
            if key:
                get_backend().delete(key)
        except Exception as exc:
            logger.error("Erasure: a bill photo was not deleted: %s", type(exc).__name__)

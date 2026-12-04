"""Double-entry posting: one ledger_entry + N balanced postings.

Use this instead of ``append_entry`` when the event has an accounting
impact that should be reconciled (donations, fulfilments). The entry
itself still lives in ``ledger_entries`` and is hashed onto the chain
by ``append_entry``; the postings live in ``ledger_postings`` and are
enforced to sum to zero by a deferred constraint trigger.
"""

import asyncpg

from mtc.ledger.append import append_entry


async def post_transaction(
    conn: asyncpg.Connection,
    *,
    object_hash: str,
    category: str,
    amount_pence: int,
    settled_by_hash: str,
    postings: list[tuple[str, int]],
) -> dict:
    """Create one ledger_entry AND its balanced postings, atomically.

    ``postings`` is a list of ``(account_code, signed_amount)`` tuples.
    Positive = debit, negative = credit. Must sum to zero.

    Raises:
        ValueError: postings empty, sum != 0, or unknown account code.
        DuplicateObjectError: object_hash already in the ledger.
    """
    if not postings:
        raise ValueError("postings must not be empty")
    total = sum(amt for _, amt in postings)
    if total != 0:
        raise ValueError(f"postings must sum to zero, got {total}")

    async with conn.transaction():
        entry = await append_entry(
            conn,
            object_hash=object_hash,
            category=category,
            amount_pence=amount_pence,
            settled_by_hash=settled_by_hash,
        )
        for code, amt in postings:
            await conn.execute(
                """INSERT INTO ledger_postings (entry_id, account_code, amount_pence)
                   VALUES ($1, $2, $3)""",
                entry["entry_id"],
                code,
                amt,
            )
    return entry

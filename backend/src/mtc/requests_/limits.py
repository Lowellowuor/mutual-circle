"""What a requester can still ask for today.

These are the rules the server really enforces (see rate_limit/counter.py,
swap.py and pool.py), so the app never promises something a request would refuse.
"""

import asyncpg

from mtc.db.rls import requester_rls_scope
from mtc.rate_limit.counter import MAX_REQUESTS_PER_DAY, MAX_VALUE_PENCE_PER_DAY

BILL_CATEGORIES = ("utility", "school_fee", "hospital_invoice")
MIN_BILL_PENCE = 100


async def get_limits(conn: asyncpg.Connection, token_hash: str) -> list[dict]:
    used = await conn.fetchrow(
        """SELECT request_count, total_value_pence FROM rate_counters
           WHERE token_hash = $1 AND day = CURRENT_DATE""",
        token_hash,
    )
    requests_left = max(0, MAX_REQUESTS_PER_DAY - (used["request_count"] if used else 0))
    value_left = max(
        0, MAX_VALUE_PENCE_PER_DAY - (used["total_value_pence"] if used else 0)
    )
    async with requester_rls_scope(conn, token_hash):
        recent_bundle = await conn.fetchval(
            """SELECT 1 FROM requests
               WHERE token_hash = $1 AND type = 'swap'
                 AND status NOT IN ('withdrawn', 'rejected')
                 AND created_at >= now() - interval '7 days' LIMIT 1""",
            token_hash,
        )
    bills_left = requests_left if value_left >= MIN_BILL_PENCE else 0
    food = {
        "category": "swap_bundle",
        "min_pence": 0,
        "max_pence": 0,
        "frequency": "once a week",
        "remaining": 0 if recent_bundle or not requests_left else 1,
    }
    bills = [
        {
            "category": category,
            "min_pence": MIN_BILL_PENCE,
            # With nothing left today, show the normal limit and "0 left".
            "max_pence": value_left if bills_left else MAX_VALUE_PENCE_PER_DAY,
            "frequency": "each bill once a month",
            "remaining": bills_left,
        }
        for category in BILL_CATEGORIES
    ]
    return [food, *bills]

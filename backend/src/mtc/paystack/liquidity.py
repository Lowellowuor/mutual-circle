"""Liquidity reservation & Paystack Kenya B2B fee calculation."""

import asyncpg

from mtc.config import settings


def estimate_paystack_transfer_fee_pence(amount_pence: int) -> int:
    """Estimate Paystack Kenya B2B Paybill/Till transfer fee in minor units (cents)."""
    kes = amount_pence / 100.0
    if kes <= 500:
        return 2000  # KES 20
    if kes <= 5000:
        return 4000  # KES 40
    if kes <= 50000:
        return 8000  # KES 80
    return 15000  # KES 150


async def get_available_liquidity_pence(conn: asyncpg.Connection) -> dict[str, int]:
    """Compute uncommitted pool cash after active vouchers, in-flight transfers, and reserve floor."""
    cash_pence = int(
        await conn.fetchval(
            "SELECT COALESCE(SUM(amount_pence), 0)::bigint FROM ledger_postings WHERE account_code = 'CASH'"
        )
        or 0
    )
    committed_vouchers_pence = int(
        await conn.fetchval(
            "SELECT COALESCE(SUM(max_value_pence), 0)::bigint FROM vouchers WHERE status = 'active' AND expires_at > now()"
        )
        or 0
    )
    in_flight_transfers_pence = int(
        await conn.fetchval(
            "SELECT COALESCE(SUM(amount_pence + transfer_fee_pence), 0)::bigint FROM institutional_payments WHERE status = 'processing'"
        )
        or 0
    )
    reserve_pence = int(settings.min_pool_reserve_pence or 0)
    available_pence = (
        cash_pence
        - committed_vouchers_pence
        - in_flight_transfers_pence
        - reserve_pence
    )
    return {
        "cash_pence": cash_pence,
        "committed_vouchers_pence": committed_vouchers_pence,
        "in_flight_transfers_pence": in_flight_transfers_pence,
        "reserve_pence": reserve_pence,
        "available_pence": available_pence,
    }

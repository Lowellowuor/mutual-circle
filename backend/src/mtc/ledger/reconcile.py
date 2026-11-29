"""Reconcile the double-entry ledger.

Asserts the fundamental accounting identity:
  SUM(amount_pence) across ALL ledger_postings == 0

And returns per-account balances for the admin report. An empty
ledger is reconciled (total == 0, all balances zero) - correct
until Phase 1b wires donations and fulfilments to post_transaction.
"""
import asyncpg


async def reconcile(conn: asyncpg.Connection) -> dict:
    rows = await conn.fetch(
        """SELECT account_code, SUM(amount_pence)::bigint AS balance
           FROM ledger_postings
           GROUP BY account_code
           ORDER BY account_code"""
    )
    balances = {r["account_code"]: int(r["balance"]) for r in rows}

    all_accounts = await conn.fetch("SELECT code FROM ledger_accounts ORDER BY code")
    for r in all_accounts:
        balances.setdefault(r["code"], 0)

    total = sum(balances.values())
    return {
        "reconciled": total == 0,
        "total_pence": total,
        "balances_pence": balances,
        "cash_pence": balances.get("CASH", 0),
        "donor_funds_pence": balances.get("DONOR_FUNDS", 0),
        "fulfilments_pence": balances.get("FULFILMENTS", 0),
        "obligation_pence": -balances.get("DONOR_FUNDS", 0),
    }

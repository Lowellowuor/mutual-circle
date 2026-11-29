"""Reconcile the double-entry ledger.

Identity: SUM(amount_pence) across ALL ledger_postings == 0
Derived:  CASH == donations_in - fulfilments_out

An empty ledger is reconciled (all zeros) until Phase 1b wires the
money paths. Any drift is a loud failure, not a silent discrepancy.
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
    for r in await conn.fetch("SELECT code FROM ledger_accounts ORDER BY code"):
        balances.setdefault(r["code"], 0)

    total = sum(balances.values())
    cash = balances.get("CASH", 0)
    donations_in = -balances.get("DONATIONS_IN", 0)
    fulfilments_out = balances.get("FULFILMENTS_OUT", 0)

    return {
        "reconciled": total == 0,
        "total_pence": total,
        "balances_pence": balances,
        "cash_pence": cash,
        "donations_in_pence": donations_in,
        "fulfilments_out_pence": fulfilments_out,
        "expected_cash_pence": donations_in - fulfilments_out,
        "cash_delta_pence": cash - (donations_in - fulfilments_out),
    }

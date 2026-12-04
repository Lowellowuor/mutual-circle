"""Daily Paystack balance reconciliation worker.

Compares live Paystack GET /balance against PostgreSQL CASH ledger postings
and raises a high-severity audit_flag if any drift is detected.
"""

import asyncio
import logging

from mtc.config import settings
from mtc.db.main import close_pool, get_pool
from mtc.ledger.reconcile import reconcile
from mtc.paystack.client import get_balance

logger = logging.getLogger("mtc.reconcile_paystack")


async def run_reconciliation() -> dict:
    pool = await get_pool()
    try:
        async with pool.acquire() as conn:
            db_rec = await reconcile(conn)
            db_cash_pence = int(db_rec.get("cash_pence", 0))

            if not settings.paystack_secret_key:
                logger.warning(
                    "PAYSTACK_SECRET_KEY not set; skipping remote Paystack /balance check"
                )
                return {
                    "ok": True,
                    "db_reconciled": db_rec["reconciled"],
                    "db_cash_pence": db_cash_pence,
                    "remote_checked": False,
                }

            balances = await get_balance()
            target_ccy = settings.paystack_currency.upper()
            remote_pence = sum(
                int(b.get("balance") or 0)
                for b in balances
                if str(b.get("currency") or "").upper() == target_ccy
            )
            drift_pence = remote_pence - db_cash_pence
            if drift_pence != 0:
                flag_target = f"paystack_balance:{target_ccy}"
                existing_flag = await conn.fetchval(
                    """SELECT 1 FROM risk_flags
                       WHERE target_hash = $1 AND status = 'pending'
                       LIMIT 1""",
                    flag_target,
                )
                if not existing_flag:
                    await conn.execute(
                        """INSERT INTO risk_flags (target_hash, severity, title, description, status)
                           VALUES ($1, 'high', $2, $3, 'pending')""",
                        flag_target,
                        f"Paystack {target_ccy} balance drift",
                        f"Paystack balance drift detected: remote={remote_pence} vs db_cash={db_cash_pence} (drift={drift_pence} pence)",
                    )
            return {
                "ok": drift_pence == 0 and db_rec["reconciled"],
                "db_reconciled": db_rec["reconciled"],
                "db_cash_pence": db_cash_pence,
                "remote_pence": remote_pence,
                "drift_pence": drift_pence,
                "remote_checked": True,
            }
    finally:
        await close_pool()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(asyncio.run(run_reconciliation()))

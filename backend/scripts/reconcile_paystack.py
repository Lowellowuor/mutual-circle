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
            db_cash_pence = int(db_rec["by_account"].get("CASH", 0))

            if not settings.paystack_secret_key:
                logger.warning("PAYSTACK_SECRET_KEY not set; skipping remote Paystack /balance check")
                return {"ok": True, "db_reconciled": db_rec["reconciled"], "db_cash_pence": db_cash_pence, "remote_checked": False}

            balances = await get_balance()
            target_ccy = settings.paystack_currency.upper()
            remote_pence = sum(
                int(b.get("balance") or 0)
                for b in balances
                if str(b.get("currency") or "").upper() == target_ccy
            )
            drift_pence = remote_pence - db_cash_pence
            if drift_pence != 0:
                await conn.execute(
                    """INSERT INTO audit_flags (target_type, target_id, reason, severity)
                       VALUES ('paystack_balance', $1, $2, 'high')""",
                    target_ccy,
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

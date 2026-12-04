"""Background outbox + scheduler runner.

Usage:
  python scripts/run_worker.py --once   # drain due outbox + run maintenance once
  python scripts/run_worker.py          # continuous loop (for always-on container host)
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from mtc.db.main import close_pool, get_pool
from mtc.workers.outbox_worker import process_outbox_batch, run_maintenance_jobs

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mtc.worker")


async def run_cycle() -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        batch = await process_outbox_batch(conn)
        maint = await run_maintenance_jobs(conn)
    return {"outbox": batch, "maintenance": maint}


async def main(once: bool, interval: float) -> None:
    try:
        while True:
            summary = await run_cycle()
            logger.info("Worker cycle complete: %s", summary)
            if once:
                break
            await asyncio.sleep(interval)
    finally:
        await close_pool()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--once", action="store_true", help="Run a single worker cycle and exit"
    )
    parser.add_argument(
        "--interval", type=float, default=5.0, help="Polling interval in seconds"
    )
    args = parser.parse_args()
    asyncio.run(main(once=args.once, interval=args.interval))

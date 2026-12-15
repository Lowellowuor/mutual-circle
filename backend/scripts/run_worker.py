"""Background outbox + scheduler runner.

Usage:
  python scripts/run_worker.py --once   # drain due outbox + run maintenance once
  python scripts/run_worker.py          # continuous loop (for always-on container host)
"""

import argparse
import asyncio
import logging
import sys
from collections.abc import Awaitable
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from mtc.db.main import close_pool, get_pool
from mtc.observability.sentry import start_if_configured
from mtc.paystack.monthly import run_monthly_giving
from mtc.requests_.pickups import release_expired_pickups
from mtc.workers.failures import failures
from mtc.workers.outbox_worker import process_outbox_batch, run_maintenance_jobs

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mtc.worker")


async def run_cycle() -> dict:
    """Run every job once. ``failed`` in the summary names the jobs that failed."""
    failed: list[str] = []

    async def run(job: str, work: Awaitable) -> object:
        """One job failing must not stop the others, or the next cycle."""
        try:
            result = await work
        except Exception as exc:
            failures.failed(job, type(exc).__name__, exc=exc)
            failed.append(job)
            return None
        failures.worked(job)
        return result

    pool = await get_pool()
    async with pool.acquire() as conn:
        return {
            "outbox": await run("message delivery", process_outbox_batch(conn)),
            "maintenance": await run("maintenance", run_maintenance_jobs(conn)),
            "expired_pickups": await run("pickup expiry", release_expired_pickups(conn)),
            "monthly_giving": await run("monthly giving", run_monthly_giving(conn)),
            "failed": failed,
        }


async def main(once: bool, interval: float) -> None:
    """Run cycles for ever. With ``once``, run one and exit with 1 if it failed."""
    try:
        while True:
            try:
                summary = await run_cycle()
            except Exception as exc:  # the jobs catch their own errors
                failures.failed("database connection", type(exc).__name__, exc=exc)
                summary = {"failed": ["database connection"]}
            else:
                failures.worked("database connection")
                logger.info("Worker cycle complete: %s", summary)
            if once:
                if summary["failed"]:
                    raise SystemExit(1)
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
    start_if_configured(logger)
    asyncio.run(main(once=args.once, interval=args.interval))

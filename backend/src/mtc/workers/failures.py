"""Worker failures: reported once an hour, not once every few seconds.

ERROR logs go to Sentry (mtc.observability.sentry); WARNING logs stay here. So
the first failure of a job is an ERROR with its traceback, and the same job
failing with the same type of error is then a one-line WARNING for an hour.
When the job has worked again, its next failure is reported straight away.

Kept in memory: a restarted worker starts afresh.
"""

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime

logger = logging.getLogger(__name__)

REPORT_EVERY_SECONDS = 3600


@dataclass
class _Reported:
    at: float
    clock: str
    since: int = 0


class FailureReports:
    def __init__(self) -> None:
        self._reported: dict[tuple[str, str], _Reported] = {}

    def failed(
        self,
        job: str,
        error: str,
        *,
        detail: str = "",
        exc: BaseException | None = None,
    ) -> None:
        """Record a failure. ``error`` is its type; ``detail`` must hold no personal data."""
        now = time.monotonic()
        last = self._reported.get((job, error))
        if last and now - last.at < REPORT_EVERY_SECONDS:
            last.since += 1
            logger.warning(
                "Worker job still failing: %s (%s), %s times since %s UTC",
                job,
                error,
                last.since,
                last.clock,
            )
            return
        if last:
            again = f"Still failing, {last.since} times since {last.clock} UTC."
            detail = f"{detail} {again}".strip()
        logger.error("Worker job failed: %s (%s) %s", job, error, detail, exc_info=exc)
        self._reported[job, error] = _Reported(
            at=now, clock=datetime.now(UTC).strftime("%H:%M")
        )

    def worked(self, job: str) -> None:
        """Forget the job's failures, so a new one is reported straight away."""
        failures = [key for key in self._reported if key[0] == job]
        for key in failures:
            del self._reported[key]
        if failures:
            logger.info("Worker job works again: %s", job)


failures = FailureReports()

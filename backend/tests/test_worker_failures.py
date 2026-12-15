"""The worker reports the same failure to Sentry once an hour, not every cycle."""

import importlib.util
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import sentry_sdk

from mtc.observability.sentry import start_sentry
from mtc.workers import failures as failures_module
from mtc.workers.failures import failures
from tests.test_sentry import DSN, _Kept

_spec = importlib.util.spec_from_file_location(
    "run_worker", Path(__file__).resolve().parents[1] / "scripts" / "run_worker.py"
)
worker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(worker)

JOBS = {
    "process_outbox_batch": "message delivery",
    "run_maintenance_jobs": "maintenance",
    "release_expired_pickups": "pickup expiry",
    "run_monthly_giving": "monthly giving",
}


class World:
    """The worker's jobs, database and clock, all under the test's control."""

    def __init__(self):
        self.now = 1000.0
        self.errors: dict[str, Exception] = {}
        self.ran: list[str] = []

    @asynccontextmanager
    async def acquire(self):
        yield None

    async def get_pool(self):
        if error := self.errors.get("database connection"):
            raise error
        return self

    def job(self, name):
        async def run(_conn):
            self.ran.append(name)
            if error := self.errors.get(name):
                # A new one each time, as in real life: Sentry drops repeats
                # of the same object by itself.
                raise type(error)(*error.args)

        return run


@pytest.fixture
def world(monkeypatch):
    w = World()
    failures._reported.clear()
    monkeypatch.setattr(failures_module.time, "monotonic", lambda: w.now)
    monkeypatch.setattr(worker, "get_pool", w.get_pool)
    for function, name in JOBS.items():
        monkeypatch.setattr(worker, function, w.job(name))
    yield w
    failures._reported.clear()


@pytest.fixture
def sentry():
    """What would be sent to Sentry: (job, error type) of each report."""
    kept = _Kept()
    start_sentry(DSN, "test", transport=kept)
    yield kept
    sentry_sdk.init()


def _texts(sentry) -> list[str]:
    return [e["logentry"]["formatted"] for e in sentry.events]


async def test_the_same_failure_is_reported_once_an_hour(world, sentry, caplog):
    world.errors["monthly giving"] = ValueError("bad +254712000001")
    for _ in range(719):  # just under an hour of 5-second cycles
        await worker.run_cycle()
        world.now += 5
    assert len(sentry.events) == 1
    assert "monthly giving (ValueError)" in _texts(sentry)[0]
    assert sentry.events[0]["exception"]["values"][0]["type"] == "ValueError"
    last = caplog.records[-1]
    assert last.levelname == "WARNING"
    assert "still failing: monthly giving (ValueError), 718 times since" in last.message
    assert last.exc_info is None and "\n" not in last.message

    world.now += 5
    await worker.run_cycle()
    assert len(sentry.events) == 2
    assert "Still failing, 718 times since" in _texts(sentry)[1]


async def test_failing_again_after_a_recovery_is_reported_at_once(world, sentry, caplog):
    caplog.set_level(logging.INFO, logger="mtc.workers.failures")
    world.errors["maintenance"] = ValueError()
    await worker.run_cycle()
    await worker.run_cycle()
    assert len(sentry.events) == 1
    world.errors.clear()
    await worker.run_cycle()
    assert "Worker job works again: maintenance" in caplog.text
    world.errors["maintenance"] = ValueError()
    await worker.run_cycle()
    assert len(sentry.events) == 2


async def test_another_job_or_another_error_is_its_own_report(world, sentry):
    world.errors["maintenance"] = ValueError()
    await worker.run_cycle()
    world.errors["pickup expiry"] = ValueError()
    await worker.run_cycle()
    world.errors["maintenance"] = KeyError()
    await worker.run_cycle()
    world.errors["maintenance"] = ValueError()  # back to the first: not new
    await worker.run_cycle()
    assert len(sentry.events) == 3


@pytest.mark.parametrize("name", JOBS.values())
async def test_one_failing_job_does_not_stop_the_others(world, name):
    world.errors[name] = ValueError()
    summary = await worker.run_cycle()
    assert world.ran == list(JOBS.values())
    assert summary["failed"] == [name]


async def test_a_lost_database_is_one_report_and_the_worker_carries_on(
    world, sentry, monkeypatch
):
    world.errors["database connection"] = ConnectionRefusedError()
    cycles = 0

    class Stop(BaseException):
        pass

    async def sleep(_seconds):
        nonlocal cycles
        cycles += 1
        if cycles == 10:
            world.errors.clear()
        if cycles == 11:
            raise Stop

    monkeypatch.setattr(worker.asyncio, "sleep", sleep)
    monkeypatch.setattr(worker, "close_pool", _nothing)
    with pytest.raises(Stop):
        await worker.main(once=False, interval=5)
    assert len(sentry.events) == 1
    assert "database connection (ConnectionRefusedError)" in _texts(sentry)[0]
    assert world.ran == list(JOBS.values())  # it ran as soon as the database was back


async def _nothing():
    pass


@pytest.mark.parametrize("name", ["database connection", "maintenance"])
async def test_once_exits_with_an_error_when_something_failed(world, monkeypatch, name):
    monkeypatch.setattr(worker, "close_pool", _nothing)
    await worker.main(once=True, interval=5)
    world.errors[name] = ValueError()
    with pytest.raises(SystemExit) as stopped:
        await worker.main(once=True, interval=5)
    assert stopped.value.code == 1

"""Limits on SMS sign-in codes for each phone number, for requesters and donors.

Each call comes from its own IP address unless a test says otherwise, so these
limits are shown to hold whatever the IP. Only the SMS provider is replaced.
"""

import itertools
import json
import logging
import re
from datetime import timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.auth import phone_codes
from mtc.auth.phone_codes import DONOR, REQUESTER
from mtc.config import settings
from mtc.crypto import hash_phone
from mtc.db.main import get_pool
from mtc.main import app
from mtc.workers.outbox_worker import run_maintenance_jobs

PHONE, OTHER = "+254712555001", "+254712555002"
SPELLINGS = ("0712555001", PHONE, "+254 712 555 001", "254712555001", "0712-555-001", "712555001 ")
SIGN_INS = {REQUESTER: "/tokens/otp", DONOR: "/donor-auth/otp"}

both = pytest.mark.parametrize("sign_in", SIGN_INS, ids=lambda s: s.name)


class World:
    """The two endpoints, the texts sent, and a clock that can be moved on."""

    def __init__(self, conn):
        self.conn = conn
        self.texts: list[tuple[str, str]] = []
        self.sms_ok = True
        self._ips = (f"10.9.{n // 250}.{n % 250 + 1}" for n in itertools.count())

    async def fake_sms(self, *, phone, message):
        self.texts.append((phone, message))
        return {"ok": self.sms_ok, "error": None if self.sms_ok else "Rejected"}

    async def post(self, path, body, ip=None):
        transport = ASGITransport(app=app, client=(ip or next(self._ips), 1234))
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(path, json=body)

    async def ask(self, sign_in, phone=PHONE, ip=None):
        return await self.post(f"{SIGN_INS[sign_in]}/request", {"phone": phone}, ip)

    async def enter(self, sign_in, code, phone=PHONE, ip=None):
        return await self.post(f"{SIGN_INS[sign_in]}/verify", {"phone": phone, "code": code}, ip)

    def code(self):
        return re.search(r"\d{6}", self.texts[-1][1])[0]

    def wrong(self):
        return "111111" if not self.texts or self.code() != "111111" else "222222"

    async def later(self, **time):
        """As if everything so far had happened this much earlier."""
        by = timedelta(**time)
        await self.conn.execute(
            """UPDATE phone_code_limits SET
                 sent_at = ARRAY(SELECT t - $1::interval FROM unnest(sent_at) t),
                 wrong_at = ARRAY(SELECT t - $1::interval FROM unnest(wrong_at) t),
                 locked_until = locked_until - $1::interval,
                 updated_at = updated_at - $1::interval""",
            by,
        )
        for s in SIGN_INS:
            await self.conn.execute(
                f"UPDATE {s.table} SET expires_at = expires_at - $1::interval", by
            )

    async def lockouts(self):
        rows = await self.conn.fetch(
            "SELECT actor_role, actor_id, action, target_hash, metadata FROM audit_log"
            " WHERE action LIKE 'Locked SMS sign-in%' AND metadata->>'phone_ref' = $1"
            " AND created_at > $2",
            hash_phone(PHONE)[:12],
            self.started,
        )
        return [dict(r) for r in rows]


async def _clean(conn):
    hashes = [hash_phone(PHONE), hash_phone(OTHER)]
    for table in (
        "phone_code_limits", "token_otp_challenges", "donor_otp_challenges",
        "donor_sessions", "donor_profiles", "requesters",
    ):  # fmt: skip
        await conn.execute(f"DELETE FROM {table} WHERE phone_hash = ANY($1::text[])", hashes)
    await conn.execute("DELETE FROM rate_counters WHERE token_hash LIKE 'IP:10.9.%'")


@pytest_asyncio.fixture
async def world(monkeypatch):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await _clean(conn)
        w = World(conn)
        w.started = await conn.fetchval("SELECT clock_timestamp()")
        monkeypatch.setattr(settings, "at_api_key", "test-key")
        monkeypatch.setattr(phone_codes, "send_sms", w.fake_sms)
        yield w
        await _clean(conn)


@both
async def test_cooldown_between_codes(world, sign_in):
    assert (await world.ask(sign_in)).status_code == 200
    r = await world.ask(sign_in)
    assert r.status_code == 429
    assert "wait" in r.json()["reason"].lower()
    assert 0 < int(r.headers["Retry-After"]) <= sign_in.cooldown.total_seconds() + 1
    assert len(world.texts) == 1

    await world.later(seconds=sign_in.cooldown.total_seconds())
    assert (await world.ask(sign_in)).status_code == 200


@both
async def test_five_codes_an_hour_and_ten_a_day(world, sign_in):
    for _ in range(5):
        assert (await world.ask(sign_in)).status_code == 200
        await world.later(minutes=2)
    r = await world.ask(sign_in)
    assert r.status_code == 429
    assert "hour" in r.json()["reason"]
    # The oldest was sent 10 minutes ago, so there is room again in 50.
    assert 49 * 60 < int(r.headers["Retry-After"]) <= 50 * 60 + 1

    for _ in range(5):
        await world.later(minutes=61)
        assert (await world.ask(sign_in)).status_code == 200
    await world.later(minutes=61)
    r = await world.ask(sign_in)
    assert r.status_code == 429
    assert "tomorrow" in r.json()["reason"]
    assert len(world.texts) == 10

    await world.later(hours=24)
    assert (await world.ask(sign_in)).status_code == 200


@both
async def test_using_or_losing_a_code_does_not_reset_the_count(world, sign_in):
    """The hourly count used to sit on the code itself, and went when it did."""
    for n in range(5):
        assert (await world.ask(sign_in)).status_code == 200
        if n % 2:
            assert (await world.enter(sign_in, world.code())).status_code == 200
            await world.later(minutes=2)
        else:
            await world.later(minutes=6)
            assert (await world.enter(sign_in, world.code())).status_code == 401
    assert (await world.ask(sign_in)).status_code == 429


@both
async def test_however_it_is_typed_it_is_one_phone(world, sign_in):
    for typed in SPELLINGS[:5]:
        assert (await world.ask(sign_in, typed)).status_code == 200
        await world.later(minutes=2)
    assert (await world.ask(sign_in, SPELLINGS[5])).status_code == 429
    assert {to for to, _ in world.texts} == {PHONE}

    for typed in SPELLINGS[:4]:
        assert (await world.enter(sign_in, world.wrong(), typed)).status_code == 401
    assert (await world.enter(sign_in, world.wrong(), SPELLINGS[4])).status_code == 429


@both
@pytest.mark.parametrize("phone", ["+1 202 555 0100", "+25407125550011", "00712555001", "07125550011"])
async def test_a_number_that_is_not_kenyan_is_refused(world, sign_in, phone):
    assert (await world.ask(sign_in, phone)).status_code == 422
    assert (await world.enter(sign_in, "111111", phone)).status_code == 422
    assert world.texts == []


async def test_both_sign_ins_share_the_limits(world):
    for sign_in in (REQUESTER, DONOR, REQUESTER, DONOR, REQUESTER):
        assert (await world.ask(sign_in)).status_code == 200
        assert (await world.ask(DONOR)).status_code == 429
        await world.later(minutes=2)
    assert (await world.ask(DONOR)).status_code == 429

    for sign_in in (REQUESTER, DONOR, REQUESTER, DONOR):
        assert (await world.enter(sign_in, world.wrong())).status_code == 401
    assert (await world.enter(REQUESTER, world.wrong())).status_code == 429
    assert (await world.enter(DONOR, world.wrong())).status_code == 429


@both
async def test_lockout_whatever_the_ip(world, sign_in):
    await world.ask(sign_in)
    right, wrong = world.code(), world.wrong()
    for _ in range(4):
        assert (await world.enter(sign_in, wrong)).status_code == 401
    r = await world.enter(sign_in, wrong)
    assert r.status_code == 429
    assert 14 * 60 < int(r.headers["Retry-After"]) <= 15 * 60 + 1

    # Not even the right code, nor a new one, until it is over.
    assert (await world.enter(sign_in, right)).status_code == 429
    await world.later(minutes=2)
    assert (await world.ask(sign_in)).status_code == 429
    assert (await world.ask(sign_in, OTHER)).status_code == 200

    await world.later(minutes=14)
    assert (await world.enter(sign_in, right)).status_code == 401
    assert (await world.ask(sign_in)).status_code == 200
    assert (await world.enter(sign_in, world.code())).status_code == 200


@both
async def test_asking_for_a_new_code_does_not_give_more_tries(world, sign_in):
    """Every new code used to come with five fresh guesses."""
    for _ in range(4):
        await world.ask(sign_in)
        assert (await world.enter(sign_in, world.wrong())).status_code == 401
        await world.later(minutes=2)
    await world.ask(sign_in)
    assert (await world.enter(sign_in, world.wrong())).status_code == 429


@both
async def test_the_right_code_clears_earlier_mistakes(world, sign_in):
    for _ in range(2):
        await world.ask(sign_in)
        for _ in range(4):
            assert (await world.enter(sign_in, world.wrong())).status_code == 401
        assert (await world.enter(sign_in, world.code())).status_code == 200
        await world.later(minutes=2)
    assert await world.lockouts() == []


@both
async def test_old_mistakes_are_forgotten(world, sign_in):
    for _ in range(4):
        await world.enter(sign_in, "111111")
    await world.later(minutes=61)
    assert (await world.enter(sign_in, "111111")).status_code == 401


@both
async def test_a_code_works_once(world, sign_in):
    await world.ask(sign_in)
    code = world.code()
    assert (await world.enter(sign_in, code)).status_code == 200
    assert (await world.enter(sign_in, code)).status_code == 401


@both
async def test_replies_do_not_say_whether_a_number_is_registered(world, sign_in):
    """Every step, for a number that has an account and one that never did."""
    await world.ask(sign_in)
    assert (await world.enter(sign_in, world.code())).status_code == 200
    await world.conn.execute(
        "DELETE FROM phone_code_limits WHERE phone_hash = $1", hash_phone(PHONE)
    )

    async def everything(phone):
        replies = [await world.enter(sign_in, "111111", phone)]  # no code was asked for
        replies.append(await world.ask(sign_in, phone))
        replies.append(await world.ask(sign_in, phone))  # too soon
        replies += [await world.enter(sign_in, world.wrong(), phone) for _ in range(5)]
        await world.later(seconds=90)
        replies.append(await world.ask(sign_in, phone))  # locked
        return [(r.status_code, r.json(), sorted(r.headers)) for r in replies]

    registered, unknown = await everything(PHONE), await everything(OTHER)
    assert registered == unknown
    assert [status for status, *_ in registered] == [401, 200, 429, 401, 401, 401, 429, 429, 429]


@both
async def test_a_wrong_an_expired_and_a_missing_code_look_the_same(world, sign_in):
    missing = await world.enter(sign_in, "111111")
    await world.ask(sign_in)
    wrong = await world.enter(sign_in, world.wrong())
    await world.later(minutes=6)
    expired = await world.enter(sign_in, world.code())
    assert missing.json() == wrong.json() == expired.json()
    assert missing.status_code == wrong.status_code == expired.status_code == 401


@both
async def test_a_lockout_is_audited_without_the_number(world, sign_in, caplog):
    with caplog.at_level(logging.DEBUG):
        await world.ask(sign_in, "0712555001")
        for _ in range(7):  # the last two are refused, and add nothing
            await world.enter(sign_in, world.wrong(), "0712555001")

    (entry,) = await world.lockouts()
    assert (entry["actor_role"], entry["actor_id"]) == ("system", None)
    assert json.loads(entry["metadata"]) == {
        "phone_ref": hash_phone(PHONE)[:12],
        "sign_in": sign_in.name,
        "locked_minutes": 15,
    }
    for text in (json.dumps(entry, default=str), caplog.text):
        assert "712555001" not in re.sub(r"[ -]", "", text)
        assert world.code() not in text


@both
async def test_tries_at_the_same_moment_are_all_counted(world, sign_in):
    import asyncio

    asked = await asyncio.gather(*(world.ask(sign_in) for _ in range(4)))
    assert sorted(r.status_code for r in asked) == [200, 429, 429, 429]
    tried = await asyncio.gather(*(world.enter(sign_in, world.wrong()) for _ in range(8)))
    assert sorted(r.status_code for r in tried) == [401] * 4 + [429] * 4
    assert len(await world.lockouts()) == 1


@both
async def test_a_text_that_fails_still_counts(world, sign_in):
    world.sms_ok = False
    assert (await world.ask(sign_in)).status_code == 502
    assert (await world.ask(sign_in)).status_code == 429


@both
async def test_the_ip_limits_still_apply(world, sign_in):
    """Many phones from one address. The requester check had no such limit."""
    ip = "10.9.200.1"
    for endpoint, limit in (("otp_request", 20), ("otp_verify", 30)):
        await world.conn.execute(
            "INSERT INTO rate_counters (token_hash, day, request_count, total_value_pence)"
            " VALUES ($1, CURRENT_DATE, $2, 0)",
            f"IP:{ip}:{endpoint}",
            limit,
        )
    assert (await world.ask(sign_in, ip=ip)).status_code == 429
    assert (await world.enter(sign_in, "111111", ip=ip)).status_code == 429
    assert (await world.ask(sign_in)).status_code == 200


async def test_the_worker_forgets_phones_after_a_day(world):
    await world.ask(REQUESTER)
    await world.ask(DONOR, OTHER)
    await world.later(hours=23)
    await run_maintenance_jobs(world.conn)
    count = "SELECT count(*) FROM phone_code_limits WHERE phone_hash = ANY($1::text[])"
    hashes = [hash_phone(PHONE), hash_phone(OTHER)]
    assert await world.conn.fetchval(count, hashes) == 2
    await world.later(hours=2)
    await run_maintenance_jobs(world.conn)
    assert await world.conn.fetchval(count, hashes) == 0
    for s in SIGN_INS:
        left = f"SELECT count(*) FROM {s.table} WHERE phone_hash = ANY($1::text[])"
        assert await world.conn.fetchval(left, hashes) == 0

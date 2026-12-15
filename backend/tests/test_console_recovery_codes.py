"""Recovery codes: shown once, stored as hashes, used once, replaced on demand."""

import json
import time

import pytest

from mtc.auth.totp import generate_totp_code
from tests.console_helpers import (
    PASSWORD,
    browser,
    client,
    conn,
    make_person,
    sign_in,
)

__all__ = ["client", "conn"]  # pytest fixtures


def _code(person, steps: int = 0) -> str:
    return generate_totp_code(person.secret, timestamp=time.time() + 30 * steps)


async def _codes_for(conn, client, person) -> list[str]:
    """Sign in and make a set, as someone would from My account."""
    await sign_in(conn, client, person)
    await conn.execute("UPDATE staff_accounts SET totp_last_used_step = NULL")
    r = await client.post(
        "/console/me/recovery-codes",
        json={"password": PASSWORD, "totp_code": _code(person)},
    )
    assert r.status_code == 200, r.text
    return r.json()["recovery_codes"]


async def _login_with(client, person, code, password=PASSWORD):
    return await client.post(
        "/console/auth/login",
        json={"identifier": person.email, "password": password, "recovery_code": code},
    )


async def test_accepting_an_invite_gives_ten_codes_stored_as_hashes(conn, client):
    await sign_in(conn, client, await make_person(conn, "admin"))
    invited = await client.post(
        "/console/staff/invites",
        json={"display_name": "Amina Yusuf", "email": "amina@example.org", "roles": ["audit"]},
    )
    token = invited.json()["link"].split("#")[1]
    async with browser() as theirs:
        start = await theirs.post(
            "/console/invites/start", json={"token": token, "password": PASSWORD}
        )
        assert "recovery_codes" not in start.json()
        done = await theirs.post(
            "/console/invites/confirm",
            json={"token": token, "totp_code": generate_totp_code(start.json()["secret"])},
        )
        codes = done.json()["recovery_codes"]
        assert len(set(codes)) == 10

        rows = await conn.fetch(
            "SELECT code_hash FROM staff_recovery_codes WHERE account_id = $1",
            invited.json()["id"],
        )
        assert len(rows) == 10
        stored = " ".join(r["code_hash"] for r in rows)
        assert all(c not in stored and c.replace("-", "") not in stored for c in codes)

        r = await theirs.post(
            "/console/auth/login",
            json={
                "identifier": "amina@example.org",
                "password": PASSWORD,
                "recovery_code": codes[0],
            },
        )
        assert r.json()["recovery_codes_left"] == 9
        # Nothing hands them out again.
        me = (await theirs.get("/console/me")).json()
        assert me["recovery_codes_left"] == 9 and codes[1] not in json.dumps(me)


async def test_a_code_works_once_and_is_logged(conn, client):
    person = await make_person(conn, "audit")
    codes = await _codes_for(conn, client, person)
    async with browser() as phone_lost:
        # Typed by hand: lower case and spaces are fine.
        r = await _login_with(phone_lost, person, codes[0].lower().replace("-", " "))
        assert r.status_code == 200, r.text
        assert r.json()["recovery_codes_left"] == 9
        assert (await phone_lost.get("/audit/flags")).status_code == 200
    async with browser() as again:
        assert (await _login_with(again, person, codes[0])).status_code == 401
        assert (await _login_with(again, person, codes[1])).json()["recovery_codes_left"] == 8

    logged = await conn.fetch(
        """SELECT actor_id, metadata FROM audit_log
           WHERE action = 'Signed in with a recovery code' AND target_hash = $1""",
        person.id,
    )
    assert {row["actor_id"] for row in logged} == {person.id}
    left = {json.loads(row["metadata"])["recovery_codes_left"] for row in logged}
    assert left == {9, 8}
    assert not any(code in str(row["metadata"]) for row in logged for code in codes)


async def test_a_code_does_not_replace_the_password(conn, client):
    person = await make_person(conn, "audit")
    codes = await _codes_for(conn, client, person)
    async with browser() as thief:
        r = await _login_with(thief, person, codes[0], password="Wrong-Password-1")
        assert r.status_code == 401
        assert r.json()["reason"] == "Those sign-in details are not right"
    # The failed try did not spend it.
    assert (await client.get("/console/me")).json()["recovery_codes_left"] == 10


async def test_a_code_belongs_to_one_person(conn, client):
    mine, theirs = await make_person(conn, "audit"), await make_person(conn, "audit")
    codes = await _codes_for(conn, client, mine)
    async with browser() as other:
        assert (await _login_with(other, theirs, codes[0])).status_code == 401


async def test_wrong_codes_lock_the_account(conn, client):
    person = await make_person(conn, "audit")
    codes = await _codes_for(conn, client, person)
    async with browser() as guesser:
        for _ in range(5):
            r = await _login_with(guesser, person, "AAAA-AAAA-AAAA-AAAA")
            assert r.status_code == 401
        assert (await _login_with(guesser, person, codes[0])).status_code == 429


@pytest.mark.parametrize(
    "second", [{}, {"totp_code": "123456", "recovery_code": "AAAA-AAAA-AAAA-AAAA"}]
)
async def test_sign_in_takes_exactly_one_second_factor(client, second):
    r = await client.post(
        "/console/auth/login",
        json={"identifier": "a@example.org", "password": PASSWORD, **second},
    )
    assert r.status_code == 422
    # A rejected form is not echoed back with the password in it.
    assert PASSWORD not in r.text


async def test_regenerating_needs_password_and_authenticator(conn, client):
    person = await make_person(conn, "audit")
    old = await _codes_for(conn, client, person)

    async def regenerate(password=PASSWORD, code=None):
        return await client.post(
            "/console/me/recovery-codes",
            json={"password": password, "totp_code": code or _code(person, 1)},
        )

    assert (await regenerate(password="Wrong-Password-1")).status_code == 403
    assert (await regenerate(code="000000")).status_code == 403
    assert (await regenerate(code=_code(person))).status_code == 403  # already used
    assert (await regenerate(code=old[0])).status_code == 422  # not an authenticator code
    assert (await client.get("/console/me")).json()["recovery_codes_left"] == 10

    new = (await regenerate()).json()["recovery_codes"]
    assert len(new) == 10 and not set(new) & set(old)
    async with browser() as other:
        assert (await _login_with(other, person, old[1])).status_code == 401
        assert (await _login_with(other, person, new[0])).status_code == 200
    assert await conn.fetchval(
        """SELECT count(*) FROM audit_log
           WHERE action = 'Regenerated own recovery codes' AND actor_id = $1""",
        person.id,
    ) == 2


async def test_regenerating_locks_after_repeated_failures(conn, client):
    person = await make_person(conn, "audit")
    await sign_in(conn, client, person)
    body = {"password": "Wrong-Password-1", "totp_code": "000000"}
    for _ in range(5):
        assert (await client.post("/console/me/recovery-codes", json=body)).status_code == 403
    assert (await client.post("/console/me/recovery-codes", json=body)).status_code == 429


@pytest.mark.parametrize("action", ["suspend", "remove"])
async def test_codes_stop_with_the_account(conn, client, action):
    person = await make_person(conn, "audit")
    async with browser() as theirs:
        codes = await _codes_for(conn, theirs, person)
        await sign_in(conn, client, await make_person(conn, "admin"))
        assert (await client.post(f"/console/staff/{person.id}/{action}")).status_code == 200
        assert (await _login_with(theirs, person, codes[0])).status_code == 401

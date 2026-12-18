"""Console sign-in, sessions, CSRF, CORS and the end of shared logins."""

import pytest

from mtc.auth import accounts
from mtc.auth.console_session import COOKIE_NAME
from mtc.auth.passwords_policy import password_problem
from mtc.auth.session import create_session
from mtc.auth.totp import generate_totp_code
from mtc.config import Settings, settings
from mtc.main import _check_console_config
from tests.console_helpers import (
    NEW_PASSWORD,
    PASSWORD,
    browser,
    client,
    conn,
    make_person,
    sign_in,
    try_login,
)

__all__ = ["client", "conn"]  # pytest fixtures
CONSOLE = "http://localhost:5180"


async def test_login_sets_a_locked_down_cookie(conn, client):
    person = await make_person(conn, "fulfilment")
    r = await try_login(client, person)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    for flag in ("httponly", "secure", "samesite=strict", "path=/"):
        assert flag in cookie
    assert "domain" not in cookie
    raw = client.cookies[COOKIE_NAME]
    assert raw not in r.text
    stored = await conn.fetchval(
        "SELECT token_hash FROM staff_sessions WHERE account_id = $1", person.id
    )
    assert stored and stored != raw


async def test_password_and_code_are_both_required(conn, client):
    person = await make_person(conn, "audit")
    wrong_password = await try_login(client, person, password="Wrong-Password-1")
    wrong_code = await try_login(client, person, code="000000")
    stranger = await client.post(
        "/console/auth/login",
        json={"identifier": "nobody@example.org", "password": PASSWORD, "totp_code": "123456"},
    )
    assert {wrong_password.status_code, wrong_code.status_code, stranger.status_code} == {401}
    # The reply does not say which part was wrong, or who has an account.
    assert wrong_password.json() == wrong_code.json() == stranger.json()
    missing = await client.post(
        "/console/auth/login", json={"identifier": person.email, "password": PASSWORD}
    )
    assert missing.status_code == 422


async def test_authenticator_code_cannot_be_replayed(conn, client):
    person = await make_person(conn, "audit")
    code = generate_totp_code(person.secret)
    assert (await try_login(client, person, code=code)).status_code == 200
    assert (await try_login(client, person, code=code)).status_code == 401


async def test_lockout_after_repeated_failures(conn, client):
    person = await make_person(conn, "audit")
    for _ in range(5):
        assert (await try_login(client, person, password="Wrong-Password-1")).status_code == 401
    assert (await try_login(client, person)).status_code == 429


@pytest.mark.parametrize(
    "ageing",
    [
        "last_seen_at = now() - interval '31 minutes'",
        "expires_at = now() - interval '1 second'",
        "revoked_at = now()",
    ],
)
async def test_idle_expired_and_revoked_sessions_end(conn, client, ageing):
    person = await make_person(conn, "audit")
    await sign_in(conn, client, person)
    assert (await client.get("/console/auth/session")).status_code == 200
    await conn.execute(
        f"UPDATE staff_sessions SET {ageing} WHERE account_id = $1", person.id
    )
    assert (await client.get("/console/auth/session")).status_code == 401
    assert (await client.get("/audit/flags")).status_code == 401


async def test_session_lives_at_most_twelve_hours(conn, client):
    person = await make_person(conn, "audit")
    await sign_in(conn, client, person)
    hours = await conn.fetchval(
        "SELECT extract(epoch FROM expires_at - now()) / 3600 FROM staff_sessions WHERE account_id = $1",
        person.id,
    )
    assert float(hours) == pytest.approx(12)


async def test_writes_need_the_csrf_token_and_the_console_origin(conn, client):
    person = await make_person(conn, "fulfilment")
    await sign_in(conn, client, person)
    url, body = "/admin/institutions", {"name": "County Hospital", "type": "hospital"}

    token = client.headers.pop("X-CSRF-Token")
    assert (await client.post(url, json=body)).status_code == 403
    bad = await client.post(url, json=body, headers={"X-CSRF-Token": "0" * 64})
    assert bad.status_code == 403
    elsewhere = await client.post(
        url, json=body, headers={"X-CSRF-Token": token, "Origin": "https://evil.example"}
    )
    assert elsewhere.status_code == 403
    good = await client.post(url, json=body, headers={"X-CSRF-Token": token, "Origin": CONSOLE})
    assert good.status_code == 200


async def test_cors_staff_routes_answer_only_the_console(client):
    async def allowed(path: str, origin: str) -> str | None:
        r = await client.options(
            path, headers={"Origin": origin, "Access-Control-Request-Method": "GET"}
        )
        return r.headers.get("access-control-allow-origin")

    for path in ("/console/home", "/audit/flags", "/admin/depot", "/staff/session",
                 "/fulfilment/queue", "/enrolment/metrics", "/api/v1/audit/flags"):
        assert await allowed(path, CONSOLE) == CONSOLE
        assert await allowed(path, "http://localhost:3000") is None
        assert await allowed(path, "https://lowellowuor.github.io") is None
    # The public site is unaffected, and the console may read public data.
    assert await allowed("/stats/impact", "http://localhost:3000") == "http://localhost:3000"
    assert await allowed("/ledger/public", CONSOLE) == CONSOLE


async def test_change_password_signs_out_other_devices(conn, client):
    person = await make_person(conn, "audit")
    async with browser() as other:
        await sign_in(conn, other, person)
        await sign_in(conn, client, person)
        assert len((await client.get("/console/me")).json()["sessions"]) == 2

        wrong = await client.post(
            "/console/me/password",
            json={"current_password": "Nope-Nope-12", "new_password": NEW_PASSWORD},
        )
        assert wrong.status_code == 403
        weak = await client.post(
            "/console/me/password",
            json={"current_password": PASSWORD, "new_password": "short"},
        )
        assert weak.status_code == 422
        ok = await client.post(
            "/console/me/password",
            json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert ok.status_code == 200
        assert (await client.get("/console/me")).status_code == 200
        assert (await other.get("/console/me")).status_code == 401


async def test_after_a_password_change_only_the_new_one_works(conn, client):
    person = await make_person(conn, "audit")
    await sign_in(conn, client, person)
    body = {"current_password": "Wrong-Password-1", "new_password": NEW_PASSWORD}
    for _ in range(5):
        r = await client.post("/console/me/password", json=body)
        assert r.status_code == 403
    assert (await client.post("/console/me/password", json=body)).status_code == 429
    await conn.execute("DELETE FROM pin_lockouts")
    body["current_password"] = PASSWORD
    assert (await client.post("/console/me/password", json=body)).status_code == 200

    async with browser() as other:
        for password, expected in ((PASSWORD, 401), (NEW_PASSWORD, 200)):
            await conn.execute("UPDATE staff_accounts SET totp_last_used_step = NULL")
            assert (await try_login(other, person, password=password)).status_code == expected
    logged = await conn.fetchval(
        "SELECT count(*) FROM audit_log WHERE action = 'Changed own password' AND actor_id = $1",
        person.id,
    )
    assert logged == 1


async def test_password_changed_during_sign_in_stops_it(conn, client, monkeypatch):
    """Checking a password is slow. A change made meanwhile must win."""
    person = await make_person(conn, "audit")
    check = accounts.verify_secret

    async def slow_check(password, stored):
        right = await check(password, stored)
        await conn.execute(
            "UPDATE staff_accounts SET password_hash = 'changed' WHERE id = $1", person.id
        )
        return right

    monkeypatch.setattr(accounts, "verify_secret", slow_check)
    assert (await try_login(client, person)).status_code == 401


async def test_sign_out_other_sessions_then_everywhere(conn, client):
    person = await make_person(conn, "audit")
    async with browser() as other:
        await sign_in(conn, other, person)
        await sign_in(conn, client, person)
        r = await client.post("/console/me/sessions/sign-out", json={})
        assert r.json()["sessions_ended"] == 1
        assert (await other.get("/console/me")).status_code == 401
        await client.post("/console/me/sessions/sign-out", json={"include_current": True})
        assert (await client.get("/console/me")).status_code == 401


async def test_cannot_end_someone_elses_session(conn, client):
    mine, theirs = await make_person(conn, "audit"), await make_person(conn, "audit")
    async with browser() as other:
        await sign_in(conn, other, theirs)
        await sign_in(conn, client, mine)
        sid = await conn.fetchval(
            "SELECT id FROM staff_sessions WHERE account_id = $1", theirs.id
        )
        assert (await client.delete(f"/console/me/sessions/{sid}")).status_code == 404
        assert (await other.get("/console/me")).status_code == 200


def test_password_rules():
    assert password_problem(PASSWORD) is None
    for weak in ("Short-1a", "alllowercase-123", "NoNumbersInHere", "Password-12345",
                 "Aa1Aa1Aa1Aa1Aa1", "A1a" + "x" * 80):
        assert password_problem(weak), weak
    assert password_problem("Wanjiku-Runs-99x", personal=("Wanjiku Kamau", None))


# ── Shared env-var logins ──────────────────────────────────────────────────

LEGACY = {"role": "audit", "staff_id": "AUDIT-02", "pin": "9142"}


@pytest.mark.parametrize("environment", ["production", "staging"])
async def test_legacy_login_refused_outside_development(conn, client, monkeypatch, environment):
    assert (await client.post("/staff/login", json=LEGACY)).status_code == 200
    old = await create_session(conn, staff_id="AUDIT-02", role="audit", mfa_verified=True)
    headers = {"Authorization": f"Bearer {old['session_token']}"}
    assert (await client.get("/audit/flags", headers=headers)).status_code == 200

    monkeypatch.setattr(settings, "environment", environment)
    for path in ("/staff/login", "/api/v1/staff/login"):
        assert (await client.post(path, json=LEGACY)).status_code == 403
    # A session issued earlier, even with MFA, stops working too.
    assert (await client.get("/audit/flags", headers=headers)).status_code == 403
    assert (await client.get("/admin/staff", headers=headers)).status_code == 403


async def test_individual_accounts_work_in_production(conn, client, monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    person = await make_person(conn, "audit")
    await sign_in(conn, client, person)
    assert (await client.get("/audit/flags")).status_code == 200


def test_console_origin_must_be_https_in_production():
    from unittest.mock import patch

    s = Settings(_env_file=None, environment="production", console_origin="http://c.example.org")
    with patch("mtc.main.settings", s), pytest.raises(RuntimeError, match="https"):
        _check_console_config()
    assert Settings(_env_file=None, environment="production").console_origins() == []

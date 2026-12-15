"""Invitations, admin actions, role separation and the first admin."""

import pytest

from mtc.auth import accounts, recovery_codes
from mtc.auth.totp import generate_totp_code, generate_totp_secret
from mtc.config import settings
from tests.console_helpers import (
    NEW_PASSWORD,
    PASSWORD,
    Person,
    browser,
    client,
    conn,
    make_person,
    sign_in,
    try_login,
)

__all__ = ["client", "conn"]  # pytest fixtures


async def _invite(client, email="amina@example.org", roles=("fulfilment",)):
    r = await client.post(
        "/console/staff/invites",
        json={"display_name": "Amina Otieno", "email": email, "roles": list(roles)},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    return body["id"], body["link"].split("#")[1]


async def _admin(conn, client) -> Person:
    admin = await make_person(conn, "admin", name="Ada Admin")
    await sign_in(conn, client, admin)
    return admin


async def test_invite_to_active_account(conn, client):
    await _admin(conn, client)
    account_id, token = await _invite(client)
    row = await conn.fetchrow("SELECT * FROM staff_invites WHERE account_id = $1", account_id)
    assert token not in str(dict(row))  # only the hash is stored
    hours = await conn.fetchval(
        "SELECT extract(epoch FROM expires_at - created_at) / 3600 FROM staff_invites WHERE account_id = $1",
        account_id,
    )
    assert float(hours) == pytest.approx(48)

    async with browser() as invitee:
        seen = await invitee.post("/console/invites/lookup", json={"token": token})
        assert seen.json()["display_name"] == "Amina Otieno"

        early = await invitee.post(
            "/console/invites/confirm", json={"token": token, "totp_code": "123456"}
        )
        assert early.status_code == 409
        weak = await invitee.post(
            "/console/invites/start", json={"token": token, "password": "password1234"}
        )
        assert weak.status_code == 422
        start = await invitee.post(
            "/console/invites/start", json={"token": token, "password": NEW_PASSWORD}
        )
        secret = start.json()["secret"]
        assert secret in start.json()["provisioning_uri"]

        # Not active, and cannot sign in, until a code is confirmed.
        person = Person(account_id, "amina@example.org", secret)
        assert (await try_login(invitee, person, NEW_PASSWORD)).status_code == 401
        wrong = await invitee.post(
            "/console/invites/confirm", json={"token": token, "totp_code": "000000"}
        )
        assert wrong.status_code == 401
        done = await invitee.post(
            "/console/invites/confirm",
            json={"token": token, "totp_code": generate_totp_code(secret)},
        )
        assert done.status_code == 200

        # Single use: every step of the link is now dead.
        for path, extra in (
            ("lookup", {}),
            ("start", {"password": NEW_PASSWORD}),
            ("confirm", {"totp_code": generate_totp_code(secret)}),
        ):
            r = await invitee.post(f"/console/invites/{path}", json={"token": token, **extra})
            assert r.status_code == 410, path

        await conn.execute("UPDATE staff_accounts SET totp_last_used_step = NULL")
        assert (await try_login(invitee, person, NEW_PASSWORD)).status_code == 200


async def test_expired_invite_is_refused(conn, client):
    await _admin(conn, client)
    account_id, token = await _invite(client)
    await conn.execute(
        "UPDATE staff_invites SET expires_at = now() - interval '1 second' WHERE account_id = $1",
        account_id,
    )
    for path, extra in (("lookup", {}), ("start", {"password": NEW_PASSWORD})):
        r = await client.post(f"/console/invites/{path}", json={"token": token, **extra})
        assert r.status_code == 410


async def test_resend_kills_the_old_link_and_cancel_kills_both(conn, client):
    await _admin(conn, client)
    account_id, old = await _invite(client)
    r = await client.post(f"/console/staff/{account_id}/invite/resend")
    new = r.json()["link"].split("#")[1]

    async def lookup(token):
        return (await client.post("/console/invites/lookup", json={"token": token})).status_code

    assert await lookup(old) == 410
    assert await lookup(new) == 200
    assert (await client.post(f"/console/staff/{account_id}/invite/cancel")).status_code == 200
    assert await lookup(new) == 410
    assert (await client.post(f"/console/staff/{account_id}/invite/resend")).status_code == 409
    await _invite(client)  # the address is free again


async def test_duplicate_and_invalid_invites(conn, client):
    await _admin(conn, client)
    await _invite(client)
    for body, status in (
        ({"email": "AMINA@example.org", "roles": ["audit"]}, 409),
        ({"email": "not-an-email", "roles": ["audit"]}, 422),
        ({"roles": ["audit"]}, 422),
        ({"email": "b@example.org", "roles": ["root"]}, 422),
        # One person may not both pay and verify.
        ({"email": "b@example.org", "roles": ["fulfilment", "audit"]}, 422),
    ):
        r = await client.post("/console/staff/invites", json={"display_name": "Ben", **body})
        assert r.status_code == status, r.text


# ── Roles ──────────────────────────────────────────────────────────────────

ROUTES = {
    "admin": "/console/staff",
    "enrolment": "/enrolment/metrics",
    "fulfilment": "/fulfilment/queue",
    "audit": "/audit/flags",
    "finance": "/console/ledger",
}


@pytest.mark.parametrize("role", list(ROUTES))
async def test_each_role_reaches_only_its_own_work(conn, client, role):
    await sign_in(conn, client, await make_person(conn, role))
    for owner, path in ROUTES.items():
        shared = path == "/console/ledger" and role == "audit"
        expected = 200 if owner == role or shared else 403
        assert (await client.get(path)).status_code == expected, (role, path)


async def test_admin_needs_the_role_to_do_fulfilment_work(conn, client):
    admin = await _admin(conn, client)
    assert (await client.get("/fulfilment/queue")).status_code == 403
    assert (await client.get("/console/requests")).status_code == 403
    assert (await client.get("/admin/locker-stock")).status_code == 403

    r = await client.patch(
        f"/console/staff/{admin.id}/roles", json={"roles": ["admin", "fulfilment"]}
    )
    assert r.status_code == 200
    assert (await client.get("/fulfilment/queue")).status_code == 200  # applies at once
    assert (await client.get("/audit/flags")).status_code == 403


async def test_only_admins_manage_staff(conn, client):
    person = await make_person(conn, "audit")
    await sign_in(conn, client, person)
    r = await client.post(
        "/console/staff/invites",
        json={"display_name": "Eve", "email": "eve@example.org", "roles": ["admin"]},
    )
    assert r.status_code == 403
    r = await client.patch(f"/console/staff/{person.id}/roles", json={"roles": ["admin"]})
    assert r.status_code == 403
    assert (await client.post(f"/console/staff/{person.id}/suspend")).status_code == 403


# ── Admin actions ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("action", ["suspend", "remove"])
async def test_suspend_and_remove_end_every_session(conn, client, action):
    await _admin(conn, client)
    person = await make_person(conn, "fulfilment")
    async with browser() as a, browser() as b:
        await sign_in(conn, a, person)
        await sign_in(conn, b, person)
        assert (await a.get("/fulfilment/queue")).status_code == 200
        assert (await client.post(f"/console/staff/{person.id}/{action}")).status_code == 200
        assert (await a.get("/fulfilment/queue")).status_code == 401
        assert (await b.get("/console/me")).status_code == 401
        open_sessions = await conn.fetchval(
            "SELECT count(*) FROM staff_sessions WHERE account_id = $1 AND revoked_at IS NULL",
            person.id,
        )
        assert open_sessions == 0
        await conn.execute("UPDATE staff_accounts SET totp_last_used_step = NULL")
        assert (await try_login(a, person)).status_code == 401

        back = await client.post(f"/console/staff/{person.id}/reactivate")
        assert back.status_code == (200 if action == "suspend" else 409)
        # Reactivating does not bring old sessions back.
        assert (await a.get("/fulfilment/queue")).status_code == 401


async def test_last_active_admin_is_protected(conn, client):
    admin = await _admin(conn, client)
    # Neither a suspended admin nor one without an authenticator counts.
    suspended = await make_person(conn, "admin")
    await conn.execute(
        "UPDATE staff_accounts SET status = 'suspended' WHERE id = $1", suspended.id
    )
    unusable = await make_person(conn, "admin")
    await conn.execute(
        "UPDATE staff_accounts SET totp_enabled = FALSE WHERE id = $1", unusable.id
    )

    async def attempts():
        yield await client.post(f"/console/staff/{admin.id}/suspend")
        yield await client.post(f"/console/staff/{admin.id}/remove")
        yield await client.patch(f"/console/staff/{admin.id}/roles", json={"roles": ["audit"]})

    async for r in attempts():
        assert r.status_code == 409
        assert "last active admin" in r.json()["reason"]

    await make_person(conn, "admin")
    r = await client.patch(f"/console/staff/{admin.id}/roles", json={"roles": ["audit"]})
    assert r.status_code == 200


async def test_authenticator_reset(conn, client):
    admin = await _admin(conn, client)
    assert (await client.post(f"/console/staff/{admin.id}/reset-authenticator")).status_code == 409
    person = await make_person(conn, "audit")
    async with browser() as theirs:
        await sign_in(conn, theirs, person)
        r = await client.post(f"/console/staff/{person.id}/reset-authenticator")
        token = r.json()["link"].split("#")[1]
        assert (await theirs.get("/console/me")).status_code == 401
        await conn.execute("UPDATE staff_accounts SET totp_last_used_step = NULL")
        assert (await try_login(theirs, person)).status_code == 401  # old codes are dead

        # The link alone is not enough: it also takes their existing password.
        bad = await theirs.post(
            "/console/invites/start", json={"token": token, "password": NEW_PASSWORD}
        )
        assert bad.status_code == 401
        ok = await theirs.post(
            "/console/invites/start", json={"token": token, "password": PASSWORD}
        )
        person.secret = ok.json()["secret"]
        code = generate_totp_code(person.secret)
        await theirs.post("/console/invites/confirm", json={"token": token, "totp_code": code})
        await sign_in(conn, theirs, person)
    logged = await conn.fetchrow(
        "SELECT actor_id, actor_role FROM audit_log WHERE action = 'Reset staff authenticator' AND target_hash = $1",
        person.id,
    )
    assert (logged["actor_id"], logged["actor_role"]) == (admin.id, "admin")


async def test_after_a_reset_the_person_must_enrol_again(conn, client):
    """No session, authenticator code or recovery code survives the reset."""
    admin = await _admin(conn, client)
    person = await make_person(conn, "audit")
    codes = await recovery_codes.replace(conn, person.id)
    reset = await client.post(f"/console/staff/{person.id}/reset-authenticator")
    token = reset.json()["link"].split("#")[1]
    listed = (await client.get("/console/staff")).json()["staff"]
    assert next(p for p in listed if p["id"] == person.id)["totp_enabled"] is False

    async with browser() as theirs:
        login = {"identifier": person.email, "password": PASSWORD}
        for second in (
            {"totp_code": generate_totp_code(person.secret)},
            {"recovery_code": codes[0]},
        ):
            r = await theirs.post("/console/auth/login", json={**login, **second})
            assert r.status_code == 401

        start = await theirs.post(
            "/console/invites/start", json={"token": token, "password": PASSWORD}
        )
        new_secret = start.json()["secret"]
        assert new_secret != person.secret
        done = await theirs.post(
            "/console/invites/confirm",
            json={"token": token, "totp_code": generate_totp_code(new_secret)},
        )
        new_codes = done.json()["recovery_codes"]
        assert len(new_codes) == 10 and not set(new_codes) & set(codes)

        person.secret = new_secret
        await sign_in(conn, theirs, person)
        assert (await theirs.get("/audit/flags")).status_code == 200

    trail = await conn.fetch(
        "SELECT action, actor_id FROM audit_log WHERE target_hash = $1", person.id
    )
    assert ("Reset staff authenticator", admin.id) in [tuple(t) for t in trail]
    assert ("Set up a new authenticator", person.id) in [tuple(t) for t in trail]


async def test_admin_actions_are_audited_with_the_account_id(conn, client):
    admin = await _admin(conn, client)
    account_id, _ = await _invite(client)
    await client.post(f"/console/staff/{account_id}/invite/resend")
    await client.patch(f"/console/staff/{account_id}/roles", json={"roles": ["audit"]})
    await client.post(f"/console/staff/{account_id}/invite/cancel")
    rows = await conn.fetch(
        "SELECT action FROM audit_log WHERE actor_id = $1 AND target_hash = $2",
        admin.id,
        account_id,
    )
    assert {r["action"] for r in rows} == {
        "Invited staff member",
        "Resent staff invitation",
        "Changed staff role",
        "Cancelled staff invitation",
    }


# ── First admin ────────────────────────────────────────────────────────────


async def test_first_admin_is_created_once(conn, client):
    secret = generate_totp_secret()

    async def create(email, password=PASSWORD, code=None):
        return await accounts.create_first_admin(
            conn,
            display_name="First Admin",
            email=email,
            phone=None,
            password=password,
            totp_secret=secret,
            totp_code=code or generate_totp_code(secret),
        )

    with pytest.raises(accounts.AccountError):
        await create("first@example.org", password="weak")
    with pytest.raises(accounts.AccountError):
        await create("first@example.org", code="000000")
    account_id, codes = await create("first@example.org")
    assert len(codes) == 10
    with pytest.raises(accounts.AccountError, match="already exists"):
        await create("second@example.org")
    await sign_in(conn, client, Person(account_id, "first@example.org", secret))
    assert (await client.get("/console/staff")).status_code == 200


async def test_invite_needs_a_configured_console(conn, client, monkeypatch):
    await _admin(conn, client)
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "console_origin", "")
    r = await client.post(
        "/console/staff/invites",
        json={"display_name": "Ben", "email": "ben@example.org", "roles": ["audit"]},
    )
    assert r.status_code == 503
    assert not await conn.fetchval("SELECT 1 FROM staff_accounts WHERE email = 'ben@example.org'")

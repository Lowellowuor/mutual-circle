"""Row-level security: requesters are isolated, system work is never locked out.

These only prove something when the suite runs as a normal database user.
A superuser bypasses RLS, so CI connects as a NOSUPERUSER role.
"""

import asyncpg
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.db import rls
from mtc.db.main import get_pool
from mtc.db.rls import requester_rls_scope, system_rls_scope
from mtc.main import app
from mtc.requests_.pool import BillCooldownError, create_pool
from mtc.tokens.hmac import issue_token

TOK_A = issue_token("+254700555001")
TOK_B = issue_token("+254700555002")


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


@pytest_asyncio.fixture
async def conn():
    pool = await get_pool()
    async with pool.acquire() as c:
        await c.execute(
            "TRUNCATE requests, notifications, vouchers, rate_counters CASCADE"
        )
        yield c
        await c.execute(
            "TRUNCATE requests, notifications, vouchers, rate_counters CASCADE"
        )


@pytest_asyncio.fixture
async def rows(conn):
    """One request, notification and voucher for each of A and B."""
    ids = {}
    for tok in (TOK_A, TOK_B):
        rid = await conn.fetchval(
            """INSERT INTO requests (token_hash, type, category, amount_pence, tier, status)
               VALUES ($1, 'pool', 'utility', 350000, 2, 'pending_evidence') RETURNING id""",
            tok,
        )
        await conn.execute(
            "INSERT INTO notifications (token_hash, request_id, template, content) VALUES ($1, $2, 'x', $1)",
            tok,
            rid,
        )
        await conn.execute(
            """INSERT INTO vouchers (request_id, token_hash, partner_name, partner_type, description,
                                     max_value_pence, pin_hash, pin_last4, expires_at, issued_by)
               VALUES ($1, $2, 'P', 'retailer', 'd', 100, 'h', '0000', now() + interval '1 day', 'FULF-08')""",
            rid,
            tok,
        )
        ids[tok] = rid
    return ids


async def _settings(conn) -> tuple:
    row = await conn.fetchrow(
        "SELECT current_setting('app.rls_mode', true), current_setting('app.token_hash', true), current_user"
    )
    return (row[0] or "", row[1] or "", row[2])


async def _assert_isolated(conn, rows):
    """Inside A's scope, B's rows cannot be read or written by any statement."""
    for table in ("requests", "notifications", "vouchers"):
        seen = await conn.fetch(f"SELECT token_hash FROM {table}")
        assert [r["token_hash"] for r in seen] == [TOK_A], table

    b_id = rows[TOK_B]
    assert await conn.fetchrow("SELECT * FROM requests WHERE id = $1", b_id) is None
    assert (
        await conn.execute(
            "UPDATE requests SET status = 'withdrawn' WHERE id = $1", b_id
        )
        == "UPDATE 0"
    )
    assert await conn.execute("DELETE FROM requests WHERE id = $1", b_id) == "DELETE 0"
    assert (
        await conn.execute("DELETE FROM notifications WHERE token_hash = $1", TOK_B)
        == "DELETE 0"
    )

    # Creating a row for B, or handing A's own row to B, is rejected outright.
    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="row-level security"):
        async with conn.transaction():
            await conn.execute(
                """INSERT INTO requests (token_hash, type, category, tier, status)
                   VALUES ($1, 'swap', 'swap_bundle', 1, 'reserved')""",
                TOK_B,
            )
    with pytest.raises(asyncpg.InsufficientPrivilegeError, match="row-level security"):
        async with conn.transaction():
            await conn.execute(
                "UPDATE requests SET token_hash = $1 WHERE id = $2", TOK_B, rows[TOK_A]
            )

    # A can still use their own row.
    assert (
        await conn.execute(
            "UPDATE requests SET updated_at = now() WHERE id = $1", rows[TOK_A]
        )
        == "UPDATE 1"
    )


async def test_requester_cannot_read_or_write_another_requesters_request(conn, rows):
    async with requester_rls_scope(conn, TOK_A):
        await _assert_isolated(conn, rows)
    assert (
        await conn.fetchval("SELECT status FROM requests WHERE id = $1", rows[TOK_B])
        == "pending_evidence"
    )


async def test_isolation_holds_when_the_scoped_role_is_missing(conn, rows, monkeypatch):
    """Hosted databases may not have mtc_rls_scoped; FORCE RLS must be enough."""
    if await conn.fetchval(
        "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
    ):
        pytest.skip(
            "this database user bypasses RLS, so only the scoped role can enforce it"
        )
    monkeypatch.setattr(rls, "SCOPED_ROLE", "mtc_role_that_does_not_exist")
    user = await conn.fetchval("SELECT current_user")
    async with requester_rls_scope(conn, TOK_A):
        assert await conn.fetchval("SELECT current_user") == user
        await _assert_isolated(conn, rows)


async def test_http_routes_refuse_another_requesters_request(client, conn, rows):
    b_id = rows[TOK_B]
    as_a = {"X-Token": TOK_A}

    mine = (await client.get("/requests/mine", headers=as_a)).json()["requests"]
    assert [r["id"] for r in mine] == [str(rows[TOK_A])]

    assert (
        await client.post(f"/requests/{b_id}/withdraw", headers=as_a)
    ).status_code == 403
    assert (
        await client.post(
            f"/requests/{b_id}/collect", headers=as_a, json={"pin": "123456"}
        )
    ).status_code == 403
    assert (
        await client.get(f"/requests/pool/{b_id}/evidence", headers=as_a)
    ).status_code == 403
    upload = await client.post(
        f"/requests/pool/{b_id}/evidence",
        headers=as_a,
        files={"file": ("bill.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64, "image/png")},
    )
    assert upload.status_code == 403
    missing = "00000000-0000-0000-0000-000000000000"
    assert (
        await client.post(f"/requests/{missing}/withdraw", headers=as_a)
    ).status_code == 404

    assert (
        await conn.fetchval("SELECT status FROM requests WHERE id = $1", b_id)
        == "pending_evidence"
    )


async def test_requester_scope_does_not_lock_system_work_out_of_the_connection(
    conn, rows
):
    """Regression: SET LOCAL leaves '' behind, which the 032 policies rejected."""
    before = await _settings(conn)
    async with requester_rls_scope(conn, TOK_A):
        pass
    assert await _settings(conn) == before

    assert await conn.fetchval("SELECT count(*) FROM requests") == 2
    await conn.execute(
        """INSERT INTO requests (token_hash, type, category, tier, status)
           VALUES ($1, 'swap', 'swap_bundle', 1, 'reserved')""",
        TOK_B,
    )
    await conn.execute(
        "INSERT INTO staff_sessions (staff_id, role, expires_at) VALUES ('RLS-TEST', 'audit', now())"
    )
    assert (
        await conn.execute("DELETE FROM staff_sessions WHERE staff_id = 'RLS-TEST'")
        == "DELETE 1"
    )


async def test_nested_scopes_restore_the_outer_settings(conn, rows):
    """SET LOCAL outlives a savepoint, so scopes must put the old values back."""
    async with conn.transaction():
        outer_user = (await _settings(conn))[2]
        async with requester_rls_scope(conn, TOK_A):
            in_a = await _settings(conn)
            assert in_a[:2] == ("requester", TOK_A)

            async with system_rls_scope(conn):
                assert await conn.fetchval("SELECT count(*) FROM requests") == 2
            assert await _settings(conn) == in_a

            with pytest.raises(RuntimeError):
                async with system_rls_scope(conn):
                    raise RuntimeError("boom")
            assert await _settings(conn) == in_a
            assert await conn.fetchval("SELECT count(*) FROM requests") == 1

        assert await _settings(conn) == ("system", "", outer_user)
        assert await conn.fetchval("SELECT count(*) FROM requests") == 2


async def test_requester_scope_rejects_an_empty_token(conn):
    with pytest.raises(ValueError):
        async with requester_rls_scope(conn, ""):
            pass


async def test_bill_cooldown_still_counts_other_requesters(conn):
    """The shared-bill check must not be blinded by requester isolation."""
    bill = {
        "category": "utility",
        "hashed_object_id": "77770001",
        "amount_pence": 350_000,
    }
    await create_pool(conn, token_hash=TOK_A, **bill)
    with pytest.raises(BillCooldownError):
        await create_pool(conn, token_hash=TOK_B, **bill)

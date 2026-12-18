"""Shared fixtures and helpers for the staff console tests.

Each test runs inside one transaction that is rolled back, so nobody's local
staff accounts are touched and the append-only audit log stays clean. Inside a
transaction now() does not move; tests age sessions and invites by editing rows.
"""

import uuid
from dataclasses import dataclass

import bcrypt
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.auth.totp import generate_totp_code, generate_totp_secret
from mtc.crypto import encrypt_totp_secret
from mtc.db.main import get_conn, get_pool
from mtc.main import app
from tests.payout_helpers import institution_for

PASSWORD = "Harvest-Lantern-42"
NEW_PASSWORD = "Copper-Valley-Train-77"
_PASSWORD_HASH = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(4)).decode()


@pytest_asyncio.fixture
async def conn():
    pool = await get_pool()
    async with pool.acquire() as c:
        tx = c.transaction()
        await tx.start()
        await c.execute("DELETE FROM staff_accounts")
        await c.execute("DELETE FROM pin_lockouts")

        async def same_connection():
            yield c

        app.dependency_overrides[get_conn] = same_connection
        try:
            yield c
        finally:
            app.dependency_overrides.pop(get_conn, None)
            await tx.rollback()


def browser() -> AsyncClient:
    """A fresh browser. https, because the session cookie is Secure."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="https://test")


@pytest_asyncio.fixture
async def client():
    async with browser() as c:
        yield c


@dataclass
class Person:
    id: str
    email: str
    secret: str


async def make_person(conn, *roles: str, name: str = "Test Person") -> Person:
    secret = generate_totp_secret()
    email = f"{uuid.uuid4().hex[:12]}@example.org"
    account_id = await conn.fetchval(
        """INSERT INTO staff_accounts
               (display_name, email, roles, status, password_hash, password_changed_at,
                totp_secret_encrypted, totp_enabled, activated_at)
           VALUES ($1, $2, $3, 'active', $4, now(), $5, TRUE, now()) RETURNING id""",
        name,
        email,
        list(roles),
        _PASSWORD_HASH,
        encrypt_totp_secret(secret),
    )
    return Person(str(account_id), email, secret)


async def try_login(client, person: Person, password: str = PASSWORD, code: str | None = None):
    return await client.post(
        "/console/auth/login",
        json={
            "identifier": person.email,
            "password": password,
            "totp_code": code or generate_totp_code(person.secret),
        },
    )


async def sign_in(conn, client, person: Person) -> AsyncClient:
    """Sign in and send the CSRF token from now on."""
    await conn.execute(
        "UPDATE staff_accounts SET totp_last_used_step = NULL WHERE id = $1", person.id
    )
    r = await try_login(client, person)
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return client


async def make_request(
    conn, *, amount: int = 50_000, status: str = "verified", tier: int = 2, category="utility"
) -> str:
    return str(
        await conn.fetchval(
            """INSERT INTO requests (token_hash, type, category, amount_pence, tier,
                                     hashed_object_id, status, metadata)
               VALUES ('tok-console', 'pool', $1, $2, $3, $4, $5,
                       '{"raw_object_id": "12345678"}') RETURNING id""",
            category,
            amount,
            tier,
            f"obj-{uuid.uuid4().hex[:10]}",
            status,
        )
    )


async def approval_id(conn, rid: str) -> str:
    """The version now waiting, as the approval screen would hold it."""
    found = await conn.fetchval("SELECT id FROM payout_approvals WHERE request_id = $1", rid)
    return str(found or uuid.uuid4())


async def approve(conn, c, rid: str, path: str = "approve", prefix: str = ""):
    return await c.post(
        f"{prefix}/admin/payouts/{rid}/{path}", json={"approval_id": await approval_id(conn, rid)}
    )


async def recipient_for(conn, rid: str, method: str | None) -> dict:
    """The recipient fields of a payout request, as the console sends them."""
    if method == "voucher":
        return {"partner_name": "Naivas Kibera", "partner_type": "retailer"}
    return {"institution_id": await institution_for(conn, rid)}

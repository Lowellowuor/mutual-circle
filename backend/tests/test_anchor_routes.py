"""Anchor route + flow tests (real DB)."""

import hashlib

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.db.main import get_pool
from mtc.ledger.append import append_entry
from mtc.main import app


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def clean_anchor_state():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE ledger_anchors, ledger_postings, ledger_entries "
            "RESTART IDENTITY CASCADE"
        )
    yield


async def test_head_empty_returns_genesis(client, clean_anchor_state):
    r = await client.get("/ledger/head")
    assert r.status_code == 200
    body = r.json()
    assert body["entry_count"] == 0
    assert body["head_hash"] == "GENESIS"
    assert body["latest_anchor"] is None


async def test_head_after_entries_returns_last(client, clean_anchor_state):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await append_entry(
            conn,
            object_hash="obj-1",
            category="utility",
            amount_pence=1000,
            settled_by_hash="s-1",
        )
        last = await append_entry(
            conn,
            object_hash="obj-2",
            category="donation",
            amount_pence=2000,
            settled_by_hash="s-2",
        )
    r = await client.get("/ledger/head")
    assert r.status_code == 200
    body = r.json()
    assert body["entry_count"] == 2
    assert body["head_hash"] == last["entry_hash"]


async def test_anchors_empty_returns_empty_list(client, clean_anchor_state):
    r = await client.get("/ledger/anchors")
    assert r.status_code == 200
    assert r.json() == {"anchors": []}


async def test_anchors_after_publish_returns_it(client, clean_anchor_state):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await append_entry(
            conn,
            object_hash="obj-1",
            category="utility",
            amount_pence=1000,
            settled_by_hash="s-1",
        )
        anchor_id = await conn.fetchval(
            "INSERT INTO ledger_anchors "
            "(anchored_at, entry_count, head_hash, snapshot_sha256, "
            "signature, key_id) "
            "VALUES (now(), 1, 'hh', 'aa', 'sig', 'kid') "
            "RETURNING id"
        )
    r = await client.get("/ledger/anchors")
    assert r.status_code == 200
    anchors = r.json()["anchors"]
    assert len(anchors) == 1
    assert anchors[0]["id"] == anchor_id
    assert anchors[0]["entry_count"] == 1


async def test_csv_as_of_anchor_matches_snapshot(client, clean_anchor_state):
    """Full P3 verification flow - proves /public.csv?anchor_id works."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        for i in range(3):
            await append_entry(
                conn,
                object_hash=f"obj-{i}",
                category="utility",
                amount_pence=1000 * (i + 1),
                settled_by_hash=f"s-{i}",
            )
    r1 = await client.get("/ledger/public.csv")
    snapshot_sha = hashlib.sha256(r1.content).hexdigest()

    pool = await get_pool()
    async with pool.acquire() as conn:
        anchor_id = await conn.fetchval(
            "INSERT INTO ledger_anchors "
            "(anchored_at, entry_count, head_hash, snapshot_sha256, "
            "signature, key_id) "
            "VALUES (now(), 3, 'x', $1, 'sig', 'kid') "
            "RETURNING id",
            snapshot_sha,
        )
        await append_entry(
            conn,
            object_hash="obj-post-anchor",
            category="donation",
            amount_pence=9999,
            settled_by_hash="s-post",
        )

    r2 = await client.get(f"/ledger/public.csv?anchor_id={anchor_id}")
    assert r2.status_code == 200, r2.text
    assert r2.headers.get("X-Anchor-Match") == "true"
    assert hashlib.sha256(r2.content).hexdigest() == snapshot_sha

    r3 = await client.get("/ledger/public.csv")
    assert hashlib.sha256(r3.content).hexdigest() != snapshot_sha


async def test_csv_unknown_anchor_returns_404(client, clean_anchor_state):
    r = await client.get("/ledger/public.csv?anchor_id=999")
    assert r.status_code == 404


async def test_csv_default_returns_current_state(client, clean_anchor_state):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await append_entry(
            conn,
            object_hash="obj-x",
            category="utility",
            amount_pence=500,
            settled_by_hash="s-x",
        )
    r = await client.get("/ledger/public.csv")
    assert r.status_code == 200
    assert b"obj-x" in r.content

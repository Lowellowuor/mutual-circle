"""notify() writes one outbox row per requested channel."""
import uuid

import pytest_asyncio

from mtc.db.main import get_pool
from mtc.notifications.service import notify


@pytest_asyncio.fixture
async def clean_notify_state():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE outbox, notifications RESTART IDENTITY CASCADE"
        )
    yield


async def _count_topic(conn, topic: str, idem_prefix: str) -> int:
    return await conn.fetchval(
        "SELECT COUNT(*) FROM outbox WHERE topic = $1 AND idempotency_key LIKE $2",
        topic,
        idem_prefix + "%",
    )


async def test_sms_only_writes_one_row(clean_notify_state):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await notify(
            conn, "tok_sms_only", None, "pool_submitted",
            {"ref": "REF-123"}, phone="+254700000001", channels=["sms"],
        )
        n_sms = await _count_topic(conn, "sms_delivery", "sms:")
        n_wa = await _count_topic(conn, "whatsapp_send", "whatsapp:")
    assert n_sms == 1
    assert n_wa == 0


async def test_whatsapp_only_writes_one_row(clean_notify_state):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await notify(
            conn, "tok_wa_only", None, "pool_submitted",
            {"ref": "REF-456"}, phone="+254700000002", channels=["whatsapp"],
        )
        n_sms = await _count_topic(conn, "sms_delivery", "sms:")
        n_wa = await _count_topic(conn, "whatsapp_send", "whatsapp:")
    assert n_sms == 0
    assert n_wa == 1


async def test_both_channels_writes_two_rows(clean_notify_state):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await notify(
            conn, "tok_both", None, "pool_submitted",
            {"ref": "REF-789"}, phone="+254700000003",
            channels=["sms", "whatsapp"],
        )
        n_sms = await _count_topic(conn, "sms_delivery", "sms:")
        n_wa = await _count_topic(conn, "whatsapp_send", "whatsapp:")
    assert n_sms == 1
    assert n_wa == 1


async def test_no_phone_skips_enqueue(clean_notify_state):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await notify(
            conn, "tok_no_phone", None, "pool_submitted",
            {"ref": "REF-000"}, phone=None, channels=["sms", "whatsapp"],
        )
        n_sms = await _count_topic(conn, "sms_delivery", "sms:")
        n_wa = await _count_topic(conn, "whatsapp_send", "whatsapp:")
    assert n_sms == 0
    assert n_wa == 0

"""Channel abstraction tests. No DB, no network, no provider."""
import time
from dataclasses import FrozenInstanceError

import pytest

from mtc.channel.base import (
    ChannelAdapter,
    ChannelError,
    ChannelKind,
    ChannelMessage,
    ChannelRegistry,
    ChannelResult,
)
from mtc.channel.session import MemorySessionStore, SessionData


def test_channel_message_is_frozen():
    msg = ChannelMessage(
        channel=ChannelKind.SMS,
        recipient_hash="tok-abc",
        template="otp",
        params={"code": "123456"},
        idempotency_key="idem-1",
    )
    with pytest.raises(FrozenInstanceError):
        msg.template = "changed"  # type: ignore[misc]


def test_channel_message_defaults():
    msg = ChannelMessage(
        channel=ChannelKind.WHATSAPP,
        recipient_hash="tok-abc",
        template="receipt",
    )
    assert msg.params == {}
    assert msg.idempotency_key == ""


def test_channel_error_carries_kind_and_retry():
    err = ChannelError(ChannelKind.WHATSAPP, "rate limited", retryable=True)
    assert err.channel == ChannelKind.WHATSAPP
    assert err.retryable is True
    assert "whatsapp" in str(err).lower()


def test_channel_result_defaults():
    r = ChannelResult(ok=True)
    assert r.provider_message_id is None
    assert r.error is None
    assert r.retryable is False


def test_registry_empty_raises():
    reg = ChannelRegistry()
    with pytest.raises(ChannelError, match="no adapter registered"):
        reg.get(ChannelKind.SMS)


def test_registry_register_and_get():
    class StubAdapter:
        kind = ChannelKind.SMS

        async def send(self, message, recipient_phone):
            return ChannelResult(ok=True, provider_message_id="stub-1")

    reg = ChannelRegistry()
    adapter = StubAdapter()
    reg.register(adapter)
    assert reg.has(ChannelKind.SMS)
    assert not reg.has(ChannelKind.WHATSAPP)
    assert reg.get(ChannelKind.SMS) is adapter


async def test_memory_session_store_roundtrip():
    store = MemorySessionStore()
    s = SessionData(state="menu", data={"x": 1}, expires_at=time.time() + 60)
    await store.set("k1", s)
    got = await store.get("k1")
    assert got is not None
    assert got.state == "menu"
    assert got.data == {"x": 1}


async def test_memory_session_store_expires():
    store = MemorySessionStore()
    s = SessionData(state="menu", data={}, expires_at=time.time() - 1)
    await store.set("expired", s)
    assert await store.get("expired") is None


async def test_memory_session_store_delete():
    store = MemorySessionStore()
    s = SessionData(state="menu", data={}, expires_at=time.time() + 60)
    await store.set("k1", s)
    await store.delete("k1")
    assert await store.get("k1") is None

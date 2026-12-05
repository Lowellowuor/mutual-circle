"""Dispatcher routes outbox topic -> adapter."""
import pytest

from mtc.channel.base import ChannelKind, ChannelResult
from mtc.channel.registry_default import build_default_registry
from mtc.channel.base import ChannelRegistry
from mtc.outbox.dispatcher import dispatch_outbox_row


class _StubAdapter:
    def __init__(self, kind: ChannelKind, result: ChannelResult):
        self.kind = kind
        self.result = result
        self.calls: list[tuple] = []

    async def send(self, message, recipient_phone):
        self.calls.append((message, recipient_phone))
        return self.result


async def test_dispatches_sms():
    reg = ChannelRegistry()
    stub = _StubAdapter(ChannelKind.SMS, ChannelResult(ok=True, provider_message_id="sm1"))
    reg.register(stub)
    result = await dispatch_outbox_row(
        {"phone": "+254700000000", "message": "hi", "notification_id": "n1"},
        topic="sms_delivery", registry=reg,
    )
    assert result.ok is True
    assert len(stub.calls) == 1
    msg, phone = stub.calls[0]
    assert phone == "+254700000000"
    assert msg.params["message"] == "hi"
    assert msg.channel is ChannelKind.SMS


async def test_dispatches_whatsapp_with_template():
    reg = ChannelRegistry()
    stub = _StubAdapter(ChannelKind.WHATSAPP, ChannelResult(ok=True, provider_message_id="wa1"))
    reg.register(stub)
    result = await dispatch_outbox_row(
        {
            "phone": "+254700000001",
            "template": "otp",
            "params": {"code": "123456"},
            "notification_id": "n2",
        },
        topic="whatsapp_send", registry=reg,
    )
    assert result.ok is True
    msg, phone = stub.calls[0]
    assert msg.template == "otp"
    assert msg.params == {"code": "123456"}
    assert msg.channel is ChannelKind.WHATSAPP


async def test_unknown_topic_raises():
    reg = build_default_registry()
    with pytest.raises(ValueError, match="Unknown outbox topic"):
        await dispatch_outbox_row(
            {"phone": "+254700000000"}, topic="never_seen", registry=reg
        )

"""SMS adapter tests. AT send_sms is mocked - no network."""
from unittest.mock import AsyncMock, patch

import pytest

from mtc.channel.base import ChannelKind, ChannelMessage
from mtc.channel.sms import SmsAdapter


def _msg(body="hello"):
    return ChannelMessage(
        channel=ChannelKind.SMS,
        recipient_hash="tok",
        template="sms_body",
        params={"message": body},
    )


async def test_send_success():
    adapter = SmsAdapter()
    fake = {"ok": True, "message_id": "AT_MSG_1", "status_code": 101}
    with patch("mtc.channel.sms.send_sms", new=AsyncMock(return_value=fake)) as m:
        result = await adapter.send(_msg("hi"), "+254700000000")
    assert result.ok is True
    assert result.provider_message_id == "AT_MSG_1"
    m.assert_awaited_once_with(phone="+254700000000", message="hi")


async def test_send_rejected_maps_to_retryable():
    adapter = SmsAdapter()
    fake = {"ok": False, "error": "invalid number", "status_code": 403}
    with patch("mtc.channel.sms.send_sms", new=AsyncMock(return_value=fake)):
        result = await adapter.send(_msg(), "+254700000000")
    assert result.ok is False
    assert result.retryable is True
    assert "invalid number" in (result.error or "")


async def test_send_runtime_error_is_retryable():
    adapter = SmsAdapter()
    with patch(
        "mtc.channel.sms.send_sms",
        new=AsyncMock(side_effect=RuntimeError("network down")),
    ):
        result = await adapter.send(_msg(), "+254700000000")
    assert result.ok is False
    assert result.retryable is True
    assert "network down" in (result.error or "")


async def test_send_missing_body_fails_fast():
    adapter = SmsAdapter()
    msg = ChannelMessage(
        channel=ChannelKind.SMS, recipient_hash="tok", template="sms_body", params={}
    )
    result = await adapter.send(msg, "+254700000000")
    assert result.ok is False
    assert result.retryable is False
    assert "message" in (result.error or "").lower()

"""WhatsApp adapter unit tests. No network, Twilio client mocked."""
from unittest.mock import MagicMock, patch

import pytest

from mtc.channel.base import ChannelKind, ChannelMessage
from mtc.channel.whatsapp import WhatsAppAdapter, _render_body


def _msg(template="otp", params=None):
    return ChannelMessage(
        channel=ChannelKind.WHATSAPP,
        recipient_hash="tok",
        template=template,
        params=params or {"code": "123456"},
    )


@pytest.fixture
def configured(monkeypatch):
    from mtc.config import settings
    monkeypatch.setattr(settings, "twilio_account_sid", "AC_test")
    monkeypatch.setattr(settings, "twilio_auth_token", "auth_test")
    monkeypatch.setattr(settings, "twilio_whatsapp_from", "whatsapp:+14155238886")
    monkeypatch.setattr(settings, "twilio_template_otp", "")
    monkeypatch.setattr(settings, "twilio_template_request_submitted", "")
    monkeypatch.setattr(settings, "twilio_template_request_fulfilled", "")
    monkeypatch.setattr(settings, "twilio_template_donation_receipt", "")
    return settings


def test_render_body_otp():
    assert "123456" in _render_body(_msg("otp", {"code": "123456"}))


def test_render_body_fallback():
    body = _render_body(_msg("unknown_template", {}))
    assert "unknown_template" in body


async def test_adapter_rejects_when_unconfigured(monkeypatch):
    from mtc.config import settings
    monkeypatch.setattr(settings, "twilio_account_sid", "")
    monkeypatch.setattr(settings, "twilio_auth_token", "")
    result = await WhatsAppAdapter().send(_msg(), "+254700000000")
    assert result.ok is False
    assert "not configured" in (result.error or "").lower()


async def test_adapter_sends_free_form_body(configured):
    adapter = WhatsAppAdapter()
    fake_msg = MagicMock(sid="SM_test_1")
    fake_client = MagicMock()
    fake_client.messages.create.return_value = fake_msg
    with patch("twilio.rest.Client", return_value=fake_client):
        result = await adapter.send(_msg(), "+254700000000")
    assert result.ok is True
    assert result.provider_message_id == "SM_test_1"
    call_kwargs = fake_client.messages.create.call_args.kwargs
    assert call_kwargs["to"] == "whatsapp:+254700000000"
    assert call_kwargs["from_"] == "whatsapp:+14155238886"
    assert "123456" in call_kwargs["body"]


async def test_adapter_uses_template_when_configured(configured, monkeypatch):
    monkeypatch.setattr(configured, "twilio_template_otp", "HX_test_otp")
    adapter = WhatsAppAdapter()
    fake_msg = MagicMock(sid="SM_test_2")
    fake_client = MagicMock()
    fake_client.messages.create.return_value = fake_msg
    with patch("twilio.rest.Client", return_value=fake_client):
        result = await adapter.send(_msg("otp", {"code": "654321"}), "+254700000000")
    assert result.ok is True
    call_kwargs = fake_client.messages.create.call_args.kwargs
    assert call_kwargs["content_sid"] == "HX_test_otp"
    assert "654321" in call_kwargs["content_variables"]
    assert "body" not in call_kwargs


async def test_adapter_maps_twilio_error_to_retryable(configured):
    adapter = WhatsAppAdapter()
    fake_client = MagicMock()
    fake_client.messages.create.side_effect = _FakeTwilioError(503)
    with patch("twilio.rest.Client", return_value=fake_client):
        result = await adapter.send(_msg(), "+254700000000")
    assert result.ok is False
    assert result.retryable is True


async def test_adapter_maps_4xx_to_non_retryable(configured):
    adapter = WhatsAppAdapter()
    fake_client = MagicMock()
    fake_client.messages.create.side_effect = _FakeTwilioError(400)
    with patch("twilio.rest.Client", return_value=fake_client):
        result = await adapter.send(_msg(), "+254700000000")
    assert result.ok is False
    assert result.retryable is False


class _FakeTwilioError(Exception):
    def __init__(self, status):
        super().__init__(f"Twilio error {status}")
        self.status = status

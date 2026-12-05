"""Default channel registry for production.

Both SMS and WhatsApp are registered unconditionally. Whether a channel
is *usable* depends on its adapter's config (WhatsApp needs Twilio creds).
The worker will log a warning and mark the outbox row for retry when a
channel is configured but unreachable, which is correct behavior.

Tests build their own registries with stub adapters, so this module
stays a thin wiring layer with no test-specific hooks.
"""
from __future__ import annotations

from mtc.channel.base import ChannelKind, ChannelRegistry
from mtc.channel.sms import SmsAdapter
from mtc.channel.whatsapp import WhatsAppAdapter


def build_default_registry() -> ChannelRegistry:
    registry = ChannelRegistry()
    registry.register(SmsAdapter())
    registry.register(WhatsAppAdapter())
    return registry


# Module-level convenience for worker use. Built once at import time;
# adapters are stateless so this is safe for the current worker loop.
_default: ChannelRegistry | None = None


def get_default_registry() -> ChannelRegistry:
    global _default
    if _default is None:
        _default = build_default_registry()
    return _default

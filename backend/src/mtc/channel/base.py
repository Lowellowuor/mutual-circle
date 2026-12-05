"""Unified channel abstraction for SMS, WhatsApp, and USSD.

Every outbound notification flows through ChannelMessage. Every channel
implements ChannelAdapter. The channel package must never import from
routes or notifications - the dependency direction is one-way.

Design constraint: business logic stays in the service layer. Channels
only handle wire format, provider auth, and error mapping. If you find
yourself writing `if channel == "ussd": ...` inside a service function,
that logic belongs in an adapter instead.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


class ChannelKind(str, enum.Enum):
    SMS = "sms"
    WHATSAPP = "whatsapp"
    USSD = "ussd"


@dataclass(frozen=True, slots=True)
class ChannelMessage:
    """A single outbound message on any channel.

    ``template`` is the logical message kind (e.g. "otp", "locker_pin",
    "request_submitted"). Channel adapters translate it to the provider's
    template name and parameters.

    ``recipient_hash`` is the HMAC token, never a raw phone. The adapter
    that actually dispatches will receive the decrypted phone separately
    and must never log it.
    """
    channel: ChannelKind
    recipient_hash: str
    template: str
    params: dict[str, Any] = field(default_factory=dict)
    idempotency_key: str = ""


@dataclass(frozen=True, slots=True)
class ChannelResult:
    """Outcome of one send attempt."""
    ok: bool
    provider_message_id: str | None = None
    error: str | None = None
    retryable: bool = False


class ChannelError(Exception):
    """Raised when an adapter cannot send. Wraps a provider error."""

    def __init__(self, channel: ChannelKind, message: str, retryable: bool = False):
        super().__init__(f"[{channel.value}] {message}")
        self.channel = channel
        self.retryable = retryable


@runtime_checkable
class ChannelAdapter(Protocol):
    """Contract every channel implements.

    Adapters receive the raw phone at send time (already decrypted by the
    caller). They must never log it and must never write it to storage.
    """

    kind: ChannelKind

    async def send(
        self, message: ChannelMessage, recipient_phone: str
    ) -> ChannelResult:
        ...


class ChannelRegistry:
    """Maps ChannelKind to its adapter. Outbox worker uses this to route."""

    def __init__(self) -> None:
        self._adapters: dict[ChannelKind, ChannelAdapter] = {}

    def register(self, adapter: ChannelAdapter) -> None:
        self._adapters[adapter.kind] = adapter

    def get(self, kind: ChannelKind) -> ChannelAdapter:
        adapter = self._adapters.get(kind)
        if adapter is None:
            raise ChannelError(kind, "no adapter registered")
        return adapter

    def has(self, kind: ChannelKind) -> bool:
        return kind in self._adapters

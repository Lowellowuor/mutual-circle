"""Session store for USSD state machines and multi-step SMS flows.

Production uses Redis. Tests and single-process dev can use
MemorySessionStore. The interface is deliberately small: get, set,
delete, with TTL. That is the entire surface USSD needs.

RedisSessionStore is added in Phase B when Redis is deployed.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(slots=True)
class SessionData:
    state: str
    data: dict[str, Any]
    expires_at: float

    def is_expired(self, now: float | None = None) -> bool:
        return (now if now is not None else time.time()) >= self.expires_at


class SessionStore(Protocol):
    """Interface. Implementations: MemorySessionStore (tests), RedisSessionStore (prod)."""

    async def get(self, key: str) -> SessionData | None: ...
    async def set(self, key: str, session: SessionData) -> None: ...
    async def delete(self, key: str) -> None: ...


class MemorySessionStore:
    """In-process store. Not shared across workers. For tests and single-worker dev."""

    def __init__(self) -> None:
        self._store: dict[str, SessionData] = {}

    async def get(self, key: str) -> SessionData | None:
        session = self._store.get(key)
        if session is None:
            return None
        if session.is_expired():
            del self._store[key]
            return None
        return session

    async def set(self, key: str, session: SessionData) -> None:
        self._store[key] = session

    async def delete(self, key: str) -> None:
        self._store.pop(key, None)

    def clear(self) -> None:
        self._store.clear()

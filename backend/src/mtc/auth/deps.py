"""FastAPI dependencies -- session lookup, roles, CSRF and MFA enforcement.

Two kinds of staff session reach the same routes:

  console  httpOnly cookie, individual account, always MFA-verified
  legacy   bearer JWT from a shared ID + PIN, development and test only
"""

from collections.abc import Awaitable, Callable

import asyncpg
from fastapi import Depends, Header, HTTPException, Request

from mtc.auth import console_session
from mtc.auth.session import verify_session_token
from mtc.config import settings
from mtc.db.main import get_conn

_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def check_origin(request: Request) -> None:
    """Refuse a browser request sent from any page other than the console."""
    origin = request.headers.get("origin")
    if origin is not None and origin not in settings.console_origins():
        raise HTTPException(403, "Origin not allowed")


async def _legacy_session(conn: asyncpg.Connection, authorization: str) -> dict:
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing or malformed Authorization header")
    session = await verify_session_token(conn, authorization[7:].strip())
    if session is None:
        raise HTTPException(401, "Invalid or expired session")
    if not settings.legacy_staff_logins_allowed():
        if not session.get("mfa_verified"):
            raise HTTPException(
                403, "TOTP MFA enrollment and verification required in production"
            )
        raise HTTPException(403, "Shared staff logins are disabled here")
    return {**session, "kind": "legacy", "roles": [session["role"]]}


async def get_console_session(
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
) -> dict:
    """A signed-in person (cookie only), with CSRF checked on every write."""
    cookie = request.cookies.get(console_session.COOKIE_NAME)
    session = await console_session.verify(conn, cookie) if cookie else None
    if cookie is None or session is None:
        raise HTTPException(401, "Invalid or expired session")
    if request.method not in _SAFE_METHODS:
        check_origin(request)
        if not console_session.csrf_matches(
            cookie, request.headers.get(console_session.CSRF_HEADER)
        ):
            raise HTTPException(403, "Missing or invalid CSRF token")
    return session


async def get_current_session(
    request: Request,
    authorization: str | None = Header(None, alias="Authorization"),
    conn: asyncpg.Connection = Depends(get_conn),
) -> dict:
    if authorization is not None:
        return await _legacy_session(conn, authorization)
    return await get_console_session(request, conn)


def _role_dependency(
    roles: tuple[str, ...], get_session: Callable[..., Awaitable[dict]]
) -> Callable[..., Awaitable[dict]]:
    async def dep(session: dict = Depends(get_session)) -> dict:
        acting = next((r for r in roles if r in session["roles"]), None)
        if acting is None:
            needed = " or ".join(f"'{r}'" for r in roles)
            raise HTTPException(403, f"Role {needed} required for this endpoint")
        if settings.environment == "production" and not session.get("mfa_verified"):
            raise HTTPException(
                403,
                "TOTP MFA enrollment and verification required in production",
            )
        # `role` becomes the capacity this person is acting in.
        return {**session, "role": acting}

    return dep


def require_role(role: str) -> Callable[..., Awaitable[dict]]:
    return _role_dependency((role,), get_current_session)


def require_any_role(*roles: str) -> Callable[..., Awaitable[dict]]:
    """Allow any of `roles`; list the role to act as first."""
    return _role_dependency(roles, get_current_session)


def require_console_role(*roles: str) -> Callable[..., Awaitable[dict]]:
    """Like require_any_role, but only for individual accounts."""
    return _role_dependency(roles, get_console_session)

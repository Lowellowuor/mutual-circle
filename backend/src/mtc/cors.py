"""Two CORS policies: the public site, and the staff console.

Staff routes answer cross-origin requests only from CONSOLE_ORIGIN. Public
routes keep the site's own origins and also accept the console, which reads
the public ledger.
"""

import re

from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from mtc.config import settings

STAFF_PREFIXES = (
    "/staff",
    "/admin",
    "/fulfilment",
    "/audit",
    "/enrolment",
    "/console",
)

PUBLIC_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)
PUBLIC_ORIGIN_REGEX = (
    r"^(https://lowellowuor\.github\.io|http://(localhost|127\.0\.0\.1)(:\d+)?)$"
)
_public_origin = re.compile(PUBLIC_ORIGIN_REGEX)


def is_staff_path(path: str) -> bool:
    path = path.removeprefix("/api/v1")
    return any(path == p or path.startswith(p + "/") for p in STAFF_PREFIXES)


def origin_allowed(path: str, origin: str) -> bool:
    if origin in settings.console_origins():
        return True
    if is_staff_path(path):
        return False
    return origin in PUBLIC_ORIGINS or _public_origin.fullmatch(origin) is not None


class _ConsoleCORS(CORSMiddleware):
    def is_allowed_origin(self, origin: str) -> bool:
        return origin in settings.console_origins()


class _PublicCORS(CORSMiddleware):
    def is_allowed_origin(self, origin: str) -> bool:
        return origin in settings.console_origins() or super().is_allowed_origin(origin)


class RouteCORSMiddleware:
    """Pick the CORS policy by path."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.staff = _ConsoleCORS(
            app,
            allow_origins=(),
            allow_credentials=True,
            allow_methods=("GET", "POST", "PATCH", "DELETE"),
            allow_headers=("Authorization", "Content-Type", "X-CSRF-Token"),
            expose_headers=("Content-Disposition",),
        )
        self.public = _PublicCORS(
            app,
            allow_origins=PUBLIC_ORIGINS,
            allow_origin_regex=PUBLIC_ORIGIN_REGEX,
            allow_credentials=True,
            allow_methods=("*",),
            allow_headers=("*",),
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        policy = self.staff if is_staff_path(scope["path"]) else self.public
        await policy(scope, receive, send)

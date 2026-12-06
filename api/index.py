import sys
import os

# Add the backend 'src' folder to the Python path
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "backend", "src"))

from mtc.main import app as fastapi_app

async def app(scope, receive, send):
    """ASGI wrapper.

    Vercel rewrites /api/(.*) to this function, so the original request path
    arrives intact. Two groups of routes expect different path shapes:

    - Legacy routes (registered directly on `app` with no /api prefix, e.g.
      app.get("/health"), ledger_router with prefix="/ledger") expect the
      /api prefix to be stripped.
    - The v1 router (api_v1.py, prefix="/api/v1") expects the /api prefix
      to be preserved.

    So: strip /api for everything EXCEPT /api/v1/*.
    """
    if scope["type"] in ("http", "websocket"):
        path = scope.get("path", "")
        # Preserve /api/v1/* intact for the versioned router
        if not path.startswith("/api/v1"):
            if path.startswith("/api"):
                scope = dict(scope)
                new_path = path[4:] or "/"
                scope["path"] = new_path
                scope["raw_path"] = new_path.encode("utf-8")
    await fastapi_app(scope, receive, send)
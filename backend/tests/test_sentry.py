"""Sentry: starts when configured, says so when it cannot, sends no personal data."""

import gzip
import json
import logging
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import sentry_sdk
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from sentry_sdk.transport import Transport

from mtc import main
from mtc.config import settings
from mtc.observability.sentry import start_if_configured, start_sentry

DSN = "https://publickey@errors.invalid/1"
BACKEND = Path(__file__).resolve().parents[1]
WORKER = [str(BACKEND / "scripts" / "run_worker.py"), "--once"]


@pytest.fixture(autouse=True)
def _sentry_off_afterwards():
    yield
    sentry_sdk.init()  # no DSN: off again for the other tests


class _Kept(Transport):
    """Keeps events instead of sending them."""

    def __init__(self):
        super().__init__()
        self.events: list[dict] = []

    def capture_envelope(self, envelope):
        if event := envelope.get_event():
            self.events.append(event)


def _start(monkeypatch, caplog, dsn: str) -> str:
    monkeypatch.setattr(settings, "sentry_dsn", dsn)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="mtc.test"):
        start_if_configured(logging.getLogger("mtc.test"))
    return caplog.text


def test_without_a_dsn_nothing_starts(monkeypatch, caplog):
    assert _start(monkeypatch, caplog, "") == ""
    assert not sentry_sdk.get_client().is_active()


def test_with_a_dsn_sentry_really_starts(monkeypatch, caplog):
    text = _start(monkeypatch, caplog, DSN)
    assert "Sentry error reports are on" in text
    assert "could not start" not in text
    assert sentry_sdk.get_client().is_active()


def test_a_bad_dsn_is_a_clear_warning_and_not_a_crash(monkeypatch, caplog):
    text = _start(monkeypatch, caplog, "https://secret-part/not-a-dsn")
    assert "WARNING" in text
    assert "SENTRY_DSN is set but Sentry could not start" in text
    assert "secret-part" not in text


def test_a_missing_package_is_a_clear_warning_and_not_a_crash(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "sentry_sdk", None)  # import now fails
    text = _start(monkeypatch, caplog, DSN)
    assert "WARNING" in text
    assert "SENTRY_DSN is set but Sentry could not start" in text
    assert "ModuleNotFoundError" in text


async def test_an_error_is_reported_once_without_personal_data():
    kept = _Kept()
    start_sentry(DSN, "test", transport=kept)
    app = FastAPI()
    app.add_exception_handler(Exception, main.unhandled_exception_handler)

    @app.post("/boom/{item}")
    async def boom(item: str, request: Request):
        body = await request.json()
        raise RuntimeError(
            f"failed for {body['phone']} code {body['code']} {body['email']}"
            f"\nDETAIL:  Failing row contains ({body['nickname']})."
        )

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/boom/7?phone=254712000001",
            headers={"X-Token": "abcdef0123456789", "X-Donor-Session": "donor-session"},
            json={
                "phone": "+254712000001",
                "code": "246810",
                "pin": "8642",
                "email": "me@example.com",
                "nickname": "Amani",
            },
        )
    assert r.status_code == 500
    [event] = kept.events
    assert event["exception"]["values"][-1]["type"] == "RuntimeError"
    assert event["request"] == {"method": "POST", "url": "http://test/boom/7"}
    # An ERROR log on its own is reported too, also cleaned.
    logging.getLogger("mtc.test").error("refund needed for %s", "+254712000001")
    assert len(kept.events) == 2
    assert "refund needed for" in json.dumps(kept.events[1]["logentry"])
    sent = json.dumps(kept.events, default=str)
    for private in (
        "254712000001",
        "246810",
        "8642",
        "abcdef0123456789",
        "donor-session",
        "me@example.com",
        "Amani",
    ):
        assert private not in sent, private


def _run(tmp_path, args: list[str], dsn: str) -> subprocess.CompletedProcess:
    """Run a real process, away from any local .env, with no database to reach."""
    return subprocess.run(
        [sys.executable, *args],
        cwd=tmp_path,
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "PYTHONPATH": str(BACKEND / "src"),
            "DATABASE_URL_MAIN": "postgresql://app:secret-pw@127.0.0.1:1/none",
            "SENTRY_DSN": dsn,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize("args", [["-c", "import mtc.main"], WORKER], ids=["api", "worker"])
def test_the_api_and_the_worker_both_warn_about_a_bad_dsn(tmp_path, args):
    log = _run(tmp_path, args, "https://secret-part/not-a-dsn").stderr
    assert log.count("SENTRY_DSN is set but Sentry could not start (BadDsn)") == 1
    assert "secret-part" not in log


def test_a_worker_crash_is_reported_before_the_process_ends(tmp_path):
    """The real worker, sending to a stand-in for Sentry on this machine."""
    received: list[bytes] = []

    class FakeSentry(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            enc = (self.headers.get("Content-Encoding") or "").lower()
            print(f"Sentry POST: Content-Encoding={enc!r} len={len(body)}", file=sys.stderr)
            if "gzip" in enc:
                body = gzip.decompress(body)
            elif "br" in enc or "brotli" in enc:
                import brotli
                body = brotli.decompress(body)
            elif "deflate" in enc:
                import zlib
                body = zlib.decompress(body)
            received.append(body)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), FakeSentry)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        r = _run(tmp_path, WORKER, f"http://publickey@127.0.0.1:{server.server_port}/1")
    finally:
        server.shutdown()
        server.server_close()
    assert r.returncode != 0  # no database
    assert "Sentry error reports are on" in r.stderr
    [report] = received
    assert b"ConnectionRefusedError" in report
    assert b"secret-pw" not in report
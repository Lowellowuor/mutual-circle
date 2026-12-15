"""Which IP address a request counts as, and that every route uses the same answer."""

import logging
import re
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

import mtc.main
from mtc.config import settings
from mtc.crypto import hash_phone
from mtc.db.main import get_pool
from mtc.main import app
from mtc.rate_limit.counter import MAX_IP_REQS_PER_DAY
from mtc.utils import client_ip
from mtc.utils.client_ip import get_client_ip, ip_group

STRANGER, PROXY, VISITOR = "198.51.100.9", "10.8.0.1", "203.0.113.7"


def seen(peer, *headers):
    raw = [(k.lower().encode(), v.encode()) for k, v in headers]
    scope = {"type": "http", "headers": raw, "client": (peer, 1) if peer else None}
    return get_client_ip(Request(scope))


def xff(value):
    return ("X-Forwarded-For", value)


@pytest.fixture
def trust(monkeypatch):
    def _set(value):
        monkeypatch.setattr(settings, "trusted_proxies", value)

    _set("")
    return _set


EVERY_HEADER = (
    xff("1.2.3.4"),
    ("X-Real-IP", "1.2.3.4"),
    ("Forwarded", "for=1.2.3.4"),
    ("CF-Connecting-IP", "1.2.3.4"),
    ("Fly-Client-IP", "1.2.3.4"),
)


def test_nothing_is_trusted_by_default(trust):
    assert type(settings).model_fields["trusted_proxies"].default == ""
    for peer in (STRANGER, "127.0.0.1", "10.0.0.1"):
        assert seen(peer, *EVERY_HEADER) == peer


def test_an_untrusted_peer_cannot_name_another_address(trust):
    trust(f"{PROXY}, 172.16.0.0/12")
    assert seen(STRANGER, *EVERY_HEADER) == STRANGER
    assert seen(STRANGER, xff(PROXY)) == STRANGER


def test_a_trusted_proxy_is_believed(trust):
    for value in (PROXY, "10.8.0.0/16", f" 192.0.2.1 ,{PROXY},"):
        trust(value)
        assert seen(PROXY, xff(VISITOR)) == VISITOR


def test_only_x_forwarded_for_is_read_even_from_a_trusted_proxy(trust):
    trust(PROXY)
    assert seen(PROXY, *EVERY_HEADER[1:]) == PROXY


@pytest.mark.parametrize(
    ("chain", "expected"),
    [
        ((f"1.2.3.4, {VISITOR}",), VISITOR),  # the visitor wrote the first one
        ((f"1.2.3.4, {VISITOR}, 172.16.5.5",), VISITOR),  # through two proxies of ours
        ((f"10.8.0.9, {VISITOR}",), VISITOR),  # pretending to be one of ours
        (("1.2.3.4", VISITOR), VISITOR),  # sent as two headers
        ((f"{VISITOR}:51234",), VISITOR),
        (("[2001:db8::7]:443",), "2001:db8::7"),
        ((f"::ffff:{VISITOR}",), VISITOR),
        ((f"{VISITOR}, nonsense",), PROXY),  # not something our proxy would write
        ((f"{VISITOR}, , 172.16.5.5",), "172.16.5.5"),
        (("",), PROXY),
        (("172.16.5.5",), "172.16.5.5"),  # one of our own machines
    ],
)
def test_the_right_most_address_that_is_not_ours(trust, chain, expected):
    trust(f"{PROXY}, 172.16.0.0/12, 10.8.0.9")
    assert seen(PROXY, *(xff(c) for c in chain)) == expected


def test_ipv6_proxies_and_mapped_addresses(trust):
    trust(f"{PROXY}, fd00::/8")
    assert seen("fd00::1", xff(VISITOR)) == VISITOR
    assert seen(f"::ffff:{PROXY}", xff(VISITOR)) == VISITOR


def test_no_peer_address(trust):
    trust(PROXY)
    assert seen(None, xff(VISITOR)) == "unknown"


@pytest.mark.parametrize("bad", ["*", "0.0.0.0/0", "::/0", "proxy.example.org", "10.0.0.0/99"])
def test_a_doubtful_setting_stops_startup(trust, bad):
    trust(f"{PROXY},{bad}")
    with pytest.raises(ValueError, match="TRUSTED_PROXIES"):
        mtc.main._check_proxy_config()


def test_startup_warns_when_the_setting_may_be_missing(trust, monkeypatch, caplog):
    def warnings():
        caplog.clear()
        mtc.main._check_proxy_config()
        return caplog.text

    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "")
    assert warnings() == ""
    monkeypatch.setattr(settings, "environment", "production")
    assert "TRUSTED_PROXIES is empty" in warnings()
    trust(PROXY)
    assert warnings() == ""
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    assert "--no-proxy-headers" in warnings()


def test_an_ignored_proxy_is_named_once_in_the_log(trust, monkeypatch, caplog):
    monkeypatch.setattr(client_ip, "_warned", False)
    with caplog.at_level(logging.WARNING):
        seen(PROXY, xff(VISITOR))
        seen(STRANGER, xff(VISITOR))
    assert caplog.text.count("TRUSTED_PROXIES") == 1
    assert PROXY in caplog.text
    assert VISITOR not in caplog.text


def test_one_ipv6_customer_is_one_caller():
    assert ip_group("2001:db8:1:2::1") == ip_group("2001:db8:1:2:ffff::9") == "2001:db8:1:2::/64"
    assert ip_group("2001:db8:1:3::1") != ip_group("2001:db8:1:2::1")
    assert ip_group(VISITOR) == VISITOR
    assert ip_group("unknown") == "unknown"


def test_no_other_code_reads_an_address():
    """A second way of doing it is how the limits came to disagree."""
    src = Path(mtc.main.__file__).parent
    pattern = re.compile(r"client\.host|\.client\b(?=\s*(if|and|\[))|x-forwarded-for|x-real-ip", re.IGNORECASE)
    found = [
        f"{p.relative_to(src)}:{n}"
        for p in src.rglob("*.py")
        if p.name != "client_ip.py"
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line) and "logger" not in line and not line.strip().startswith(("#", '"'))
    ]
    assert found == []


# ── Through the API ───────────────────────────────────────────────────────


async def call(method, path, peer, forwarded, **kw):
    transport = ASGITransport(app=app, client=(peer, 1234))
    headers = {"X-Forwarded-For": forwarded, "X-Real-IP": forwarded, **kw.pop("headers", {})}
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, headers=headers, **kw)


@pytest_asyncio.fixture
async def conn(trust):
    ours = "token_hash LIKE 'IP:198.51.100.%' OR token_hash LIKE 'IP:203.0.113.%' OR token_hash LIKE 'IP:10.8.0.%'"
    scopes = "scope_key LIKE '%_login_ip:%' OR scope_key LIKE '%_LOGIN_ID:NOBODY%' OR scope_key ILIKE '%nobody@example.org%'"
    phones = [hash_phone(f"+2547005500{n:02d}") for n in range(100)]
    pool = await get_pool()
    async with pool.acquire() as c:
        for _ in range(2):
            await c.execute(f"DELETE FROM rate_counters WHERE {ours}")
            await c.execute(f"DELETE FROM pin_lockouts WHERE {scopes}")
            await c.execute("DELETE FROM phone_code_limits WHERE phone_hash = ANY($1::text[])", phones)
            if _ == 0:
                yield c


async def counted(conn, endpoint):
    rows = await conn.fetch(
        "SELECT token_hash, request_count FROM rate_counters WHERE token_hash LIKE 'IP:%:' || $1"
        " AND (token_hash LIKE 'IP:198.51%' OR token_hash LIKE 'IP:203.0%' OR token_hash LIKE 'IP:10.8%')",
        endpoint,
    )
    return {r["token_hash"].split(":")[1]: r["request_count"] for r in rows}


def verify_code(n, peer, forwarded, path="/tokens/otp/verify"):
    body = {"phone": f"+2547005500{n:02d}", "code": "111111"}
    return call("POST", path, peer, forwarded, json=body)


@pytest.mark.parametrize("path", ["/tokens/otp/verify", "/donor-auth/otp/verify"])
async def test_changing_the_header_does_not_avoid_the_code_limit(conn, path):
    limit = MAX_IP_REQS_PER_DAY["otp_verify"]
    for n in range(limit):
        assert (await verify_code(n, STRANGER, f"203.0.113.{n}", path)).status_code == 401
    assert (await verify_code(limit, STRANGER, "203.0.113.200", path)).status_code == 429
    assert await counted(conn, "otp_verify") == {STRANGER: limit}


async def test_behind_a_trusted_proxy_each_visitor_has_their_own_limit(conn, trust):
    trust("10.8.0.0/16")
    for n in range(3):
        await verify_code(n, PROXY, f"1.2.3.{n}, {VISITOR}")
    await verify_code(4, PROXY, "203.0.113.8")
    assert await counted(conn, "otp_verify") == {VISITOR: 3, "203.0.113.8": 1}


async def test_sms_and_ussd_allow_list(conn, trust, monkeypatch):
    """A made-up first address used to be enough to get in."""
    monkeypatch.setattr(settings, "at_allowed_ips", VISITOR)
    monkeypatch.setattr(settings, "at_webhook_secret", "")

    def sms(peer, forwarded):
        return call("POST", "/sms", peer, forwarded, data={"from": "+254700550001", "text": "HELP"})

    assert (await sms(STRANGER, VISITOR)).status_code == 403
    trust(PROXY)
    assert (await sms(STRANGER, VISITOR)).status_code == 403
    assert (await sms(PROXY, f"{VISITOR}, {STRANGER}")).status_code == 403
    assert (await sms(PROXY, VISITOR)).status_code == 200


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/console/auth/login",
         {"identifier": "nobody@example.org", "password": "Wrong-Password-11", "totp_code": "000000"}),
        ("/staff/login", {"role": "audit", "staff_id": "NOBODY", "pin": "0000"}),
    ],
)  # fmt: skip
async def test_staff_sign_in_lockout(conn, path, body):
    """Wrong tries from one machine lock it out, whatever it says it is."""
    for n in range(5):
        person = {k: v.replace("obody", f"obody{n}").replace("OBODY", f"OBODY{n}") if k in ("identifier", "staff_id") else v
                  for k, v in body.items()}  # fmt: skip
        r = await call("POST", path, STRANGER, f"203.0.113.{n}", json=person,
                       headers={"Origin": "http://localhost:5180"})  # fmt: skip
        assert r.status_code == 401, r.text
    r = await call("POST", path, STRANGER, "203.0.113.99", json=body,
                   headers={"Origin": "http://localhost:5180"})  # fmt: skip
    assert r.status_code == 429, r.text
    await conn.execute("DELETE FROM pin_lockouts WHERE scope_key ILIKE '%nobody%'")

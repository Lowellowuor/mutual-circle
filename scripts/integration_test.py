"""End-to-end check against a backend and database made for this run only.

Start it with integration-test.sh (Linux, macOS) or integration-test.ps1 (Windows).

It creates a private Postgres server in a temporary folder, applies every
migration, starts the real backend on a free port and talks to it over HTTP.
Nothing outside that folder is read or changed, and it is deleted at the end.

Text messages go to a stand-in for the SMS provider inside this script, which is
how it learns the sign-in codes. Nothing leaves this computer.
"""

import asyncio
import glob
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import asyncpg
import httpx

BACKEND = Path(__file__).resolve().parent.parent / "backend"
WINDOWS = os.name == "nt"
PASSWORD = "Harvest-Lantern-42"
CONSOLE = "http://localhost:5180"
LARGE = 1_200_000  # above the large-payout threshold and the photo-check tier
SMALL = 300_000


class SetupError(Exception):
    """Something on this computer stops the run. Not a failed check."""


# ── The throwaway setup ────────────────────────────────────────────────────


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def postgres_bin() -> Path:
    """The folder with initdb. Set PG_BIN if it is somewhere unusual."""
    places = [os.environ.get("PG_BIN", "")]
    if found := shutil.which("initdb"):
        places.append(str(Path(found).resolve().parent))
    installed = glob.glob("/usr/lib/postgresql/*/bin") + glob.glob(
        r"C:\Program Files\PostgreSQL\*\bin"
    )
    places += sorted(
        installed, key=lambda p: int(re.sub(r"\D", "", Path(p).parent.name) or 0), reverse=True
    )
    places += ["/opt/homebrew/bin", "/usr/local/bin"]
    for place in filter(None, places):
        if (Path(place) / ("initdb.exe" if WINDOWS else "initdb")).exists():
            return Path(place)
    raise SetupError("Postgres server programs not found. Install Postgres 14+ or set PG_BIN.")


def run(*command: str | Path, **options) -> None:
    done = subprocess.run(
        [str(c) for c in command], capture_output=True, text=True, check=False, **options
    )
    if done.returncode:
        raise SetupError(f"{Path(command[0]).name} failed:\n{(done.stdout + done.stderr)[-2000:]}")


class Database:
    def __init__(self, folder: Path):
        self.bin = postgres_bin()
        self.data = folder / "db"
        self.port = free_port()
        self._admin_password, self._password = secrets.token_hex(16), secrets.token_hex(16)
        self.url = f"postgresql://mtc_app:{self._password}@127.0.0.1:{self.port}/mtc_run"
        self.started = False

    async def start(self, folder: Path) -> None:
        password_file = folder / "pw"
        password_file.write_text(self._admin_password)
        run(
            self.bin / "initdb", "-D", self.data, "-U", "postgres", "-A", "scram-sha-256",
            f"--pwfile={password_file}", "--encoding=UTF8", "--locale=C",
        )
        password_file.unlink()
        options = f"-p {self.port} -c listen_addresses=127.0.0.1"
        if not WINDOWS:
            options += f" -c unix_socket_directories={folder}"
        started = self._pg_ctl("-o", options, "-l", folder / "postgres.log", "-w", "start")
        if started.returncode:
            raise SetupError(f"Postgres did not start:\n{(folder / 'postgres.log').read_text()[-2000:]}")
        self.started = True
        admin = await asyncpg.connect(
            user="postgres", password=self._admin_password, host="127.0.0.1",
            port=self.port, database="postgres",
        )  # fmt: skip
        # An ordinary role, like production: row-level security applies to it.
        await admin.execute(f"CREATE ROLE mtc_app LOGIN NOSUPERUSER PASSWORD '{self._password}'")
        await admin.execute("CREATE DATABASE mtc_run OWNER mtc_app")
        await admin.close()

    def stop(self) -> None:
        if self.started:
            self._pg_ctl("-m", "immediate", "stop")

    def _pg_ctl(self, *arguments: object) -> subprocess.CompletedProcess:
        # It leaves the server running behind it, which must not hold our output open.
        return subprocess.run(
            [str(a) for a in (self.bin / "pg_ctl", "-D", self.data, *arguments)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )  # fmt: skip


class SmsProvider:
    """Answers like the real provider and keeps every message."""

    def __init__(self):
        self.sent: list[tuple[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                phone, message = form["to"][0], form["message"][0]
                outer.sent.append((phone, message))
                recipient = {
                    "number": phone, "status": "Success", "statusCode": 101,
                    "messageId": secrets.token_hex(8), "cost": "KES 0",
                }  # fmt: skip
                body = json.dumps({"SMSMessageData": {"Recipients": [recipient]}}).encode()
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def last_to(self, phone: str) -> str:
        return next((text for to, text in reversed(self.sent) if to == phone), "")


def settings_for(folder: Path, database: Database) -> dict[str, str]:
    """Dummy settings only. Nothing from your shell or your .env reaches the backend."""
    names = re.findall(r"^    ([a-z][a-z0-9_]+): ", (BACKEND / "src/mtc/config.py").read_text("utf-8"), re.MULTILINE)
    kept = {k: v for k, v in os.environ.items() if k.lower() not in names and k != "SENTRY_DSN"}
    return kept | {
        "PYTHONPATH": str(BACKEND / "src"),
        "ENVIRONMENT": "development",
        "DATABASE_URL_MAIN": database.url,
        "CONSOLE_ORIGIN": CONSOLE,
        "OTP_REQUIRED": "true",
        "EVIDENCE_STORAGE_DIR": str(folder / "evidence"),
        "AT_ENVIRONMENT": "sandbox",
        "AT_USERNAME": "sandbox",
        "AT_API_KEY": "integration-dummy",
        "PAYSTACK_SECRET_KEY": "",
        **{
            key: secrets.token_hex(24)
            for key in (
                "LEDGER_HMAC_KEY", "TOKEN_HMAC_KEY_CURRENT", "MESSAGING_ENCRYPTION_KEY",
                "JWT_SECRET", "PARTNER_HMAC_KEY",
            )
        },
    }  # fmt: skip


# The backend as it is, except that text messages are posted to our stand-in.
START_BACKEND = """
import sys, uvicorn
import mtc.sms.service as sms
sms._endpoint = lambda: sys.argv[2]
uvicorn.run("mtc.main:app", host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
"""


def start_backend(folder: Path, env: dict[str, str], sms: SmsProvider) -> tuple[subprocess.Popen, str]:
    run(sys.executable, "-m", "alembic", "upgrade", "head", cwd=BACKEND, env=env)
    port = free_port()
    with (folder / "backend.log").open("w") as log:
        process = subprocess.Popen(
            [sys.executable, "-c", START_BACKEND, str(port), sms.url],
            cwd=folder, env=env, stdout=log, stderr=log,
        )  # fmt: skip
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        if process.poll() is not None:
            break
        try:
            if httpx.get(f"{base}/health", timeout=2).status_code == 200:
                return process, base
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    process.kill()
    raise SetupError(f"The backend did not start:\n{(folder / 'backend.log').read_text()[-3000:]}")


# ── Checks ─────────────────────────────────────────────────────────────────


class Checks:
    def __init__(self):
        self.results: list[tuple[str, bool]] = []

    def section(self, title: str) -> None:
        print(f"\n{title}")

    def that(self, name: str, ok: object, detail: object = "") -> None:
        self.results.append((name, bool(ok)))
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
        if not ok and detail != "":
            print(f"        got: {str(detail)[:400]}")

    def reply(self, name: str, r: httpx.Response, status: int = 200, words: str = "") -> dict:
        """The status is as expected, and the reason contains `words`."""
        self.that(
            name,
            r.status_code == status and words.lower() in r.text.lower(),
            f"HTTP {r.status_code} {r.text}",
        )
        try:
            return r.json()
        except ValueError:
            return {}


class Staff:
    """One person signed in to the console, in their own browser."""

    def __init__(self, base: str, name: str):
        self.name = name
        self.email = f"{name.split()[0].lower()}@example.org"
        self.http = httpx.Client(base_url=base, headers={"Origin": CONSOLE}, timeout=20)
        self.secret = ""

    def code(self, ahead: int = 0) -> str:
        from mtc.auth.totp import generate_totp_code

        return generate_totp_code(self.secret, timestamp=time.time() + 30 * ahead)

    def sign_in(self, code: str) -> httpx.Response:
        r = self.http.post(
            "/console/auth/login",
            json={"identifier": self.email, "password": PASSWORD, "totp_code": code},
        )
        if r.status_code == 200:
            # The cookie is Secure and this is plain http, so carry it by hand.
            cookie = r.headers["set-cookie"].split(";", 1)[0]
            self.http.headers.update({"Cookie": cookie, "X-CSRF-Token": r.json()["csrf_token"]})
        return r

    def accept(self, link: str) -> httpx.Response:
        """Set a password and authenticator from an invite link, then sign in."""
        token = link.split("#", 1)[1]
        started = self.http.post("/console/invites/start", json={"token": token, "password": PASSWORD})
        self.secret = started.json()["secret"]
        self.http.post("/console/invites/confirm", json={"token": token, "totp_code": self.code()})
        return self.sign_in(self.code(ahead=1))  # a code works once

    def get(self, path: str, **kw) -> httpx.Response:
        return self.http.get(path, **kw)

    def post(self, path: str, body: dict | None = None) -> httpx.Response:
        return self.http.post(path, json=body or {})


class Partner:
    """Signs each request with the partner's own key."""

    def __init__(self, base: str, created: dict):
        self.base, self.id = base, created["partner_id"]
        self.key_id, self.secret = created["key_id"], created["secret_material"]

    def call(self, method: str, path: str, body: dict | None = None) -> httpx.Response:
        raw = json.dumps(body).encode() if body is not None else b""
        stamp, nonce = str(int(datetime.now(UTC).timestamp())), secrets.token_hex(12)
        signed = f"{method}\n{path}\n{stamp}\n{nonce}\n{hashlib.sha256(raw).hexdigest()}"
        headers = {
            "X-Partner-Id": self.id, "X-Key-Id": self.key_id, "X-Timestamp": stamp,
            "X-Nonce": nonce, "Content-Type": "application/json",
            "X-Signature": hmac.new(self.secret.encode(), signed.encode(), hashlib.sha256).hexdigest(),
        }  # fmt: skip
        return httpx.request(method, self.base + path, content=raw, headers=headers, timeout=20)


def bill_photo() -> bytes:
    """A valid 1x1 PNG, padded with a comment because tiny files are refused."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x00\xdd\x00")
    note = b"Comment\x00" + b"test bill " * 200
    parts = ((b"IHDR", header), (b"tEXt", note), (b"IDAT", pixels), (b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunk(*part) for part in parts)


class Run:
    def __init__(self, base: str, sms: SmsProvider, db: asyncpg.Connection):
        self.base, self.sms, self.db = base, sms, db
        self.web = httpx.Client(base_url=base, timeout=20)
        self.check = Checks()
        self._phones = 0

    # Helpers

    def new_phone(self) -> str:
        self._phones += 1
        return f"+2547000000{self._phones:02d}"

    def sms_code(self, phone: str) -> str:
        found = re.search(r"\b(\d{6})\b", self.sms.last_to(phone))
        return found[1] if found else "000000"

    def requester(self) -> dict[str, str]:
        """Someone asking for help, signed in with an SMS code. Returns their header."""
        phone = self.new_phone()
        self.web.post("/tokens/otp/request", json={"phone": phone})
        r = self.web.post("/tokens/otp/verify", json={"phone": phone, "code": self.sms_code(phone)})
        return {"X-Token": r.json()["token"]}

    def donor(self) -> dict[str, str]:
        phone = self.new_phone()
        self.web.post("/donor-auth/otp/request", json={"phone": phone})
        r = self.web.post("/donor-auth/otp/verify", json={"phone": phone, "code": self.sms_code(phone)})
        return {"X-Donor-Session": r.json()["session_token"]}

    def notified(self, who: dict, template: str, containing: str = "") -> bool:
        notes = self.web.get("/notifications/mine", headers=who).json()["notifications"]
        return any(n["template"] == template and containing in n["content"] for n in notes)

    def pool(self, who: dict, category: str, number: str, amount: int) -> httpx.Response:
        body = {"category": category, "hashed_object_id": number, "amount_pence": amount}
        return self.web.post("/requests/pool", headers=who, json=body)

    def swap(self, who: dict) -> httpx.Response:
        body = {"bundle_category": "Standard Pantry", "locker_location": "Kibera Hub"}
        return self.web.post("/requests/swap", headers=who, json=body)

    def waiting(self, who: Staff, request_id: str) -> dict:
        """What the approval screen shows for this payout."""
        pending = who.get("/admin/payouts/pending").json()["pending"]
        return next((p for p in pending if p["request_id"] == request_id), {})

    # Steps

    async def everything(self) -> Checks:
        await self.staff()
        self.donors()
        await self.large_bill()
        await self.voucher()
        self.swaps()
        await self.pledges()
        await self.public()
        return self.check

    async def staff(self) -> None:
        check = self.check
        check.section("Staff accounts")
        from mtc.auth import accounts
        from mtc.auth.totp import generate_totp_secret

        # What `python -m mtc.cli create-admin` does once it has asked its questions.
        admin = Staff(self.base, "Wanjiru Admin")
        admin.secret = generate_totp_secret()
        await accounts.create_first_admin(
            self.db, display_name=admin.name, email=admin.email, phone=None,
            password=PASSWORD, totp_secret=admin.secret, totp_code=admin.code(),
        )  # fmt: skip
        check.reply("A wrong authenticator code is refused", admin.sign_in("000000"), 401)
        check.reply("The admin signs in", admin.sign_in(admin.code(ahead=1)))

        async def join(name: str, role: str) -> Staff:
            person = Staff(self.base, name)
            invited = admin.post(
                "/console/staff/invites",
                {"display_name": name, "email": person.email, "roles": [role]},
            )
            check.reply(f"{role} is invited and signs in", person.accept(invited.json()["link"]))
            return person

        self.asker = await join("Otieno Asks", "fulfilment")
        self.colleague = await join("Njeri Colleague", "fulfilment")
        self.finance = await join("Achieng Finance", "finance")
        self.auditor = await join("Kamau Audit", "audit")
        enroller = await join("Halima Enrols", "enrolment")

        self.partners = {}
        for partner_id, name, kind in (
            ("KNH", "Kenyatta Hospital", "institution"),
            ("CHUI", "Chui Lockers", "locker"),
            ("NAIVAS", "Naivas Kibera", "retail"),
        ):
            r = enroller.post("/admin/partners", {"partner_id": partner_id, "name": name, "type": kind})
            check.reply(f"Partner {partner_id} is registered", r)
            self.partners[partner_id] = Partner(self.base, r.json())

    def donors(self) -> None:
        check, web = self.check, self.web
        check.section("Donor sign-in and gifts")
        phone = self.new_phone()
        check.reply("A code is sent by SMS", web.post("/donor-auth/otp/request", json={"phone": phone}))
        right = self.sms_code(phone)
        wrong = "111111" if right != "111111" else "222222"
        r = web.post("/donor-auth/otp/verify", json={"phone": phone, "code": wrong})
        check.reply("A wrong code is refused", r, 401)
        r = web.post("/donor-auth/otp/verify", json={"phone": phone, "code": right})
        me = {"X-Donor-Session": check.reply("The right code signs in", r).get("session_token", "")}
        r = web.post("/donor-auth/otp/verify", json={"phone": phone, "code": right})
        check.reply("A code works once", r, 401)
        self.me = me

        gift = {"amount_pence": 7_777, "is_anonymous": True, "opt_in_ledger": False}
        r = web.post("/donations", headers={"X-Donor-Hash": "someone-else"}, json=gift)
        check.that("The old X-Donor-Hash header is not accepted", r.status_code in (401, 422), r.text)

        def give(key: str) -> dict:
            return web.post("/donations", headers={**me, "Idempotency-Key": key}, json=gift).json()

        def gifts() -> list[dict]:
            return web.get("/donations/mine", headers=me).json()["donations"]

        key = secrets.token_hex(16)
        first, repeat = give(key), give(key)
        check.that("Sending a gift twice by accident counts once",
                   first.get("id") and first["id"] == repeat.get("id") and len(gifts()) == 1, (first, repeat))  # fmt: skip
        give(secrets.token_hex(16))
        check.that("A second gift on purpose counts", len(gifts()) == 2, gifts())
        others = web.get("/donations/mine", headers=self.donor()).json()["donations"]
        check.that("Another donor does not see them", others == [], others)

        r = web.post("/donations/profile", headers=me, json={"display_name": "Test Giver", "opt_in_ledger": True})
        check.reply("A donor can choose a public name", r)
        board = web.get("/donations/leaderboard?limit=100").json()["leaderboard"]
        check.that("The name is on the leaderboard", any(d["display_name"] == "Test Giver" for d in board), board)

    async def large_bill(self) -> None:
        check, web = self.check, self.web
        check.section("A large hospital bill, paid directly")
        direct = web.post("/tokens", json={"phone": "+254700000099"})
        check.reply("A requester cannot skip the SMS code", direct, 403)
        who = self.requester()
        bill = check.reply("The bill is sent in", self.pool(who, "hospital_invoice", "INV-2041", LARGE))
        rid = bill["id"]
        check.that("It waits for a check", bill["status"] == "pending_check", bill)
        mine = web.get("/requests/mine", headers=who).json()["requests"]
        check.that("The requester sees it", any(r["id"] == rid for r in mine), mine)
        check.that("They are told it is being checked", self.notified(who, "pool_pending"))
        queue = self.asker.get("/fulfilment/queue").json()["pool"]
        check.that("Fulfilment sees it coming", any(r["id"] == rid for r in queue), queue)

        async def institution(name: str, paybill: str) -> str:
            r = self.asker.post("/admin/institutions", {"name": name, "type": "hospital", "paybill_number": paybill})
            return check.reply(f"{name} is registered", r)["id"]

        hospital = await institution("Kenyatta Hospital", "626088")
        other = await institution("Mbagathi Hospital", "700111")
        ask = f"/admin/payouts/{rid}/request"
        to_hospital = {"method": "settlement", "institution_id": hospital}
        r = self.asker.post(ask, to_hospital)
        check.reply("It cannot be paid before the check", r, 409, "verified")
        todo = self.auditor.get("/audit/ocr-queue").json()["requests"]
        check.that("Audit has it to check", any(r["id"] == rid for r in todo), todo)
        check.reply("Audit verifies it", self.auditor.post(f"/audit/ocr/{rid}/complete"))
        check.that("They are told it is verified", self.notified(who, "verified"))

        ledger_before = web.get("/ledger/public?limit=1").json()["entry_count"]
        dispatch = f"/fulfilment/requests/{rid}/dispatch"
        check.reply("One person alone cannot pay it", self.asker.post(dispatch), 409, "approval")
        check.reply("Asking without a recipient is refused", self.asker.post(ask), 409, "choose")
        check.reply("Asking for the wrong hospital works", self.asker.post(ask, {**to_hospital, "institution_id": other}))
        stale = {"approval_id": self.waiting(self.finance, rid).get("id")}
        r = self.asker.post(ask, to_hospital)
        check.that("Correcting the recipient cancels that", r.json().get("cancelled_earlier_approval"), r.text)

        approve = f"/admin/payouts/{rid}/approve"
        seen = self.waiting(self.finance, rid)
        to = seen.get("recipient") or {}
        check.that(
            "The approver sees the name, paybill, account and amount",
            (to.get("name"), to.get("paybill_number"), to.get("account_number"), seen.get("amount_pence"))
            == ("Kenyatta Hospital", "626088", "INV-2041", LARGE),
            seen,
        )
        now = {"approval_id": seen.get("id")}
        check.reply("Approving the version with the old recipient is refused",
                    self.finance.post(approve, stale), 409, "changed")  # fmt: skip
        check.reply("The person who asked cannot approve", self.asker.post(approve, now), 409, "self-approval")
        check.reply("A large one needs finance or admin", self.colleague.post(approve, now), 409, "finance or admin")
        check.reply("Finance approves, and it is paid", self.finance.post(approve, now))
        check.reply("It cannot be paid twice", self.finance.post(approve, now), 409)

        check.that("They are told it was sent", self.notified(who, "dispatched"))
        ledger = web.get("/ledger/public?limit=20").json()
        check.that("The ledger has one more entry", ledger["entry_count"] == ledger_before + 1, ledger)
        check.that("The ledger chain is unbroken", ledger["chain_ok"] is True, ledger)
        seen_by = self.partners["KNH"].call("GET", "/partners/me/redemptions").json()["redemptions"]
        check.that("The hospital sees the payment", any(r["id"] == rid for r in seen_by), seen_by)
        log = self.auditor.get("/audit/log?limit=200").text
        check.that("The audit log has the request and the approval",
                   f"Approved payout for {rid}" in log and f"Requested payout approval for {rid}" in log)  # fmt: skip

    async def voucher(self) -> None:
        check, web = self.check, self.web
        check.section("A small hospital bill, paid by voucher")
        who = self.requester()
        bill = check.reply("The bill is sent in", self.pool(who, "hospital_invoice", "INV-3077", SMALL))
        rid = bill["id"]
        check.that("It needs a photo first", bill["status"] == "pending_evidence", bill)
        photo = {"file": ("bill.png", bill_photo(), "image/png")}
        check.reply("The photo is uploaded", web.post(f"/requests/pool/{rid}/evidence", headers=who, files=photo))
        photo_back = self.auditor.get(f"/audit/evidence/{rid}/photo")
        check.that("Audit can open the photo", photo_back.status_code == 200, photo_back.status_code)
        check.reply("Audit approves it", self.auditor.post(f"/audit/evidence/{rid}/approve"))

        issue = f"/fulfilment/requests/{rid}/voucher"
        shop = {"partner_name": "Naivas Kibera", "partner_type": "retailer"}

        def agree() -> None:
            """Asked for by one person, approved by another."""
            self.asker.post(f"/admin/payouts/{rid}/request", {"method": "voucher", **shop})
            seen = self.waiting(self.colleague, rid)
            r = self.colleague.post(f"/admin/payouts/{rid}/approve", {"approval_id": seen.get("id")})
            check.reply("A colleague approves it", r)

        check.reply("No voucher without approval", self.asker.post(issue), 409, "approve")
        agree()
        r = self.asker.post(issue, {**shop, "partner_name": "Another Shop"})
        check.reply("A voucher for another shop is refused", r, 409, "cancelled")
        check.reply("That cancelled the approval", self.asker.post(issue), 409)
        agree()
        await self.db.execute("UPDATE requests SET amount_pence = amount_pence + 1 WHERE id = $1", rid)
        check.reply("Changing the amount cancels the approval", self.asker.post(issue), 409)
        state = self.finance.get(f"/admin/payouts/{rid}").json()
        check.that("It shows as cancelled", state["status"] == "cancelled", state)
        agree()
        issued = check.reply("The voucher is issued", self.asker.post(issue))
        check.that("It is for the approved shop", issued.get("partner_name") == "Naivas Kibera", issued)

        till = {"pin": issued.get("pin"), "amount_pence": SMALL + 1}
        naivas = self.partners["NAIVAS"]
        used = naivas.call("POST", "/partner/redeem", till)
        check.that("The shop redeems it", used.json().get("ok") is True, used.text)
        again = naivas.call("POST", "/partner/redeem", till)
        check.that("It works once", again.json().get("ok") is not True, again.text)
        vouchers = web.get("/requests/vouchers/mine", headers=who).json()["vouchers"]
        check.that("The requester sees it as used", [v["status"] for v in vouchers] == ["redeemed"], vouchers)

    def swaps(self) -> None:
        check, web = self.check, self.web
        check.section("Food bundles")
        who = self.requester()
        bundle = check.reply("A bundle is reserved", self.swap(who))
        rid, pin = bundle["id"], bundle["pin"]
        check.that("The PIN is in the message", self.notified(who, "swap_submitted", pin))
        check.reply("A second bundle in the same week is refused", self.swap(who), 429)
        seen_by = self.partners["CHUI"].call("GET", "/partners/me/redemptions").json()["redemptions"]
        check.that("The locker partner sees it", any(r["id"] == rid for r in seen_by), seen_by)
        stored = next(r for r in web.get("/requests/mine", headers=who).json()["requests"] if r["id"] == rid)
        details = stored.get("metadata") or {}
        details = json.loads(details) if isinstance(details, str) else details
        check.that("The PIN is stored hashed", str(details.get("pin_hash", "")).startswith("$2b$"), list(details))

        collect = f"/requests/{rid}/collect"
        wrong = "0000" if pin != "0000" else "1111"
        check.reply("A wrong PIN is refused", web.post(collect, headers=who, json={"pin": wrong}), 403)
        check.reply("The right PIN collects it", web.post(collect, headers=who, json={"pin": pin}))
        check.reply("It is collected once", web.post(collect, headers=who, json={"pin": pin}), 409)
        check.that("They are told it was collected", self.notified(who, "collected"))

        who = self.requester()
        by_pin = {"headers": who, "json": {"pin": self.swap(who).json()["pin"]}}
        check.reply("A bundle can be collected by PIN alone", web.post("/requests/collect", **by_pin))
        check.reply("Also once", web.post("/requests/collect", **by_pin), 409)

    async def pledges(self) -> None:
        check, web = self.check, self.web
        check.section("Pledges")
        who = self.requester()
        bundle = self.swap(who).json()

        def pledge(kind: str, **more) -> dict:
            body = {"type": kind, "description": "From a test", "locality": "Nairobi County", **more}
            return check.reply(f"A donor makes a {kind} pledge", web.post("/pledges", headers=self.me, json=body))

        def match(pledged: dict) -> httpx.Response:
            path = f"/fulfilment/pledges/{pledged['id']}/match"
            return self.asker.post(path, {"request_id": bundle["id"]})

        check.reply("Goods are pooled, never matched to one person", match(pledge("goods")), 422, "pooled")
        credit = pledge("service_credit", max_value_pence=50_000)
        check.reply("An unpaid pledge cannot be matched", match(credit), 409, "unpaid")
        # Stands in for the Paystack payment, which this script does not make.
        await self.db.execute("UPDATE pledges SET payment_status = 'paid' WHERE id = $1", credit["id"])
        check.reply("Once paid, fulfilment matches it", match(credit))

        def mine() -> dict:
            pledges = web.get("/pledges/mine", headers=self.me).json()["pledges"]
            return next(p for p in pledges if p["id"] == credit["id"])

        check.that("The donor sees it matched", mine()["status"] == "matched", mine())
        web.post(f"/requests/{bundle['id']}/collect", headers=who, json={"pin": bundle["pin"]})
        now = mine()
        check.that("It settles when the bundle is collected", now["status"] == "settled", now)
        linked = now.get("linked_request_id") or now.get("linkedRequestId")
        check.that("The donor sees which request it helped", linked == bundle["id"], now)

    async def public(self) -> None:
        check, web = self.check, self.web
        check.section("Household and public pages")
        who = self.requester()
        check.reply("A household size is saved", web.post("/requests/household", headers=who, json={"household_size": 5}))
        saved = web.get("/requests/household", headers=who).json()
        check.that("It is read back", saved["household_size"] == 5, saved)

        await self.db.execute(
            """INSERT INTO helplines (name, number, sub) VALUES
                 ('Line A', '1190', 'Any time'), ('Line B', '1195', 'Any time')"""
        )
        await self.db.execute(
            """INSERT INTO opportunities (type, title, description, locality, commit_text)
               VALUES ('work', 'Packing shift', 'Help pack bundles', 'Kibera', 'One morning')"""
        )
        lines = web.get("/helplines").json()["helplines"]
        check.that("Helplines are listed", len(lines) == 2, lines)
        found = web.get("/opportunities").json()["opportunities"]
        check.that("Opportunities are listed", [o["title"] for o in found] == ["Packing shift"], found)
        partners = web.get("/partners/public").json()["partners"]
        check.that("Partners are listed", len(partners) == 3 and "secret" not in str(partners), partners)
        stats = web.get("/stats/impact").json()
        check.that("Impact numbers add up", stats["total_pooled_pence"] == 2 * 7_777, stats)


# ── Main ───────────────────────────────────────────────────────────────────


async def main() -> int:
    folder = Path(tempfile.mkdtemp(prefix="mtc-it-"))
    database = backend = None
    checks = None
    try:
        print("Setting up a private database and backend…")
        database = Database(folder)
        await database.start(folder)
        env = settings_for(folder, database)
        sms = SmsProvider()
        backend, base = start_backend(folder, env, sms)

        # This script uses the backend's own code to create the first admin,
        # with the same settings and, like the backend, away from any .env file.
        os.chdir(folder)
        os.environ.clear()
        os.environ.update(env)
        sys.path.insert(0, env["PYTHONPATH"])
        db = await asyncpg.connect(database.url)
        run_ = Run(base, sms, db)
        checks = run_.check
        try:
            await run_.everything()
        except Exception as exc:
            checks.that(f"The run stopped early: {type(exc).__name__}: {exc}", False)
            raise
        finally:
            await db.close()
    except SetupError as exc:
        print(f"\nCould not run: {exc}", file=sys.stderr)
        return 2
    except Exception:  # noqa: BLE001 - print it, then still clean up
        import traceback

        traceback.print_exc()
    finally:
        if backend:
            backend.terminate()
            try:
                backend.wait(10)
            except subprocess.TimeoutExpired:
                backend.kill()
        failed = checks is None or any(not ok for _, ok in checks.results)
        if failed and (folder / "backend.log").exists():
            print("\nLast lines of the backend log:")
            print("\n".join((folder / "backend.log").read_text(errors="replace").splitlines()[-25:]))
        if database:
            database.stop()
        os.chdir(BACKEND)
        shutil.rmtree(folder, ignore_errors=True)

    if checks is None:
        return 2
    bad = [name for name, ok in checks.results if not ok]
    print(f"\n{len(checks.results) - len(bad)} of {len(checks.results)} checks passed")
    for name in bad:
        print(f"  FAIL  {name}")
    return 1 if bad else 0


if __name__ == "__main__":
    # A stopped run still cleans up after itself.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    sys.exit(asyncio.run(main()))

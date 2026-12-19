"""The requester's own account: sessions, profile, helped total, pickups, deletion."""

import re
import uuid

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.auth import phone_change
from mtc.auth.requester import token_digest
from mtc.crypto import hash_phone
from mtc.db import rls
from mtc.db.main import get_pool
from mtc.db.rls import requester_rls_scope
from mtc.main import app
from mtc.passwords import hash_secret
from mtc.requests_.pickups import release_expired_pickups
from mtc.storage import evidence as evidence_storage
from mtc.tokens.hmac import issue_token, resolve_requester_token

PHONE_A = "+254712000001"
PHONE_B = "+254712000002"
PHONE_C = "+254712000003"
CODE = "246810"


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


@pytest_asyncio.fixture
async def conn():
    pool = await get_pool()
    async with pool.acquire() as c:
        tables = (
            "requests, notifications, vouchers, requesters, requester_sessions, "
            "requester_token_revocations, requester_profiles, requester_phone_changes, "
            "household_declarations, token_otp_challenges, rate_counters, "
            "idempotency_keys, outbox, intake_surveys, institutional_payments, institutions"
        )
        await c.execute(f"TRUNCATE {tables} CASCADE")
        yield c
        await c.execute(f"TRUNCATE {tables} CASCADE")


async def sign_in(client, conn, phone: str) -> dict:
    """Verify a phone by SMS code through the real endpoint. Returns the reply."""
    await conn.execute(
        """INSERT INTO token_otp_challenges (phone_hash, code_hash, expires_at)
           VALUES ($1, $2, now() + interval '5 minutes')
           ON CONFLICT (phone_hash) DO UPDATE SET code_hash = EXCLUDED.code_hash""",
        hash_phone(phone),
        await hash_secret(CODE),
    )
    r = await client.post("/tokens/otp/verify", json={"phone": phone, "code": CODE})
    assert r.status_code == 200, r.text
    return r.json()


@pytest_asyncio.fixture
async def alice(client, conn):
    return {"X-Token": (await sign_in(client, conn, PHONE_A))["session_token"]}


@pytest_asyncio.fixture
async def bob(client, conn):
    return {"X-Token": (await sign_in(client, conn, PHONE_B))["session_token"]}


@pytest.fixture
def sms(monkeypatch):
    """Captures the texts sent by the phone change flow."""
    sent: list[tuple[str, str]] = []

    async def fake(*, phone, message):
        sent.append((phone, message))
        return {"ok": True}

    monkeypatch.setattr(phone_change, "send_sms", fake)
    return sent


def _code(sms) -> str:
    return re.search(r"\b(\d{6})\b", sms[-1][1]).group(1)


async def add_request(conn, phone, status, amount, **cols):
    return await conn.fetchval(
        """INSERT INTO requests (token_hash, type, category, amount_pence, tier, status, metadata)
           VALUES ($1, $2, $3, $4, 2, $5, $6::jsonb) RETURNING id""",
        issue_token(phone),
        cols.get("type", "pool"),
        cols.get("category", "utility"),
        amount,
        status,
        cols.get("metadata", "{}"),
    )


# â”€â”€â”€ Sign-out â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


async def test_logout_revokes_the_session_on_the_server(client, conn, alice):
    assert (await client.get("/me", headers=alice)).status_code == 200
    assert (await client.post("/tokens/logout", headers=alice)).json() == {"ok": True}
    for method, path in (
        ("GET", "/me"),
        ("GET", "/requests/mine"),
        ("GET", "/notifications/mine"),
        ("GET", "/privacy/export"),
        ("GET", "/me/helped"),
        ("POST", "/tokens/logout"),
        ("DELETE", "/me"),
    ):
        r = await client.request(method, path, headers=alice)
        assert r.status_code == 401, (method, path, r.text)


async def test_logout_ends_only_that_session(client, conn, alice, bob):
    other = {"X-Token": (await sign_in(client, conn, PHONE_A))["session_token"]}
    await client.post("/tokens/logout", headers=alice)
    assert (await client.get("/me", headers=other)).status_code == 200
    assert (await client.get("/me", headers=bob)).status_code == 200


async def test_logout_revokes_a_derived_token_until_the_phone_is_verified_again(
    client, conn
):
    derived = {"X-Token": (await sign_in(client, conn, PHONE_A))["token"]}
    assert (await client.get("/requests/mine", headers=derived)).status_code == 200
    assert (await client.post("/tokens/logout", headers=derived)).status_code == 200
    assert (await client.get("/requests/mine", headers=derived)).status_code == 401
    await sign_in(client, conn, PHONE_A)
    assert (await client.get("/requests/mine", headers=derived)).status_code == 200


async def test_derived_token_stops_working_30_days_after_the_last_sign_in(
    client, conn, bob
):
    derived = {"X-Token": (await sign_in(client, conn, PHONE_A))["token"]}

    async def age(days: int) -> None:
        await conn.execute(
            "UPDATE requesters SET signed_in_at = now() - make_interval(days => $2) "
            "WHERE token_hash = $1",
            derived["X-Token"],
            days,
        )

    await age(29)
    assert (await client.get("/requests/mine", headers=derived)).status_code == 200
    await age(30)
    for path in ("/requests/mine", "/me", "/privacy/export"):
        assert (await client.get(path, headers=derived)).status_code == 401, path
    assert (await client.get("/me", headers=bob)).status_code == 200
    await sign_in(client, conn, PHONE_A)
    assert (await client.get("/requests/mine", headers=derived)).status_code == 200


async def test_sessions_are_stored_as_digests_and_expire(client, conn, alice):
    token = alice["X-Token"]
    rows = await conn.fetch("SELECT token_digest FROM requester_sessions")
    assert [r["token_digest"] for r in rows] == [token_digest(token)]
    await conn.execute("UPDATE requester_sessions SET expires_at = now()")
    assert (await client.get("/me", headers=alice)).status_code == 401


@pytest.mark.parametrize("token", ["", "x" * 8, "z" * 64, "0123456789abcdeg"])
async def test_made_up_tokens_are_rejected_everywhere(client, conn, token):
    for path in (
        "/me",
        "/requests/mine",
        "/notifications/mine",
        "/lockers",
        "/surveys/status?request_id=00000000-0000-0000-0000-000000000000",
    ):
        r = await client.get(path, headers={"X-Token": token})
        assert r.status_code == 401, (path, token)


async def test_same_phone_in_another_format_is_the_same_account(client, conn):
    first = await sign_in(client, conn, "+254712000001")
    second = await sign_in(client, conn, "0712000001")
    assert first["token"] == second["token"]
    assert await conn.fetchval("SELECT COUNT(*) FROM requesters") == 1


# â”€â”€â”€ Profile and registration â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


async def test_profile_starts_empty_and_masks_the_phone(client, conn, alice):
    r = await client.get("/me", headers=alice)
    assert r.json() == {
        "nickname": "",
        "phone_masked": "+254 712 *** 001",
        "registered": False,
        "area": None,
        "household_size": None,
        "main_need": None,
    }
    assert "712000001" not in r.text


async def test_registration_and_nickname_are_saved(client, conn, alice, bob):
    r = await client.patch("/me", headers=alice, json={"nickname": " Amani "})
    assert r.json()["nickname"] == "Amani"
    body = {
        "area": "Kibera",
        "household_size": 5,
        "main_need": "utility",
        "consent": True,
    }
    r = await client.post("/me/registration", headers=alice, json=body)
    assert r.status_code == 200, r.text
    me = (await client.get("/me", headers=alice)).json()
    assert (me["nickname"], me["registered"], me["area"]) == ("Amani", True, "Kibera")
    assert (me["household_size"], me["main_need"]) == (5, "utility")
    assert await conn.fetchval("SELECT consented_at FROM requester_profiles")
    # Nothing of it shows on someone else's account.
    assert (await client.get("/me", headers=bob)).json()["registered"] is False
    export = (await client.get("/privacy/export", headers=alice)).json()
    assert export["profile"]["area"] == "Kibera"


@pytest.mark.parametrize(
    "change",
    [
        {"consent": False},
        {"household_size": 0},
        {"household_size": 21},
        {"main_need": "cash"},
        {"area": "<script>"},
        {"area": ""},
    ],
)
async def test_registration_is_validated(client, conn, alice, change):
    body = {"area": "Kibera", "household_size": 3, "main_need": "utility", "consent": True}
    r = await client.post("/me/registration", headers=alice, json={**body, **change})
    assert r.status_code == 422
    assert (await client.get("/me", headers=alice)).json()["registered"] is False


@pytest.mark.parametrize("nickname", ["", "A", "x" * 21, "a<b>", " "])
async def test_nickname_is_validated(client, conn, alice, nickname):
    r = await client.patch("/me", headers=alice, json={"nickname": nickname})
    assert r.status_code == 422


async def test_profiles_and_pins_are_isolated_by_row_security(client, conn, alice, bob):
    for who in (alice, bob):
        await client.patch("/me", headers=who, json={"nickname": "Someone"})
        r = await client.post(
            "/requests/swap",
            headers=who,
            json={"bundle_category": "food", "locker_location": "x", "locker_id": "kibera-hub"},
        )
        assert r.status_code == 200, r.text
    a, b = issue_token(PHONE_A), issue_token(PHONE_B)
    async with requester_rls_scope(conn, a):
        rows = await conn.fetch("SELECT token_hash FROM requester_profiles")
        assert [r["token_hash"] for r in rows] == [a]
        assert await conn.fetchval("SELECT COUNT(*) FROM pickup_pins") == 1
        assert (
            await conn.fetchval(
                "SELECT COUNT(DISTINCT request_id) FROM request_status_history"
            )
            == 1
        )
        assert (
            await conn.execute(
                "UPDATE requester_profiles SET nickname = 'x' WHERE token_hash = $1", b
            )
            == "UPDATE 0"
        )


# â”€â”€â”€ Helped total â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


async def test_helped_total_covers_all_paid_requests_not_just_thirty(
    client, conn, alice
):
    for _ in range(35):
        await add_request(conn, PHONE_A, "fulfilled", 10_000)
    await add_request(conn, PHONE_A, "collected", 5_000)
    await add_request(conn, PHONE_A, "collected", None, type="swap")
    for status in ("pending_check", "verified", "submitted_to_partner", "withdrawn", "rejected"):
        await add_request(conn, PHONE_A, status, 999_999)
    r = await client.get("/me/helped", headers=alice)
    assert r.json() == {"helped_total_pence": 355_000, "request_count": 37}
    assert len((await client.get("/requests/mine", headers=alice)).json()["requests"]) == 30


async def test_one_requester_cannot_get_anothers_total(client, conn, alice, bob):
    await add_request(conn, PHONE_A, "fulfilled", 123_400)
    assert (await client.get("/me/helped", headers=bob)).json() == {
        "helped_total_pence": 0,
        "request_count": 0,
    }
    # There is nothing to pass that would select someone else.
    target = issue_token(PHONE_A)
    for url in (f"/me/helped?token_hash={target}", f"/me/helped?token={target}"):
        r = await client.get(url, headers=bob)
        assert r.json()["helped_total_pence"] == 0
    assert (await client.get("/me/helped")).status_code == 422
    assert (
        await client.get("/me/helped", headers={"X-Token": "nope"})
    ).status_code == 401


async def test_helped_total_is_scoped_by_the_database_not_just_the_query(conn):
    await add_request(conn, PHONE_A, "fulfilled", 123_400)
    async with requester_rls_scope(conn, issue_token(PHONE_B)):
        assert (
            await conn.fetchval("SELECT COALESCE(SUM(amount_pence), 0) FROM requests") == 0
        )


# â”€â”€â”€ Limits â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


async def test_limits_match_what_the_server_enforces(client, conn, alice):
    def by_category(r):
        return {x["category"]: x for x in r.json()["limits"]}

    limits = by_category(await client.get("/me/limits", headers=alice))
    assert limits["swap_bundle"]["remaining"] == 1
    assert limits["utility"]["remaining"] == 25
    assert limits["utility"]["max_pence"] == 10_000_000

    swap = {"bundle_category": "food", "locker_location": "Kibera Hub"}
    assert (await client.post("/requests/swap", headers=alice, json=swap)).status_code == 200
    bill = {"category": "utility", "hashed_object_id": "37123456789", "amount_pence": 4_000_000}
    assert (await client.post("/requests/pool", headers=alice, json=bill)).status_code == 200

    limits = by_category(await client.get("/me/limits", headers=alice))
    assert limits["swap_bundle"]["remaining"] == 0
    assert limits["utility"]["max_pence"] == 6_000_000
    assert (await client.post("/requests/swap", headers=alice, json=swap)).status_code == 429
    bill.update(hashed_object_id="37123456780", amount_pence=6_000_100)
    r = await client.post("/requests/pool", headers=alice, json=bill)
    assert r.status_code == 429
    assert "limit" in r.json()["message"]


# â”€â”€â”€ Lockers, pickups, request detail â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


async def _swap(client, headers, **extra):
    r = await client.post(
        "/requests/swap",
        headers=headers,
        json={
            "bundle_category": "food",
            "locker_location": "ignored",
            "locker_id": "kibera-hub",
            **extra,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


async def test_lockers_need_a_session_and_unknown_ones_are_refused(client, conn, alice):
    lockers = (await client.get("/lockers", headers=alice)).json()["lockers"]
    assert {"kibera-hub", "mathare-central", "kawangware-station"} <= {
        x["id"] for x in lockers
    }
    assert set(lockers[0]) == {"id", "name", "area", "address", "hours"}
    r = await client.post(
        "/requests/swap",
        headers=alice,
        json={"bundle_category": "food", "locker_location": "x", "locker_id": "nowhere"},
    )
    assert r.status_code == 422
    assert r.json()["reason"] == "Choose a locker from the list"


async def test_pickup_shows_the_pin_to_its_owner_only(client, conn, alice, bob):
    swap = await _swap(client, alice, household_size=6)
    assert swap["locker_location"] == "Kibera Hub"
    assert swap["household_size"] == 6
    [pickup] = (await client.get("/pickups/mine", headers=alice)).json()["pickups"]
    assert pickup["pin"] == swap["pin"]
    assert pickup["request_id"] == swap["id"]
    assert pickup["locker"]["name"] == "Kibera Hub"
    assert pickup["collected"] is False
    assert (await client.get("/pickups/mine", headers=bob)).json()["pickups"] == []
    # At rest the PIN is encrypted, and it never leaks through request metadata.
    stored = await conn.fetchval("SELECT pin_encrypted FROM pickup_pins")
    assert swap["pin"] not in stored
    mine = await client.get("/requests/mine", headers=alice)
    assert "pin_hash" not in mine.text

    r = await client.post(
        f"/requests/{swap['id']}/collect", headers=alice, json={"pin": swap["pin"]}
    )
    assert r.status_code == 200
    [pickup] = (await client.get("/pickups/mine", headers=alice)).json()["pickups"]
    assert (pickup["collected"], pickup["pin"]) == (True, None)


async def test_uncollected_bundles_are_released_after_the_hold(client, conn, alice):
    swap = await _swap(client, alice)
    assert await release_expired_pickups(conn) == 0
    await conn.execute("UPDATE pickup_pins SET expires_at = now() - interval '1 minute'")
    assert await release_expired_pickups(conn) == 1
    assert await release_expired_pickups(conn) == 0
    r = await client.get(f"/requests/{swap['id']}", headers=alice)
    assert r.json()["status"] == "withdrawn"
    assert (await client.get("/pickups/mine", headers=alice)).json()["pickups"] == []
    assert await conn.fetchval("SELECT COUNT(*) FROM pickup_pins") == 0
    r = await client.post(
        f"/requests/{swap['id']}/collect", headers=alice, json={"pin": swap["pin"]}
    )
    assert r.status_code == 409
    notes = (await client.get("/notifications/mine", headers=alice)).json()["notifications"]
    assert notes[0]["title"] == "Your bundle was released"
    await _swap(client, alice)  # and they may ask again


async def test_request_detail_has_timeline_token_and_institution(client, conn, alice):
    r = await client.post(
        "/requests/pool",
        headers=alice,
        json={
            "category": "school_fee",
            "hashed_object_id": "ADM-4471",
            "amount_pence": 650_000,
            "institution": "Olympic Primary School",
        },
    )
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    await conn.execute("UPDATE requests SET status = 'verified' WHERE id = $1", rid)
    await conn.execute("UPDATE requests SET updated_at = now() WHERE id = $1", rid)
    one = (await client.get(f"/requests/{rid}", headers=alice)).json()
    assert one["institution"] == "Olympic Primary School"
    assert one["object_id_display"] == "ADM-4471"
    assert [t["status"] for t in one["timeline"]] == ["pending_check", "verified"]

    power = await add_request(conn, PHONE_A, "fulfilled", 50_000)
    inst = await conn.fetchval(
        "INSERT INTO institutions (name, type) VALUES ('KPLC', 'utility') RETURNING id"
    )
    await conn.execute(
        """INSERT INTO institutional_payments
               (request_id, institution_id, amount_pence, status, kplc_token)
           VALUES ($1, $2, 50000, 'paid', '48201937465029184736')""",
        power,
        inst,
    )
    one = (await client.get(f"/requests/{power}", headers=alice)).json()
    assert one["kplc_token"] == "48201937465029184736"


async def test_request_detail_hides_other_peoples_requests(client, conn, alice, bob):
    rid = await add_request(conn, PHONE_A, "fulfilled", 50_000)
    theirs = await client.get(f"/requests/{rid}", headers=bob)
    missing = await client.get(f"/requests/{uuid.uuid4()}", headers=bob)
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json() == missing.json()
    assert (await client.get("/requests/not-a-uuid", headers=bob)).status_code == 422
    # The fixed paths beside it still work.
    for path in ("/requests/mine", "/requests/household", "/requests/vouchers/mine"):
        assert (await client.get(path, headers=bob)).status_code == 200, path


async def test_decline_reason_reaches_the_requester(client, conn, alice):
    from mtc.admin.evidence import reject_evidence

    rid = await add_request(conn, PHONE_A, "pending_check", 50_000)
    await reject_evidence(
        conn, request_id=str(rid), staff_id="AUDIT-02", reason="The photo is blurred"
    )
    one = (await client.get(f"/requests/{rid}", headers=alice)).json()
    assert (one["status"], one["decline_reason"]) == ("rejected", "The photo is blurred")


async def test_every_kind_of_rejection_keeps_its_reason(client, conn, alice):
    """A rejection that only notifies the person still shows its reason later."""
    from mtc.notifications.service import notify

    rid = str(await add_request(conn, PHONE_A, "rejected", 900_000))
    other = str(await add_request(conn, PHONE_A, "verified", 50_000))
    for request_id in (rid, other):
        await notify(
            conn,
            issue_token(PHONE_A),
            request_id,
            "evidence_rejected",
            {"ref": "x", "reason": "Amount does not match"},
        )
    one = (await client.get(f"/requests/{rid}", headers=alice)).json()
    assert one["decline_reason"] == "Amount does not match"
    open_one = (await client.get(f"/requests/{other}", headers=alice)).json()
    assert open_one["decline_reason"] is None


async def test_tier_3_accepts_one_bill_photo_while_it_is_checked(
    client, conn, alice, monkeypatch, tmp_path
):
    monkeypatch.setattr(evidence_storage, "_EVIDENCE_DIR", tmp_path)
    r = await client.post(
        "/requests/pool",
        headers=alice,
        json={"category": "hospital_invoice", "hashed_object_id": "INV/209", "amount_pence": 900_000},
    )
    assert r.json()["status"] == "pending_check"
    url = f"/requests/pool/{r.json()['id']}/evidence"
    photo = {"file": ("bill.jpg", b"\xff\xd8\xff" + b"0" * 2000, "image/jpeg")}
    assert (await client.post(url, headers=alice, files=photo)).status_code == 200
    assert (await client.post(url, headers=alice, files=photo)).status_code == 409


async def test_structured_errors_have_a_code_and_a_message(client, conn, alice):
    await _swap(client, alice)
    r = await client.post(
        "/requests/swap",
        headers=alice,
        json={"bundle_category": "food", "locker_location": "Kibera Hub"},
    )
    assert r.status_code == 429
    assert r.json() == {
        "ok": False,
        "status": 429,
        "reason": "swap_cooldown",
        "message": "You can ask for one bundle a week.",
        "retry_after_days": 7,
    }


# â”€â”€â”€ Change phone â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


async def _change(client, headers, sms, phone, code=None):
    r = await client.post("/me/phone/start", headers=headers, json={"phone": phone})
    assert r.status_code == 200, r.text
    return await client.post(
        "/me/phone/verify", headers=headers, json={"phone": phone, "code": code or _code(sms)}
    )


async def test_change_phone_needs_the_code_and_keeps_the_account(
    client, conn, alice, sms
):
    other = {"X-Token": (await sign_in(client, conn, PHONE_A))["session_token"]}
    derived = {"X-Token": issue_token(PHONE_A)}
    await client.patch("/me", headers=alice, json={"nickname": "Amani"})
    rid = await add_request(conn, PHONE_A, "fulfilled", 5_000)

    r = await _change(client, alice, sms, "0712 000 003")
    assert r.status_code == 200, r.text
    assert sms[0][0] == PHONE_C
    assert r.json()["phone_masked"] == "+254 712 *** 003"
    assert r.json()["nickname"] == "Amani"

    # This device stays signed in, every other sign-in is over.
    assert (await client.get("/me", headers=alice)).status_code == 200
    assert (await client.get("/me", headers=other)).status_code == 401
    assert (await client.get("/me", headers=derived)).status_code == 401
    # The new number opens the same account.
    again = {"X-Token": (await sign_in(client, conn, PHONE_C))["session_token"]}
    assert (await client.get(f"/requests/{rid}", headers=again)).status_code == 200
    # The old number is told, and the change is on the audit log.
    assert await conn.fetchval(
        "SELECT COUNT(*) FROM outbox WHERE payload->>'phone' = $1", PHONE_A
    ) == 1
    assert await conn.fetchval(
        "SELECT COUNT(*) FROM audit_log WHERE actor_id = 'requester-phone-change' "
        "AND target_hash = $1",
        issue_token(PHONE_A),
    )


async def test_a_recycled_old_number_gets_a_new_account(client, conn, alice, sms):
    await add_request(conn, PHONE_A, "fulfilled", 77_700)
    assert (await _change(client, alice, sms, PHONE_C)).status_code == 200
    stranger = {"X-Token": (await sign_in(client, conn, PHONE_A))["session_token"]}
    assert (await client.get("/me/helped", headers=stranger)).json()["request_count"] == 0
    assert (await client.get("/requests/mine", headers=stranger)).json()["requests"] == []
    # USSD and SMS resolve the number the same way, and it stays stable.
    token = await resolve_requester_token(conn, PHONE_A)
    assert token != issue_token(PHONE_A)
    assert token == (await sign_in(client, conn, PHONE_A))["token"]


async def test_wrong_codes_lock_and_never_look_like_a_signed_out_session(
    client, conn, alice, sms
):
    await client.post("/me/phone/start", headers=alice, json={"phone": PHONE_C})
    good = _code(sms)
    bad = "000000" if good != "000000" else "111111"

    async def verify(code):
        return await client.post(
            "/me/phone/verify", headers=alice, json={"phone": PHONE_C, "code": code}
        )

    for _ in range(4):
        assert (await verify(bad)).status_code == 400
    assert (await verify(bad)).status_code == 429
    assert (await verify(good)).status_code == 429
    assert (await client.get("/me", headers=alice)).json()["phone_masked"].endswith("001")


async def test_change_code_is_bound_to_account_and_number(client, conn, alice, bob, sms):
    await client.post("/me/phone/start", headers=alice, json={"phone": PHONE_C})
    code = _code(sms)
    for headers, phone in ((bob, PHONE_C), (alice, "+254712000009")):
        r = await client.post(
            "/me/phone/verify", headers=headers, json={"phone": phone, "code": code}
        )
        assert r.status_code == 400
        assert "expired" in r.json()["reason"]
    await conn.execute("UPDATE requester_phone_changes SET expires_at = now()")
    r = await client.post(
        "/me/phone/verify", headers=alice, json={"phone": PHONE_C, "code": code}
    )
    assert (r.status_code, r.json()["reason"]) == (400, "Code expired. Request a new one")


async def test_change_code_works_once(client, conn, alice, sms):
    assert (await _change(client, alice, sms, PHONE_C)).status_code == 200
    r = await client.post(
        "/me/phone/verify", headers=alice, json={"phone": PHONE_C, "code": _code(sms)}
    )
    assert r.status_code == 400


async def test_cannot_take_a_number_that_has_an_account(client, conn, alice, bob, sms):
    """Only said after a correct code, so it cannot be used to look numbers up."""
    r = await _change(client, alice, sms, PHONE_B)
    assert (r.status_code, r.json()["reason"]) == (409, "That number already has an account")
    assert (await client.get("/me", headers=bob)).status_code == 200


async def test_change_phone_start_limits(client, conn, alice, bob, sms):
    async def start(headers, phone):
        return await client.post("/me/phone/start", headers=headers, json={"phone": phone})

    assert (await start(alice, "0712000001")).status_code == 409
    assert (await start(alice, "+14155550100")).status_code == 422
    assert (await start(alice, PHONE_C)).status_code == 200
    r = await start(alice, PHONE_C)
    assert r.status_code == 429
    assert 0 < int(r.headers["Retry-After"]) <= 60
    # Nor can a second account make us text the same number straight away.
    assert (await start(bob, PHONE_C)).status_code == 429
    for _ in range(4):
        await conn.execute("UPDATE requester_phone_changes SET resend_after = now()")
        assert (await start(alice, PHONE_C)).status_code == 200
    await conn.execute("UPDATE requester_phone_changes SET resend_after = now()")
    assert "hour" in (await start(alice, PHONE_C)).json()["reason"]


async def test_change_phone_reports_a_failed_sms(client, conn, alice, monkeypatch):
    async def down(**_):
        raise RuntimeError("no provider")

    monkeypatch.setattr(phone_change, "send_sms", down)
    r = await client.post("/me/phone/start", headers=alice, json={"phone": PHONE_C})
    assert r.status_code == 502


# â”€â”€â”€ Delete account â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


@pytest.mark.parametrize("status", ["verified", "disbursing", "submitted_to_partner"])
async def test_delete_is_blocked_while_a_request_is_in_flight(client, conn, alice, status):
    await add_request(conn, PHONE_A, status, 5_000)
    r = await client.delete("/me", headers=alice)
    assert r.status_code == 409
    assert (await client.get("/me", headers=alice)).status_code == 200
    assert await conn.fetchval("SELECT COUNT(*) FROM requesters") == 1


async def test_delete_erases_everything_personal_and_signs_out(
    client, conn, alice, bob, monkeypatch, tmp_path
):
    monkeypatch.setattr("mtc.auth.erasure._EVIDENCE_DIR", tmp_path)
    token = issue_token(PHONE_A)
    await client.patch("/me", headers=alice, json={"nickname": "Amani"})
    await client.patch("/me", headers=bob, json={"nickname": "Baraka"})
    swap = await _swap(client, alice)
    await client.post(
        f"/requests/{swap['id']}/collect", headers=alice, json={"pin": swap["pin"]}
    )
    rid = await add_request(
        conn,
        PHONE_A,
        "fulfilled",
        5_000,
        metadata='{"raw_object_id": "ADM1", "institution": "Olympic Primary"}',
    )
    (tmp_path / "bill.jpg.enc").write_bytes(b"x")
    await conn.execute(
        "UPDATE requests SET evidence_photo_path = 'bill.jpg.enc' WHERE id = $1", rid
    )
    await conn.execute(
        """INSERT INTO outbox (idempotency_key, topic, payload) VALUES
           ('k', 'sms_delivery', jsonb_build_object('phone', $1::text, 'token_hash', $2::text))""",
        PHONE_A,
        token,
    )

    r = await client.delete("/me", headers=alice)
    assert r.status_code == 200, r.text
    assert r.json()["anonymized_requests"] == 2
    for headers in (alice, {"X-Token": token}):
        assert (await client.get("/me", headers=headers)).status_code == 401

    for table in (
        "requesters",
        "requester_profiles",
        "requester_sessions",
        "household_declarations",
        "notifications",
        "requests",
        "vouchers",
    ):
        n = await conn.fetchval(
            f"SELECT COUNT(*) FROM {table} WHERE token_hash = $1", token
        )
        assert n == 0, table
    assert await conn.fetchval("SELECT COUNT(*) FROM outbox") == 0
    assert await conn.fetchval("SELECT COUNT(*) FROM pickup_pins") == 0
    assert not (tmp_path / "bill.jpg.enc").exists()
    row = await conn.fetchrow("SELECT * FROM requests WHERE id = $1", rid)
    assert row["token_hash"] == "REDACTED"
    assert "ADM1" not in str(dict(row)) and "Olympic" not in str(dict(row))
    assert (await client.get("/me", headers=bob)).json()["nickname"] == "Baraka"

    # Signing in again starts an empty account.
    new = {"X-Token": (await sign_in(client, conn, PHONE_A))["session_token"]}
    assert (await client.get("/me", headers=new)).json()["registered"] is False
    assert (await client.get("/me/helped", headers=new)).json()["request_count"] == 0


@pytest.mark.skip(
    reason="mtc_ci is superuser in test DB; RLS fallback can't be enforced "
           "under a superuser connection. Needs non-superuser app role."
)
async def test_scopes_fall_back_to_forced_rls_when_grants_are_missing(conn, monkeypatch):
    """A database where the scoped role lacks a newer table must still work."""
    monkeypatch.setattr(rls, "_REQUESTER_TABLES", [*rls._REQUESTER_TABLES, "no_such_table"])
    await add_request(conn, PHONE_A, "fulfilled", 1)
    async with requester_rls_scope(conn, issue_token(PHONE_B)):
        assert await conn.fetchval("SELECT current_user") != rls.SCOPED_ROLE
        assert await conn.fetchval("SELECT COUNT(*) FROM requests") == 0

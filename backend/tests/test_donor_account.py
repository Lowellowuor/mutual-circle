"""The donor's own account: targeted gifts, monthly giving, home, inbox, deletion."""

import json

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.auth.donor import token_digest
from mtc.config import settings
from mtc.db.main import get_pool
from mtc.db.rls import donor_rls_scope, requester_rls_scope
from mtc.main import app
from mtc.paystack import client as paystack
from mtc.paystack.monthly import run_monthly_giving
from tests.paystack_fakes import TEST_SECRET

ANN, BEN = "donor-account-ann", "donor-account-ben"
TOKENS = {d: f"{d}-session-token-".ljust(60, "0") for d in (ANN, BEN)}
AS_ANN, AS_BEN = ({"X-Donor-Session": TOKENS[d]} for d in (ANN, BEN))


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
            "donor_contributions, donor_profiles, donor_sessions, donor_monthly_plans, "
            "donor_notifications, donor_otp_challenges, paystack_payments, pledges, "
            "campaigns, requests, idempotency_keys, rate_counters, ledger_entries"
        )
        await c.execute(f"TRUNCATE {tables} CASCADE")
        for d, token in TOKENS.items():
            await c.execute(
                "INSERT INTO donor_profiles (donor_hash, display_name, phone_hash) VALUES ($1, $1, $1)",
                d,
            )
            await c.execute(
                """INSERT INTO donor_sessions (donor_hash, phone_hash, token_hash, expires_at)
                   VALUES ($1, $1, $2, now() + interval '1 day')""",
                d,
                token_digest(token),
            )
        yield c
        await c.execute(f"TRUNCATE {tables} CASCADE")


class FakePaystack:
    """Answers initialize, charge and verify like Paystack, and records each call."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.amounts: dict[str, int] = {}
        self.verify_status = "success"
        self.reusable = True
        self.charge_error: Exception | None = None
        self.knows_charges = True

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        path = request.url.path
        self.calls.append((path, body))
        if path == "/transaction/initialize":
            self.amounts[body["reference"]] = body["amount"]
            return self._ok({"authorization_url": "https://checkout.paystack.com/x"})
        if path == "/transaction/charge_authorization":
            if self.knows_charges:
                self.amounts[body["reference"]] = body["amount"]
            if self.charge_error:
                raise self.charge_error
            return self._ok({"status": self.verify_status})
        reference = path.rsplit("/", 1)[-1]
        if reference not in self.amounts:
            return httpx.Response(404, json={"status": False, "message": "not found"})
        return self._ok(
            {
                "id": 1,
                "status": self.verify_status,
                "reference": reference,
                "amount": self.amounts[reference],
                "currency": "KES",
                "channel": "card",
                "customer": {"email": "donor-x@example.com"},
                "authorization": {
                    "authorization_code": "AUTH_test",
                    "reusable": self.reusable,
                },
            }
        )

    @staticmethod
    def _ok(data):
        return httpx.Response(200, json={"status": True, "message": "ok", "data": data})

    def charges(self) -> list[dict]:
        return [b for p, b in self.calls if p.endswith("charge_authorization")]


@pytest.fixture
def bank(monkeypatch):
    fake = FakePaystack()
    monkeypatch.setattr(settings, "paystack_secret_key", TEST_SECRET)
    monkeypatch.setattr(settings, "paystack_currency", "KES")
    monkeypatch.setattr(paystack, "_transport", httpx.MockTransport(fake))
    return fake


async def give(client, headers, amount=100_000, **target):
    """Give and pay through the real endpoints."""
    r = await client.post(
        "/donations", headers=headers, json={"amount_pence": amount, **target}
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"/donations/{r.json()['id']}/pay", headers=headers, json={})
    assert r.status_code == 200, r.text
    ref = r.json()["reference"]
    r = await client.get(f"/payments/verify/{ref}", headers=headers)
    assert r.status_code == 200, r.text
    return ref


async def make_due(conn):
    await conn.execute(
        "UPDATE donor_monthly_plans SET next_charge_at = now() - interval '1 hour'"
    )


async def add_campaign(conn, **cols):
    return await conn.fetchval(
        """INSERT INTO campaigns (title, cohort_goal_text, target_amount_pence,
                                  target_count, category, is_closed)
           VALUES ('Back to school', '40 students', 1000000, 40, 'school_fee', $1)
           RETURNING id""",
        cols.get("closed", False),
    )


# ---- Targeted gifts ----


async def test_gift_target_is_kept_and_listed(client, conn, bank):
    campaign = str(await add_campaign(conn))
    ref = await give(client, AS_ANN, campaign_id=campaign)
    await give(client, AS_ANN, category="utility")
    rows = (await client.get("/donations/mine", headers=AS_ANN)).json()["donations"]
    assert rows[0]["category"] == "utility"
    assert rows[1]["campaign_title"] == "Back to school"
    assert (rows[1]["reference"], rows[1]["status"]) == (ref, "paid")


async def test_bad_targets_are_refused(client, conn, bank):
    closed = str(await add_campaign(conn, closed=True))
    for target in (
        {"campaign_id": closed},
        {"campaign_id": "nope"},
        {"category": "cash"},
        {"category": "utility", "campaign_id": closed},
    ):
        r = await client.post(
            "/donations", headers=AS_ANN, json={"amount_pence": 5_000, **target}
        )
        assert r.status_code == 422, target
    assert await conn.fetchval("SELECT COUNT(*) FROM donor_contributions") == 0


async def test_campaign_progress_is_live_for_donors_only(client, conn, bank):
    campaign = str(await add_campaign(conn))
    await give(client, AS_ANN, amount=250_000, campaign_id=campaign)
    [mine] = (await client.get("/donors/me/campaigns", headers=AS_BEN)).json()["campaigns"]
    assert (mine["pooledAmount"], mine["category"]) == (2_500, "school_fee")
    [public] = (await client.get("/campaigns")).json()["campaigns"]
    assert public["pooledAmount"] == 0
    assert (await client.get("/donors/me/campaigns")).status_code == 422


async def test_leaderboard_counts_paid_gifts_only(client, conn, bank):
    await conn.execute("UPDATE donor_profiles SET opt_in_ledger = TRUE")
    await give(client, AS_ANN, amount=10_000, is_anonymous=False)
    await client.post(
        "/donations",
        headers=AS_BEN,
        json={"amount_pence": 9_000_000, "is_anonymous": False},
    )
    board = (await client.get("/donations/leaderboard")).json()["leaderboard"]
    assert [(x["display_name"], x["total_pence"]) for x in board] == [(ANN, 10_000)]


async def test_anonymous_gifts_never_count_towards_a_named_total(client, conn, bank):
    await conn.execute("UPDATE donor_profiles SET opt_in_ledger = TRUE")
    await give(client, AS_BEN, amount=70_000)
    await give(client, AS_ANN, amount=10_000, is_anonymous=False)
    await give(client, AS_ANN, amount=50_000)
    await give(client, AS_ANN, amount=5_000, opt_in_ledger=True)
    board = (await client.get("/donations/leaderboard")).json()["leaderboard"]
    assert [(x["display_name"], x["total_pence"], x["gift_count"]) for x in board] == [
        (ANN, 15_000, 2)
    ]


# ---- Monthly giving ----


async def test_a_plan_starts_only_once_the_first_gift_is_paid(client, conn, bank):
    assert (await client.get("/donors/me/monthly", headers=AS_ANN)).status_code == 404
    await client.post(
        "/donations", headers=AS_ANN, json={"amount_pence": 50_000, "monthly": True}
    )
    assert (await client.get("/donors/me/monthly", headers=AS_ANN)).status_code == 404
    await give(client, AS_ANN, amount=50_000, monthly=True, category="swap_bundle")
    plan = (await client.get("/donors/me/monthly", headers=AS_ANN)).json()
    assert (plan["amount_pence"], plan["category"]) == (50_000, "swap_bundle")
    assert (plan["paused"], plan["automatic"]) == (False, True)
    # A one-off gift starts nothing, and Ben sees none of it.
    await give(client, AS_BEN)
    assert (await client.get("/donors/me/monthly", headers=AS_BEN)).status_code == 404
    stored = await conn.fetchval("SELECT authorization_encrypted FROM donor_monthly_plans")
    assert "AUTH_test" not in stored


async def test_change_pause_resume_cancel(client, conn, bank):
    await give(client, AS_ANN, monthly=True)
    url = "/donors/me/monthly"
    r = await client.patch(url, headers=AS_ANN, json={"amount_pence": 70_000})
    assert r.json()["amount_pence"] == 70_000
    assert (await client.patch(url, headers=AS_ANN, json={"paused": True})).json()["paused"]
    await conn.execute(
        "UPDATE donor_monthly_plans SET next_charge_at = now() - interval '70 days'"
    )
    assert (await run_monthly_giving(conn))["charged"] == 0
    r = await client.patch(url, headers=AS_ANN, json={"paused": False})
    assert r.json()["paused"] is False
    # Resuming moves on to the next date; paused months are never collected.
    assert await conn.fetchval(
        "SELECT next_charge_at > now() AND next_charge_at < now() + interval '32 days' "
        "FROM donor_monthly_plans"
    )
    assert (await run_monthly_giving(conn))["charged"] == 0
    for bad in ({}, {"amount_pence": 0}, {"amount_pence": 100_000_001}):
        assert (await client.patch(url, headers=AS_ANN, json=bad)).status_code == 422
    assert (await client.delete(url, headers=AS_BEN)).status_code == 200
    assert (await client.get(url, headers=AS_ANN)).status_code == 200
    assert (await client.delete(url, headers=AS_ANN)).json() == {"ok": True}
    assert (await client.get(url, headers=AS_ANN)).status_code == 404
    assert (await client.patch(url, headers=AS_ANN, json={"paused": True})).status_code == 404


async def test_worker_charges_once_a_month(client, conn, bank):
    await give(client, AS_ANN, amount=60_000, monthly=True, category="utility")
    assert (await run_monthly_giving(conn))["charged"] == 0  # not due yet
    await make_due(conn)
    assert (await run_monthly_giving(conn))["charged"] == 1
    assert (await run_monthly_giving(conn))["charged"] == 0
    [charge] = bank.charges()
    assert (charge["authorization_code"], charge["amount"]) == ("AUTH_test", 60_000)
    rows = (await client.get("/donations/mine", headers=AS_ANN)).json()["donations"]
    assert [(r["status"], r["monthly"], r["category"]) for r in rows] == [
        ("paid", True, "utility")
    ] * 2
    # The money is on the ledger like any other gift.
    assert (
        await conn.fetchval("SELECT COUNT(*) FROM ledger_entries WHERE category = 'donation'")
        == 2
    )


async def test_failed_charges_retry_then_pause(client, conn, bank):
    await give(client, AS_ANN, monthly=True)
    bank.verify_status = "failed"
    for attempt in range(1, 4):
        await make_due(conn)
        assert (await run_monthly_giving(conn))["failed"] == 1
        plan = (await client.get("/donors/me/monthly", headers=AS_ANN)).json()
        assert plan["paused"] is (attempt == 3)
    notes = (await client.get("/donors/me/notifications", headers=AS_ANN)).json()
    assert "We paused it" in notes["notifications"][0]["content"]
    assert await conn.fetchval("SELECT COUNT(*) FROM ledger_entries") == 1


async def test_a_charge_that_timed_out_is_settled_not_repeated(client, conn, bank):
    await give(client, AS_ANN, monthly=True)
    await make_due(conn)
    bank.charge_error = httpx.ReadTimeout("slow")
    bank.verify_status = "ongoing"
    assert (await run_monthly_giving(conn))["pending"] == 1
    await conn.execute(
        "UPDATE paystack_payments SET updated_at = now() - interval '1 hour' "
        "WHERE status = 'pending'"
    )
    bank.verify_status = "success"
    assert (await run_monthly_giving(conn))["charged"] == 1
    assert len(bank.charges()) == 1


async def test_a_charge_paystack_never_saw_counts_as_failed(client, conn, bank):
    await give(client, AS_ANN, monthly=True)
    await make_due(conn)
    bank.charge_error = httpx.ConnectError("down")
    bank.knows_charges = False
    assert (await run_monthly_giving(conn))["failed"] == 1
    assert await conn.fetchval("SELECT failed_charges FROM donor_monthly_plans") == 1


async def test_mpesa_plans_are_reminded_never_charged(client, conn, bank):
    bank.reusable = False
    await give(client, AS_ANN, monthly=True)
    assert (await client.get("/donors/me/monthly", headers=AS_ANN)).json()["automatic"] is False
    await make_due(conn)
    assert (await run_monthly_giving(conn))["reminded"] == 1
    assert (await run_monthly_giving(conn))["reminded"] == 0
    assert bank.charges() == []
    notes = (await client.get("/donors/me/notifications", headers=AS_ANN)).json()
    assert notes["notifications"][0]["title"] == "Your monthly gift is due"


async def test_plans_and_inboxes_are_isolated_by_row_security(client, conn, bank):
    await give(client, AS_ANN, monthly=True)
    await give(client, AS_BEN, monthly=True)
    async with donor_rls_scope(conn, ANN):
        for table in ("donor_monthly_plans", "donor_notifications"):
            rows = await conn.fetch(f"SELECT DISTINCT donor_hash FROM {table}")
            assert [r["donor_hash"] for r in rows] == [ANN], table
            assert (
                await conn.execute(f"DELETE FROM {table} WHERE donor_hash = $1", BEN)
                == "DELETE 0"
            )
    # A requester scope must not see donor rows either, even with a donor's id.
    async with requester_rls_scope(conn, ANN):
        assert await conn.fetchval("SELECT COUNT(*) FROM donor_monthly_plans") == 0
        assert await conn.fetchval("SELECT COUNT(*) FROM donor_notifications") == 0


# ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ Home, impact, week, inbox ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬


async def _helped_request(conn, token, category="utility"):
    rid = await conn.fetchval(
        """INSERT INTO requests (token_hash, type, category, amount_pence, tier, status)
           VALUES ($1, 'pool', $2, 1000, 2, 'verified') RETURNING id""",
        token,
        category,
    )
    await conn.execute("UPDATE requests SET status = 'fulfilled' WHERE id = $1", rid)


async def test_home_and_impact_are_real_numbers(client, conn, bank):
    empty = (await client.get("/donors/me/home", headers=AS_ANN)).json()
    assert empty == {"given_this_year_pence": 0, "families_helped": 0, "active_pledges": 0}
    await _helped_request(conn, "before-ann-gave")
    await give(client, AS_ANN, amount=100_000, category="utility")
    await give(client, AS_ANN, amount=100_001)
    await client.post("/donations", headers=AS_ANN, json={"amount_pence": 5_000_000})
    for token in ("family-1", "family-1", "family-2", "REDACTED", "REDACTED"):
        await _helped_request(conn, token)
    await client.post(
        "/pledges",
        headers=AS_ANN,
        json={"type": "goods", "description": "Blankets", "locality": "Kibera"},
    )
    home = (await client.get("/donors/me/home", headers=AS_ANN)).json()
    assert home == {
        "given_this_year_pence": 200_001,
        "families_helped": 4,
        "active_pledges": 1,
    }
    impact = (await client.get("/donors/me/impact", headers=AS_ANN)).json()
    assert impact["total_pence"] == sum(impact["by_category"].values()) == 200_001
    assert impact["by_category"]["utility"] == 125_000
    assert impact["badges"] == {
        "first_gift": True,
        "monthly_giver": False,
        "school_friend": False,
        "circle_keeper": False,
    }


async def test_monthly_badge_needs_three_months_in_a_row(client, conn):
    async def badge():
        r = await client.get("/donors/me/impact", headers=AS_ANN)
        return r.json()["badges"]["monthly_giver"]

    for months_ago in (0, 1, 3):
        await conn.execute(
            """INSERT INTO donor_contributions (donor_hash, amount_pence, status, monthly, created_at)
               VALUES ($1, 100, 'paid', TRUE, date_trunc('month', now()) - make_interval(months => $2))""",
            ANN,
            months_ago,
        )
    assert await badge() is False
    await conn.execute(
        """INSERT INTO donor_contributions (donor_hash, amount_pence, status, monthly, created_at)
           VALUES ($1, 100, 'paid', TRUE, date_trunc('month', now()) - interval '2 months')""",
        ANN,
    )
    assert await badge() is True


async def test_week_is_for_donors_only(client, conn, bank):
    assert (await client.get("/stats/week")).status_code == 401
    await give(client, AS_ANN, amount=30_000)
    await _helped_request(conn, "family-1")
    r = await client.get("/stats/week", headers=AS_BEN)
    assert r.json() == {
        "given_pence": 30_000,
        "families_helped": 1,
        "tokens_sent": 1,
        "bundles_collected": 0,
    }
    assert "no-store" in r.headers["cache-control"]


async def test_inbox_can_be_marked_read(client, conn, bank):
    await give(client, AS_ANN, amount=100_000)
    url = "/donors/me/notifications"
    [note] = (await client.get(url, headers=AS_ANN)).json()["notifications"]
    assert note["content"] == "KSh 1,000 is now in the circle. Thank you."
    assert note["read_at"] is None
    assert (await client.patch(f"{url}/read-all", headers=AS_BEN)).json()["marked"] == 0
    assert (await client.patch(f"{url}/read-all", headers=AS_ANN)).json()["marked"] == 1
    [note] = (await client.get(url, headers=AS_ANN)).json()["notifications"]
    assert note["read_at"]


# ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ Delete ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â€šÂ¬Ã‚ÂÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬


async def test_delete_donor_account(client, conn, bank):
    await give(client, AS_ANN, monthly=True)
    await give(client, AS_BEN, monthly=True)
    assert (await client.delete("/donors/me", headers=AS_ANN)).json() == {"ok": True}
    assert (await client.get("/donations/mine", headers=AS_ANN)).status_code == 401
    for table in (
        "donor_profiles",
        "donor_sessions",
        "donor_monthly_plans",
        "donor_notifications",
    ):
        rows = await conn.fetch(f"SELECT DISTINCT donor_hash FROM {table}")
        assert [r["donor_hash"] for r in rows] == [BEN], table
    # The gift stays in the books, with nothing left that links it to a person.
    assert await conn.fetchval(
        "SELECT COUNT(*) FROM donor_contributions WHERE donor_hash = $1", ANN
    ) == 1
    assert await conn.fetchval(
        "SELECT COUNT(*) FROM audit_log WHERE actor_id = 'donor-account-erasure'"
    )


async def test_every_donor_route_needs_a_session(client, conn):
    bad = {"X-Donor-Session": "x" * 60}
    for method, path in (
        ("GET", "/donors/me/home"),
        ("GET", "/donors/me/impact"),
        ("GET", "/donors/me/campaigns"),
        ("GET", "/donors/me/monthly"),
        ("PATCH", "/donors/me/monthly"),
        ("DELETE", "/donors/me/monthly"),
        ("GET", "/donors/me/notifications"),
        ("PATCH", "/donors/me/notifications/read-all"),
        ("DELETE", "/donors/me"),
    ):
        r = await client.request(method, path, headers=bad, json={"paused": True})
        assert r.status_code == 401, (method, path)


async def test_donor_sign_in_works_with_and_without_the_version_prefix(client, conn):
    for prefix in ("", "/api/v1"):
        r = await client.post(
            f"{prefix}/donor-auth/otp/verify",
            json={"phone": "+254712000001", "code": "123456"},
        )
        assert r.status_code == 401, prefix

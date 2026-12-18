"""Second-approver rule, request review and what the console may read."""

from unittest.mock import AsyncMock, patch

import pytest

from mtc.config import settings
from mtc.crypto import encrypt_phone
from mtc.payouts.approval import approved_recipient
from tests.console_helpers import (
    approve,
    browser,
    client,
    conn,
    make_person,
    make_request,
    recipient_for,
    sign_in,
)

__all__ = ["client", "conn"]  # pytest fixtures
LARGE = 900_000
SMALL = 50_000


@pytest.fixture(autouse=True)
def _threshold(monkeypatch):
    monkeypatch.setattr(settings, "payout_second_approver_threshold_pence", 500_000)
    monkeypatch.setattr(settings, "paystack_secret_key", "")


async def _ask(conn, client, rid, method="settlement"):
    r = await client.post(
        f"/admin/payouts/{rid}/request",
        json={"method": method, **await recipient_for(conn, rid, method)},
    )
    assert r.status_code == 200, r.text


async def _approve_as(conn, rid, *roles):
    async with browser() as c:
        person = await make_person(conn, *roles)
        await sign_in(conn, c, person)
        return person, await approve(conn, c, rid)


async def test_large_payout_needs_finance_or_admin(conn, client):
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    rid = await make_request(conn, amount=LARGE, tier=3)
    await _ask(conn, client, rid)

    _, colleague = await _approve_as(conn, rid, "fulfilment")
    assert colleague.status_code == 409
    assert "finance or admin" in colleague.json()["reason"]
    _, auditor = await _approve_as(conn, rid, "audit")
    assert auditor.status_code == 403

    finance, ok = await _approve_as(conn, rid, "finance")
    assert ok.status_code == 200, ok.text
    row = await conn.fetchrow("SELECT * FROM payout_approvals WHERE request_id = $1", rid)
    assert (row["status"], row["approved_by"], row["approver_role"]) == (
        "approved",
        finance.id,
        "finance",
    )
    assert await conn.fetchval("SELECT status FROM requests WHERE id = $1", rid) == (
        "submitted_to_partner"
    )
    actors = await conn.fetch(
        "SELECT DISTINCT actor_id FROM audit_log WHERE action LIKE 'Approved payout%' AND target_hash = $1",
        rid,
    )
    assert [a["actor_id"] for a in actors] == [finance.id]


async def test_admin_may_be_the_second_approver(conn, client):
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    rid = await make_request(conn, amount=LARGE, tier=3)
    await _ask(conn, client, rid)
    _, ok = await _approve_as(conn, rid, "admin")
    assert ok.status_code == 200, ok.text


@pytest.mark.parametrize("amount", [SMALL, LARGE])
async def test_nobody_approves_their_own(conn, client, amount):
    """Holding admin as well as fulfilment does not help."""
    me = await make_person(conn, "admin", "fulfilment")
    await sign_in(conn, client, me)
    rid = await make_request(conn, amount=amount)
    await _ask(conn, client, rid)
    pending = (await client.get("/admin/payouts/pending")).json()["pending"]
    mine = next(p for p in pending if p["request_id"] == rid)
    assert mine["is_mine"] and not mine["can_approve"]
    r = await approve(conn, client, rid)
    assert r.status_code == 409
    assert "Self-approval" in r.json()["reason"]


async def test_small_payout_still_needs_a_colleague(conn, client):
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    rid = await make_request(conn, amount=SMALL)
    assert (await client.post(f"/fulfilment/requests/{rid}/dispatch")).status_code == 409
    await _ask(conn, client, rid)
    _, ok = await _approve_as(conn, rid, "fulfilment")
    assert ok.status_code == 200, ok.text


async def test_large_approval_by_fulfilment_is_not_honoured_later(conn):
    """An approval written any other way is checked again when money moves."""
    rid = await make_request(conn, amount=LARGE)
    await conn.execute(
        """INSERT INTO payout_approvals
               (request_id, requested_by, amount_pence, recipient_details, approved_by,
                approved_at, status, approver_role, method)
           VALUES ($1, 'A', $2, '{"name": "Naivas", "type": "retailer"}', 'B', now(),
                   'approved', 'fulfilment', 'voucher')""",
        rid,
        LARGE,
    )
    assert not await approved_recipient(conn, rid, "B", method="voucher")
    await conn.execute("UPDATE payout_approvals SET approver_role = 'finance'")
    assert await approved_recipient(conn, rid, "B", method="voucher")


async def test_failed_settlement_leaves_the_approval_pending(conn, client):
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    rid = await make_request(conn, amount=LARGE)
    await _ask(conn, client, rid)
    await conn.execute("UPDATE requests SET status = 'withdrawn' WHERE id = $1", rid)
    _, r = await _approve_as(conn, rid, "finance")
    assert r.status_code == 409
    status = await conn.fetchval(
        "SELECT status FROM payout_approvals WHERE request_id = $1", rid
    )
    assert status == "pending"


async def test_large_voucher_needs_approval_first(conn, client):
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    body = {"partner_name": "Naivas Kibera", "partner_type": "retailer"}
    rid = await make_request(conn, amount=LARGE)
    url = f"/fulfilment/requests/{rid}/voucher"
    assert (await client.post(url, json=body)).status_code == 409
    await _ask(conn, client, rid, "voucher")
    assert (await client.post(url, json=body)).status_code == 409
    _, ok = await _approve_as(conn, rid, "finance")
    assert ok.status_code == 200
    assert (await client.post(url, json=body)).status_code == 200


async def test_kplc_token_recorded_by_the_person_who_asked(conn, client):
    me = await make_person(conn, "fulfilment")
    await sign_in(conn, client, me)
    await client.post("/admin/institutions", json={"name": "KPLC Prepaid", "type": "utility"})
    await conn.execute(
        """INSERT INTO requesters (token_hash, phone_encrypted, phone_hash)
           VALUES ('tok-console', $1, 'console-test-hash') ON CONFLICT DO NOTHING""",
        encrypt_phone("+254700000001"),
    )
    rid = await make_request(conn, amount=LARGE)
    url = f"/admin/institutional-payments/{rid}/confirm"
    body = {"bank_transaction_ref": "BANK-778", "kplc_token": "1234-5678-9012"}
    with patch("mtc.routes.institutional.send_sms", new_callable=AsyncMock) as sms:
        sms.return_value = {"ok": True}
        assert (await client.post(url, json=body)).status_code == 403
        await _ask(conn, client, rid, "kplc_token")
        assert (await client.post(url, json=body)).status_code == 403
        _, ok = await _approve_as(conn, rid, "finance")
        assert ok.status_code == 200, ok.text
        async with browser() as stranger:
            await sign_in(conn, stranger, await make_person(conn, "fulfilment"))
            assert (await stranger.post(url, json=body)).status_code == 403
        done = await client.post(url, json=body)
        assert done.status_code == 200, done.text
    actor = await conn.fetchval(
        "SELECT actor_id FROM audit_log WHERE action = $1", f"Recorded KPLC payment for {rid}"
    )
    assert actor == me.id


async def test_kplc_token_needs_a_phone_before_anyone_pays(conn, client):
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    rid = await make_request(conn)
    await conn.execute("DELETE FROM requesters WHERE token_hash = 'tok-console'")
    r = await client.post(
        f"/admin/payouts/{rid}/request",
        json={"method": "kplc_token", **await recipient_for(conn, rid, "kplc_token")},
    )
    assert r.status_code == 409 and "phone" in r.text


# ── Requests ───────────────────────────────────────────────────────────────


async def test_review_a_tier_three_request(conn, client):
    auditor = await make_person(conn, "audit", name="Grace Audit")
    await sign_in(conn, client, auditor)
    good = await make_request(conn, amount=LARGE, tier=3, status="pending_check")
    bad = await make_request(conn, amount=LARGE, tier=3, status="pending_check")

    r = await client.get("/console/requests", params={"status": "pending_check", "tier": 3})
    assert {good, bad} <= {x["id"] for x in r.json()["requests"]}
    assert (await client.post(f"/console/requests/{good}/approve")).json()["status"] == "verified"
    assert (await client.post(f"/console/requests/{bad}/reject", json={})).status_code == 422
    r = await client.post(
        f"/console/requests/{bad}/reject", json={"reason": "Bill is for another year"}
    )
    assert r.json()["status"] == "rejected"

    detail = (await client.get(f"/console/requests/{bad}")).json()
    assert detail["status"] == "rejected" and not detail["can_review"]
    assert any(
        h["actor_name"] == "Grace Audit" and "another year" in h["action"]
        for h in detail["history"]
    )


async def test_fulfilment_reads_requests_but_cannot_review(conn, client):
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    rid = await make_request(conn, status="pending_check", tier=3)
    detail = await client.get(f"/console/requests/{rid}")
    assert detail.status_code == 200 and detail.json()["can_review"] is False
    assert "hashed_object_id" not in detail.json() and "token_hash" not in detail.text
    assert (await client.post(f"/console/requests/{rid}/approve")).status_code == 403
    assert (await client.get(f"/audit/evidence/{rid}/photo")).status_code == 403


async def test_home_shows_only_what_the_role_allows(conn, client):
    await sign_in(conn, client, await make_person(conn, "finance"))
    assert set((await client.get("/console/home")).json()) == {"approvals"}
    async with browser() as c:
        await sign_in(conn, c, await make_person(conn, "admin", "audit"))
        assert set((await c.get("/console/home")).json()) == {"admin", "approvals", "audit"}

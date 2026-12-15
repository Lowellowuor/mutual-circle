"""Paystack transfers and vouchers as the console drives them.

Paystack is an httpx.MockTransport and SMS is patched, so nothing leaves the test.
"""

import hashlib
import hmac
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest_asyncio

import mtc.paystack.client as paystack
from mtc.config import settings
from mtc.crypto import encrypt_phone
from mtc.ledger.post import post_transaction
from mtc.ledger.reconcile import reconcile
from tests.console_helpers import (
    approval_id,
    approve,
    browser,
    client,
    conn,
    make_person,
    make_request,
    sign_in,
)

__all__ = ["client", "conn"]  # pytest fixtures
AMOUNT = 900_000
FEE = 8_000
SECRET = "sk_test_" + "0" * 40


class FakePaystack:
    """Remembers what it was sent. `transfer` and `lookup` decide the replies."""

    def __init__(self):
        self.recipients: list[dict] = []
        self.transfers: list[dict] = []
        self.transfer = lambda: httpx.Response(
            200, json={"status": True, "data": {"transfer_code": "TRF_1", "status": "pending"}}
        )
        self.lookup = lambda: httpx.Response(404, json={"status": False, "message": "No"})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/transferrecipient":
            self.recipients.append(json.loads(request.content))
            return httpx.Response(
                201, json={"status": True, "data": {"recipient_code": "RCP_school"}}
            )
        if path == "/transfer":
            self.transfers.append(json.loads(request.content))
            return self.transfer()
        if path.startswith("/transfer/verify/"):
            return self.lookup()
        raise AssertionError(f"Unexpected call to Paystack: {path}")

    @property
    def references(self) -> list[str]:
        return [t["reference"] for t in self.transfers]


def _status(value: str):
    return lambda: httpx.Response(200, json={"status": True, "data": {"status": value}})


def _timeout():
    raise httpx.ReadTimeout("no reply")


@pytest_asyncio.fixture
async def payout(conn, client, monkeypatch):
    """A large school fee, asked for as a transfer and waiting for approval."""
    fake = FakePaystack()
    monkeypatch.setattr(paystack, "_transport", httpx.MockTransport(fake))
    monkeypatch.setattr(settings, "paystack_secret_key", SECRET)
    monkeypatch.setattr(settings, "paystack_webhook_secret", "")
    monkeypatch.setattr(settings, "min_pool_reserve_pence", 0)
    monkeypatch.setattr(settings, "payout_second_approver_threshold_pence", 500_000)
    rid = await make_request(conn, amount=AMOUNT, tier=3, category="school_fee")
    await conn.execute(
        """UPDATE requests SET metadata = '{"raw_object_id": "ADM-204"}' WHERE id = $1""", rid
    )
    await conn.execute(
        """INSERT INTO requesters (token_hash, phone_encrypted, phone_hash)
           VALUES ('tok-console', $1, 'console-test-hash') ON CONFLICT DO NOTHING""",
        encrypt_phone("+254700000001"),
    )
    await post_transaction(
        conn,
        object_hash=f"seed-{rid}",
        category="donation",
        amount_pence=50_000_000,
        settled_by_hash="seed",
        postings=[("CASH", 50_000_000), ("DONATIONS_IN", -50_000_000)],
    )
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    school = await client.post(
        "/admin/institutions",
        json={"name": "Olympic Primary", "type": "school", "paybill_number": "522522"},
    )
    assert school.status_code == 200, school.text
    asked = await client.post(
        f"/admin/payouts/{rid}/request",
        json={"method": "transfer", "institution_id": school.json()["id"]},
    )
    assert asked.status_code == 200, asked.text

    async with browser() as finance:
        approver = await make_person(conn, "finance")
        await sign_in(conn, finance, approver)

        async def again():
            return await finance.post(
                f"/admin/institutional-payments/{rid}/disburse"
                f"?institution_id={school.json()['id']}"
            )

        async def webhook(event: str, reference: str) -> httpx.Response:
            raw = json.dumps({"event": event, "data": {"reference": reference}}).encode()
            signature = hmac.new(SECRET.encode(), raw, hashlib.sha512).hexdigest()
            async with browser() as paystack_server:
                return await paystack_server.post(
                    "/paystack/webhook",
                    content=raw,
                    headers={"X-Paystack-Signature": signature},
                )

        async def state() -> tuple[str, str]:
            return tuple(
                await conn.fetchrow(
                    """SELECT r.status, ip.status FROM requests r
                       JOIN institutional_payments ip ON ip.request_id = r.id WHERE r.id = $1""",
                    rid,
                )
            )

        async def cash() -> int:
            return (await reconcile(conn))["cash_pence"]

        with patch("mtc.routes.payments.send_sms", new_callable=AsyncMock) as sms:
            yield SimpleNamespace(
                rid=rid, paystack=fake, finance=finance, approver=approver, sms=sms,
                approve=lambda: approve(conn, finance, rid),
                again=again, webhook=webhook, state=state, cash=cash,
            )


async def test_transfer_with_second_approval(conn, client, payout):
    before = await payout.cash()
    assert (await approve(conn, client, payout.rid)).status_code == 409
    async with browser() as colleague:
        await sign_in(conn, colleague, await make_person(conn, "fulfilment"))
        r = await approve(conn, colleague, payout.rid)
        assert r.status_code == 409 and "finance or admin" in r.json()["reason"]
    assert payout.paystack.transfers == []

    r = await payout.approve()
    assert r.status_code == 200, r.text
    assert r.json()["disbursement"]["status"] == "processing"
    [sent] = payout.paystack.transfers
    assert (sent["amount"], sent["recipient"]) == (AMOUNT, "RCP_school")
    assert await payout.state() == ("disbursing", "processing")
    queue = (await client.get("/admin/institutional-payments/queue")).json()
    assert payout.rid in [p["request_id"] for p in queue["in_progress"]]

    # Nothing counts as paid until Paystack says so.
    assert await payout.cash() == before
    done = await payout.webhook("transfer.success", sent["reference"])
    assert done.json()["status"] == "transfer_paid"
    assert await payout.state() == ("fulfilled", "paid")
    assert await payout.cash() == before - AMOUNT - FEE
    payout.sms.assert_awaited_once()
    assert payout.sms.await_args.kwargs["phone"] == "+254700000001"

    repeat = await payout.webhook("transfer.success", sent["reference"])
    assert repeat.json()["status"] == "duplicate"
    assert await payout.cash() == before - AMOUNT - FEE
    actor = await conn.fetchval(
        """SELECT actor_id FROM audit_log WHERE action = 'institutional_disburse_initiated'
           AND metadata->>'request_id' = $1""",
        payout.rid,
    )
    assert actor == payout.approver.id


async def test_paybill_recipient_and_account_number(payout):
    """Paystack needs the business recipient type, and whose account to credit."""
    [recipient] = payout.paystack.recipients
    assert (recipient["type"], recipient["bank_code"], recipient["account_number"]) == (
        "mobile_money_business",
        "MPPAYBILL",
        "522522",
    )
    await payout.approve()
    assert payout.paystack.transfers[0]["account_reference"] == "ADM-204"


async def test_refused_transfer_can_be_sent_again(payout):
    payout.paystack.transfer = lambda: httpx.Response(
        400, json={"status": False, "message": "Your balance is not enough"}
    )
    r = await payout.approve()
    assert r.status_code == 502 and "Approved but disbursement failed" in r.json()["reason"]
    assert await payout.state() == ("verified", "failed")
    waiting = (await payout.finance.get("/admin/payouts/pending")).json()["unsent_transfers"]
    assert payout.rid in [w["request_id"] for w in waiting]

    payout.paystack.transfer = FakePaystack().transfer
    r = await payout.again()
    assert r.status_code == 200 and not r.json()["already_sent"]
    # Paystack had no record, so the same reference is used: it can only pay once.
    assert len(set(payout.paystack.references)) == 1
    assert await payout.state() == ("disbursing", "processing")


async def test_timeout_is_never_paid_twice(conn, payout):
    """The reply was lost but the money moved. Sending again must find that out."""
    before = await payout.cash()
    payout.paystack.transfer = _timeout
    assert (await payout.approve()).status_code == 502

    payout.paystack.lookup = _timeout
    r = await payout.again()
    assert r.status_code == 502 and "nothing was sent" in r.json()["reason"]

    payout.paystack.lookup = _status("pending")
    r = await payout.again()
    assert (r.json()["already_sent"], r.json()["status"]) == (True, "processing")
    assert await payout.state() == ("disbursing", "processing")
    assert len(payout.paystack.transfers) == 1

    done = await payout.webhook("transfer.success", payout.paystack.references[0])
    assert done.json()["status"] == "transfer_paid"
    assert await payout.cash() == before - AMOUNT - FEE


async def test_timeout_that_had_succeeded_is_recorded_not_resent(conn, payout):
    before = await payout.cash()
    payout.paystack.transfer = _timeout
    await payout.approve()
    payout.paystack.lookup = _status("success")
    r = await payout.again()
    assert (r.json()["already_sent"], r.json()["status"]) == (True, "paid")
    assert len(payout.paystack.transfers) == 1
    assert await payout.state() == ("fulfilled", "paid")
    assert await payout.cash() == before - AMOUNT - FEE
    late = await payout.webhook("transfer.success", payout.paystack.references[0])
    assert late.json()["status"] == "duplicate"


async def test_failed_at_paystack_gets_a_new_reference(payout):
    await payout.approve()
    [first] = payout.paystack.references
    failed = await payout.webhook("transfer.failed", first)
    assert failed.json()["status"] == "transfer_failed"
    assert await payout.state() == ("verified", "failed")
    payout.paystack.lookup = _status("failed")
    assert (await payout.again()).status_code == 200
    assert len(set(payout.paystack.references)) == 2


async def test_reversed_money_comes_back_and_can_be_sent_again(payout):
    before = await payout.cash()
    await payout.approve()
    [first] = payout.paystack.references
    await payout.webhook("transfer.success", first)
    back = await payout.webhook("transfer.reversed", first)
    assert back.status_code == 200 and back.json()["status"] == "transfer_reversed"
    assert await payout.state() == ("verified", "reversed")
    assert await payout.cash() == before
    # A late copy of the old success changes nothing.
    assert (await payout.webhook("transfer.success", first)).json()["status"] == "duplicate"

    assert (await payout.again()).status_code == 200
    second = payout.paystack.references[-1]
    assert second != first
    paid = await payout.webhook("transfer.success", second)
    assert paid.json()["status"] == "transfer_paid"
    assert await payout.cash() == before - AMOUNT - FEE


async def test_only_the_approver_can_send_again(conn, client, payout):
    payout.paystack.transfer = _timeout
    await payout.approve()
    async with browser() as other:
        await sign_in(conn, other, await make_person(conn, "finance"))
        recipient = await conn.fetchval(
            "SELECT recipient FROM payout_approvals WHERE request_id = $1", payout.rid
        )
        r = await other.post(
            f"/admin/institutional-payments/{payout.rid}/disburse?institution_id={recipient}"
        )
    assert r.status_code == 403
    assert len(payout.paystack.transfers) == 1


# ── Vouchers ───────────────────────────────────────────────────────────────

VOUCHER = {"partner_name": "Mbagathi Hospital", "partner_type": "hospital"}


async def _ask_for_voucher(client, rid):
    r = await client.post(f"/admin/payouts/{rid}/request", json={"method": "voucher", **VOUCHER})
    assert r.status_code == 200, r.text


async def test_voucher_from_request_to_redemption(conn, client, monkeypatch):
    monkeypatch.setattr(settings, "payout_second_approver_threshold_pence", 500_000)
    me = await make_person(conn, "fulfilment")
    await sign_in(conn, client, me)
    rid = await make_request(conn, amount=AMOUNT, tier=3, category="hospital_invoice")
    url = f"/fulfilment/requests/{rid}/voucher"
    await _ask_for_voucher(client, rid)
    r = await client.post(url, json=VOUCHER)
    assert r.status_code == 409 and "must approve" in r.json()["reason"]
    async with browser() as finance:
        await sign_in(conn, finance, await make_person(conn, "finance"))
        assert (await approve(conn, finance, rid)).status_code == 200
        # Approving is not issuing, and finance cannot do it.
        assert (await finance.post(url, json=VOUCHER)).status_code == 403

    voucher = (await client.post(url, json=VOUCHER)).json()
    assert len(voucher["pin"]) == 6 and voucher["max_value_pence"] == AMOUNT
    row = await conn.fetchrow("SELECT * FROM vouchers WHERE request_id = $1", rid)
    assert row["issued_by"] == me.id and voucher["pin"] not in row["pin_hash"]
    assert await conn.fetchval("SELECT status FROM requests WHERE id = $1", rid) == (
        "voucher_issued"
    )
    assert (await client.post(url, json=VOUCHER)).status_code == 409  # one per request

    used = await client.post(
        "/fulfilment/redeem",
        json={"pin": voucher["pin"], "amount_pence": AMOUNT, "partner_name": "Mbagathi Hospital"},
    )
    assert used.status_code == 200, used.text
    assert await conn.fetchval("SELECT status FROM vouchers WHERE request_id = $1", rid) == (
        "redeemed"
    )


async def test_rejected_payout_cannot_become_a_voucher(conn, client):
    """Even a small one: the rejection stands."""
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    rid = await make_request(conn, amount=50_000, category="hospital_invoice")
    await _ask_for_voucher(client, rid)
    async with browser() as colleague:
        await sign_in(conn, colleague, await make_person(conn, "fulfilment"))
        r = await colleague.post(
            f"/admin/payouts/{rid}/reject",
            json={"reason": "Bill looks altered", "approval_id": await approval_id(conn, rid)},
        )
        assert r.status_code == 200
    r = await client.post(f"/fulfilment/requests/{rid}/voucher", json=VOUCHER)
    assert r.status_code == 409 and "rejected" in r.json()["reason"]

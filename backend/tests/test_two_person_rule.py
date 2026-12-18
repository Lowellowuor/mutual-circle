"""One person can never issue a voucher or pay out, whatever the amount.

These tests skip the console and call the API directly. The lone person holds
admin and fulfilment, the most any one account can hold.
"""

import json

import httpx
import pytest
import pytest_asyncio

import mtc.paystack.client as paystack
from mtc.config import settings
from mtc.crypto import encrypt_phone
from mtc.ledger.post import post_transaction
from mtc.payouts.recipient import institution_recipient, voucher_recipient
from tests.console_helpers import (
    approval_id,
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

THRESHOLD = 500_000
AMOUNTS = [1, 50_000, THRESHOLD, THRESHOLD + 1, 900_000]
METHODS = [None, "settlement", "transfer", "kplc_token", "voucher"]
VOUCHER = {"partner_name": "Naivas Kibera", "partner_type": "retailer"}


@pytest_asyncio.fixture
async def bank(conn, monkeypatch):
    """Everything a payout needs except a second person. Records calls to Paystack."""
    calls: list[str] = []

    def unreachable(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(400, json={"status": False, "message": "No"})

    monkeypatch.setattr(paystack, "_transport", httpx.MockTransport(unreachable))
    monkeypatch.setattr(settings, "paystack_secret_key", "sk_test_" + "0" * 40)
    monkeypatch.setattr(settings, "min_pool_reserve_pence", 0)
    monkeypatch.setattr(settings, "payout_second_approver_threshold_pence", THRESHOLD)
    await conn.execute("UPDATE institutions SET active = FALSE WHERE type = 'utility'")
    await conn.execute(
        """INSERT INTO institutions (name, type, active, paystack_recipient_code)
           VALUES ('KPLC', 'utility', TRUE, 'RCP_kplc')"""
    )
    await conn.execute(
        """INSERT INTO requesters (token_hash, phone_encrypted, phone_hash)
           VALUES ('tok-console', $1, 'console-test-hash') ON CONFLICT DO NOTHING""",
        encrypt_phone("+254700000001"),
    )
    await post_transaction(
        conn,
        object_hash="two-person-seed",
        category="donation",
        amount_pence=50_000_000,
        settled_by_hash="seed",
        postings=[("CASH", 50_000_000), ("DONATIONS_IN", -50_000_000)],
    )
    return calls


async def _try_everything(conn, client, rid: str, prefix: str = "") -> dict[str, httpx.Response]:
    """Every route that issues a voucher or moves money, called directly."""
    seen = {"approval_id": await approval_id(conn, rid)}
    routes = {
        f"/fulfilment/requests/{rid}/voucher": VOUCHER,
        f"/fulfilment/requests/{rid}/dispatch": None,
        f"/admin/institutional-payments/{rid}/disburse": None,
        f"/admin/institutional-payments/{rid}/confirm": {
            "bank_transaction_ref": "BANK-1",
            "kplc_token": "1234-5678-9012",
        },
        f"/admin/payouts/{rid}/approve": seen,
        f"/admin/payouts/{rid}/approve-and-disburse": seen,
    }
    return {path: await client.post(prefix + path, json=body) for path, body in routes.items()}


async def _money_out(conn, rid: str) -> tuple:
    return (
        await conn.fetchval("SELECT status FROM requests WHERE id = $1", rid),
        await conn.fetchval("SELECT count(*) FROM vouchers WHERE request_id = $1", rid),
        await conn.fetchval(
            "SELECT count(*) FROM institutional_payments WHERE request_id = $1", rid
        ),
        await conn.fetchval(
            "SELECT count(*) FROM ledger_entries WHERE object_hash <> 'two-person-seed'"
            " AND created_at = now()"  # this transaction only
        ),
    )


NOTHING = ("verified", 0, 0, 0)


def _all_refused(replies: dict[str, httpx.Response]) -> None:
    allowed = {path: r.text for path, r in replies.items() if r.status_code not in (403, 409)}
    assert not allowed


@pytest.mark.parametrize("prefix", ["", "/api/v1"])
@pytest.mark.parametrize("amount", AMOUNTS)
async def test_one_person_cannot_pay_out_any_amount(conn, client, bank, amount, prefix):
    await sign_in(conn, client, await make_person(conn, "admin", "fulfilment"))
    untouched = await make_request(conn, amount=amount)
    _all_refused(await _try_everything(conn, client, untouched, prefix))
    assert await _money_out(conn, untouched) == NOTHING

    # Asking first, by any method, does not help either.
    for method in METHODS:
        rid = await make_request(conn, amount=amount)
        body = await recipient_for(conn, rid, method)
        if method:
            body["method"] = method
        asked = await client.post(f"{prefix}/admin/payouts/{rid}/request", json=body)
        assert asked.status_code == 200, asked.text
        _all_refused(await _try_everything(conn, client, rid, prefix))
        assert await _money_out(conn, rid) == NOTHING
    assert bank == []


@pytest.mark.parametrize("amount", AMOUNTS)
async def test_an_approval_by_the_same_person_never_counts(conn, client, bank, amount):
    """Even if such a record got into the database some other way."""
    me = await make_person(conn, "admin", "fulfilment")
    await sign_in(conn, client, me)
    for method in METHODS:
        rid = await make_request(conn, amount=amount)
        await conn.execute(
            """INSERT INTO payout_approvals (request_id, requested_by, approved_by, approved_at,
                                             status, approver_role, amount_pence, method,
                                             recipient_details)
               VALUES ($1, $2, $2, now(), 'approved', 'admin', $3, $4, $5)""",
            rid,
            me.id,
            amount,
            method,
            json.dumps(
                voucher_recipient(**VOUCHER)
                if method == "voucher"
                else await institution_recipient(
                    conn,
                    {"category": "utility", "reference": "12345678"},
                    method or "settlement",
                    (await recipient_for(conn, rid, method))["institution_id"],
                )
            ),
        )
        _all_refused(await _try_everything(conn, client, rid))
        assert await _money_out(conn, rid) == NOTHING
    assert bank == []


@pytest.mark.parametrize("method", ["settlement", "voucher"])
@pytest.mark.parametrize(
    ("amount", "role", "expected"),
    [
        (1, "fulfilment", 200),
        (THRESHOLD, "fulfilment", 200),
        (THRESHOLD, "finance", 200),
        (THRESHOLD + 1, "fulfilment", 409),
        (THRESHOLD + 1, "finance", 200),
        (THRESHOLD + 1, "admin", 200),
        (1, "audit", 403),
        (1, "enrolment", 403),
    ],
)
async def test_who_may_be_the_second_person(
    conn, client, bank, method, amount, role, expected
):
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    rid = await make_request(conn, amount=amount)
    await client.post(
        f"/admin/payouts/{rid}/request",
        json={"method": method, **await recipient_for(conn, rid, method)},
    )
    async with browser() as other:
        await sign_in(conn, other, await make_person(conn, role))
        decided = await approve(conn, other, rid)
    assert decided.status_code == expected, decided.text
    if method == "voucher":
        issued = await client.post(f"/fulfilment/requests/{rid}/voucher", json=VOUCHER)
        assert issued.status_code == (200 if expected == 200 else 409)
    paid_status = "voucher_issued" if method == "voucher" else "submitted_to_partner"
    status, vouchers, _, ledger_entries = await _money_out(conn, rid)
    if expected == 200:
        assert status == paid_status
        assert (vouchers, ledger_entries) == ((1, 0) if method == "voucher" else (0, 1))
    else:
        assert (status, vouchers, ledger_entries) == ("verified", 0, 0)


async def test_a_bystander_cannot_use_someone_elses_approval(conn, client, bank):
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    rid = await make_request(conn)
    await client.post(f"/admin/payouts/{rid}/request", json={"method": "voucher", **VOUCHER})
    async with browser() as approver, browser() as bystander:
        await sign_in(conn, approver, await make_person(conn, "finance"))
        assert (await approve(conn, approver, rid)).status_code == 200
        await sign_in(conn, bystander, await make_person(conn, "fulfilment"))
        _all_refused(await _try_everything(conn, bystander, rid))
    assert await _money_out(conn, rid) == NOTHING


async def test_an_approval_covers_one_way_of_paying(conn, client, bank):
    """Approved as a transfer, then Paystack failed: that is not leave to issue a voucher.

    Otherwise a transfer that did go through could be paid again another way.
    """
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    rid = await make_request(conn)
    await client.post(
        f"/admin/payouts/{rid}/request",
        json={"method": "transfer", **await recipient_for(conn, rid, "transfer")},
    )
    async with browser() as approver:
        await sign_in(conn, approver, await make_person(conn, "finance"))
        r = await approve(conn, approver, rid, "approve-and-disburse")
        assert r.status_code == 502, r.text
    assert bank == ["/transfer"]
    _all_refused(await _try_everything(conn, client, rid))
    assert (await _money_out(conn, rid))[:2] == ("verified", 0)
    assert await conn.fetchval(
        "SELECT status FROM institutional_payments WHERE request_id = $1", rid
    ) == "failed"

"""An approval covers one recipient and one amount. Change either and it is void.

Everything here calls the API directly, as someone skipping the console would.
Paystack is an httpx.MockTransport, so nothing leaves the test.
"""

from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio

import mtc.paystack.client as paystack
from mtc.config import settings
from mtc.crypto import encrypt_phone
from mtc.ledger.post import post_transaction
from mtc.tokens.hmac import issue_token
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
AMOUNT = 60_000
NAIVAS = {"partner_name": "Naivas Kibera", "partner_type": "retailer"}
OTHER_SHOP = {"partner_name": "Quickmart Ngong", "partner_type": "retailer"}
TOKEN = {"bank_transaction_ref": "BANK-1", "kplc_token": "1234-5678-9012"}


@pytest_asyncio.fixture
async def office(conn, client, monkeypatch):
    """`client` asks, `finance` approves. Paystack's replies can be changed."""
    sent: list[str] = []
    fake = SimpleNamespace(
        sent=sent,
        transfer=lambda: httpx.Response(
            200, json={"status": True, "data": {"transfer_code": "TRF_1", "status": "pending"}}
        ),
        lookup=lambda: httpx.Response(404, json={"status": False, "message": "No"}),
    )

    def paystack_server(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/transfer":
            sent.append(request.content.decode())
            return fake.transfer()
        return fake.lookup()

    monkeypatch.setattr(paystack, "_transport", httpx.MockTransport(paystack_server))
    monkeypatch.setattr(settings, "paystack_secret_key", "sk_test_" + "0" * 40)
    monkeypatch.setattr(settings, "min_pool_reserve_pence", 0)
    monkeypatch.setattr("mtc.routes.institutional.send_sms", _sms)
    await conn.execute(
        """INSERT INTO requesters (token_hash, phone_encrypted, phone_hash)
           VALUES ('tok-console', $1, 'console-test-hash') ON CONFLICT DO NOTHING""",
        encrypt_phone("+254700000001"),
    )
    await post_transaction(
        conn,
        object_hash="recipient-seed",
        category="donation",
        amount_pence=50_000_000,
        settled_by_hash="seed",
        postings=[("CASH", 50_000_000), ("DONATIONS_IN", -50_000_000)],
    )
    fake.kplc = await _institution(conn, "KPLC Prepaid", "utility", "888880")
    fake.other = await _institution(conn, "Someone Else", "utility", "111111")
    await sign_in(conn, client, await make_person(conn, "fulfilment"))
    async with browser() as finance:
        await sign_in(conn, finance, await make_person(conn, "finance"))
        fake.finance = finance
        yield fake


async def _sms(**_):
    return {"ok": True}


def _timeout():
    raise httpx.ReadTimeout("no reply")


async def _institution(conn, name, kind, paybill, account=None) -> str:
    return str(
        await conn.fetchval(
            """INSERT INTO institutions (name, type, paybill_number, account_number,
                                         paystack_recipient_code)
               VALUES ($1, $2, $3, $4, 'RCP_' || $3) RETURNING id""",
            name,
            kind,
            paybill,
            account,
        )
    )


async def _ask(client, rid, method, to, prefix=""):
    return await client.post(
        f"{prefix}/admin/payouts/{rid}/request", json={"method": method, **to}
    )


async def _approval(conn, rid):
    return await conn.fetchrow("SELECT * FROM payout_approvals WHERE request_id = $1", rid)


async def _nothing_paid(conn, rid) -> None:
    assert await conn.fetchval("SELECT status FROM requests WHERE id = $1", rid) == "verified"
    assert not await conn.fetchval("SELECT count(*) FROM vouchers WHERE request_id = $1", rid)
    assert not await conn.fetchval(
        "SELECT count(*) FROM institutional_payments WHERE request_id = $1 AND status <> 'failed'",
        rid,
    )


# ── Asking ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("prefix", ["", "/api/v1"])
@pytest.mark.parametrize("method", ["settlement", "transfer", "kplc_token", "voucher"])
async def test_nothing_can_be_asked_for_without_a_recipient(conn, client, office, method, prefix):
    rid = await make_request(conn, amount=AMOUNT)
    r = await _ask(client, rid, method, {}, prefix)
    assert r.status_code == 409, r.text
    assert await _approval(conn, rid) is None


async def test_the_recipient_must_fit_the_bill(conn, client, office):
    rid = await make_request(conn, amount=AMOUNT)
    school = await _institution(conn, "Olympic Primary", "school", "522522")
    closed = await _institution(conn, "Closed Power", "utility", "222222")
    await conn.execute("UPDATE institutions SET active = FALSE WHERE id = $1", closed)
    unknown = "00000000-0000-4000-8000-000000000000"
    for wrong in (school, closed, unknown):
        r = await _ask(client, rid, "settlement", {"institution_id": wrong})
        assert r.status_code == 409, r.text
    mixed = {"institution_id": office.kplc, **NAIVAS}
    assert (await _ask(client, rid, "voucher", mixed)).status_code == 409
    assert (await _ask(client, rid, "settlement", mixed)).status_code == 409
    assert (await _ask(client, rid, "voucher", {**NAIVAS, "partner_name": "   "})).status_code == 409
    assert await _approval(conn, rid) is None


async def test_the_approver_sees_who_is_paid(conn, client, office):
    bill = await make_request(conn, amount=AMOUNT)
    shop = await make_request(conn, amount=AMOUNT)
    await _ask(client, bill, "transfer", {"institution_id": office.kplc})
    await _ask(client, shop, "voucher", NAIVAS)
    pending = (await office.finance.get("/admin/payouts/pending")).json()["pending"]
    seen = {p["request_id"]: p for p in pending}
    assert seen[bill]["amount_pence"] == AMOUNT
    assert seen[bill]["recipient"] == {
        "type": "utility",
        "name": "KPLC Prepaid",
        "institution_id": office.kplc,
        "paybill_number": "888880",
        "account_number": "12345678",
    }
    assert (seen[shop]["recipient"]["name"], seen[shop]["recipient"]["type"]) == (
        "Naivas Kibera",
        "retailer",
    )
    detail = (await office.finance.get(f"/admin/payouts/{bill}")).json()
    assert detail["recipient"] == seen[bill]["recipient"] and "RCP_" not in str(detail)


async def test_the_institutions_own_account_wins(conn, client, office):
    rid = await make_request(conn, amount=AMOUNT, category="school_fee")
    school = await _institution(conn, "Olympic Primary", "school", "522522", "FEES-01")
    r = await _ask(client, rid, "transfer", {"institution_id": school})
    assert r.json()["recipient"]["account_number"] == "FEES-01"
    assert (await approve(conn, office.finance, rid)).status_code == 200
    assert '"account_reference":"FEES-01"' in office.sent[0].replace(" ", "")


# ── Approving ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("prefix", ["", "/api/v1"])
async def test_approving_an_out_of_date_screen_is_refused(conn, client, office, prefix):
    """Opened for one shop, changed to another, then approved."""
    rid = await make_request(conn, amount=AMOUNT)
    await _ask(client, rid, "voucher", NAIVAS, prefix)
    opened = {"approval_id": await approval_id(conn, rid)}
    r = await _ask(client, rid, "voucher", OTHER_SHOP, prefix)
    assert r.json()["cancelled_earlier_approval"] is True
    url = f"{prefix}/admin/payouts/{rid}"
    for action, body in (("approve", opened), ("reject", {**opened, "reason": "Wrong shop"})):
        r = await office.finance.post(f"{url}/{action}", json=body)
        assert r.status_code == 409 and "changed since" in r.json()["reason"]
    assert (await _approval(conn, rid))["status"] == "pending"
    assert (await office.finance.post(f"{url}/approve")).status_code == 422
    assert (await approve(conn, office.finance, rid, prefix=prefix)).status_code == 200


async def test_the_same_details_twice_do_not_restart_anything(conn, client, office):
    rid = await make_request(conn, amount=AMOUNT)
    await _ask(client, rid, "voucher", NAIVAS)
    await approve(conn, office.finance, rid)
    r = await _ask(client, rid, "voucher", {**NAIVAS, "partner_name": " Naivas  Kibera "})
    assert r.status_code == 409
    assert (await _approval(conn, rid))["status"] == "approved"


# ── Changing after approval ────────────────────────────────────────────────


@pytest.mark.parametrize("prefix", ["", "/api/v1"])
async def test_changing_the_shop_needs_a_new_approval(conn, client, office, prefix):
    rid = await make_request(conn, amount=AMOUNT)
    voucher = f"{prefix}/fulfilment/requests/{rid}/voucher"
    await _ask(client, rid, "voucher", NAIVAS, prefix)
    await approve(conn, office.finance, rid)
    await _ask(client, rid, "voucher", OTHER_SHOP, prefix)
    row = await _approval(conn, rid)
    assert (row["status"], row["approved_by"], row["approver_role"]) == ("pending", None, None)
    assert (await client.post(voucher)).status_code == 409
    await _nothing_paid(conn, rid)

    await approve(conn, office.finance, rid)
    issued = await client.post(voucher)
    assert issued.status_code == 200, issued.text
    assert await conn.fetchval(
        "SELECT partner_name FROM vouchers WHERE request_id = $1", rid
    ) == "Quickmart Ngong"


@pytest.mark.parametrize("prefix", ["", "/api/v1"])
@pytest.mark.parametrize(
    "given", [OTHER_SHOP, {**NAIVAS, "partner_type": "hospital"}], ids=["name", "type"]
)
async def test_issuing_to_another_shop_cancels(conn, client, office, given, prefix):
    rid = await make_request(conn, amount=AMOUNT)
    voucher = f"{prefix}/fulfilment/requests/{rid}/voucher"
    await _ask(client, rid, "voucher", NAIVAS)
    await approve(conn, office.finance, rid)
    r = await client.post(voucher, json=given)
    assert r.status_code == 409 and "cancelled" in r.json()["reason"]
    assert (await _approval(conn, rid))["status"] == "cancelled"
    # Going back to the right shop does not revive it.
    assert (await client.post(voucher, json=NAIVAS)).status_code == 409
    await _nothing_paid(conn, rid)
    assert await conn.fetchval(
        "SELECT count(*) FROM audit_log WHERE target_hash = $1 AND action LIKE '%cancelled%'", rid
    ) == 1

    assert (await _ask(client, rid, "voucher", NAIVAS)).status_code == 200
    await approve(conn, office.finance, rid)
    assert (await client.post(voucher, json=NAIVAS)).status_code == 200


@pytest.mark.parametrize("prefix", ["", "/api/v1"])
async def test_paying_another_institution_cancels(conn, client, office, prefix):
    office.transfer = lambda: httpx.Response(400, json={"status": False, "message": "Low balance"})
    rid = await make_request(conn, amount=AMOUNT)
    await _ask(client, rid, "transfer", {"institution_id": office.kplc})
    assert (await approve(conn, office.finance, rid)).status_code == 502
    assert len(office.sent) == 1
    url = f"{prefix}/admin/institutional-payments/{rid}/disburse"
    r = await office.finance.post(url, params={"institution_id": office.other})
    assert r.status_code == 409 and "cancelled" in r.json()["reason"]
    assert (await office.finance.post(url)).status_code == 403
    assert len(office.sent) == 1

    token = await make_request(conn, amount=AMOUNT)
    await _ask(client, token, "kplc_token", {"institution_id": office.kplc})
    await approve(conn, office.finance, token)
    confirm = f"{prefix}/admin/institutional-payments/{token}/confirm"
    r = await client.post(confirm, json={**TOKEN, "institution_id": office.other})
    assert r.status_code == 409 and "cancelled" in r.json()["reason"]
    assert (await client.post(confirm, json=TOKEN)).status_code == 403
    await _nothing_paid(conn, token)


async def test_someone_uninvolved_cannot_cancel_it(conn, client, office):
    rid = await make_request(conn, amount=AMOUNT)
    await _ask(client, rid, "voucher", NAIVAS)
    await approve(conn, office.finance, rid)
    async with browser() as stranger:
        await sign_in(conn, stranger, await make_person(conn, "fulfilment"))
        r = await stranger.post(f"/fulfilment/requests/{rid}/voucher", json=OTHER_SHOP)
        assert r.status_code == 409
    assert (await _approval(conn, rid))["status"] == "approved"


CHANGES = {
    "amount": "UPDATE requests SET amount_pence = amount_pence + 1 WHERE id = $1",
    "account": """UPDATE requests SET metadata = metadata || '{"raw_object_id": "99999999"}'
                  WHERE id = $1""",
    "paybill": "UPDATE institutions SET paybill_number = '999999' WHERE id = $2 AND $1 <> ''",
    "own account": "UPDATE institutions SET account_number = 'NEW-1' WHERE id = $2 AND $1 <> ''",
    "name": "UPDATE institutions SET name = 'Other Power' WHERE id = $2 AND $1 <> ''",
    "transfer code": """UPDATE institutions SET paystack_recipient_code = 'RCP_new'
                        WHERE id = $2 AND $1 <> ''""",
    "closed": "UPDATE institutions SET active = FALSE WHERE id = $2 AND $1 <> ''",
}


@pytest.mark.parametrize("triggers", ["ENABLE", "DISABLE"])
@pytest.mark.parametrize("when", ["pending", "approved"])
@pytest.mark.parametrize("change", CHANGES)
async def test_a_change_behind_the_scenes_cancels(conn, client, office, change, when, triggers):
    """The database cancels it. If that were ever missing, approving and paying check too."""
    rid = await make_request(conn, amount=AMOUNT)
    await _ask(client, rid, "kplc_token", {"institution_id": office.kplc})
    opened = await approval_id(conn, rid)
    if when == "approved":
        assert (await approve(conn, office.finance, rid)).status_code == 200
    for table in ("requests", "institutions"):
        await conn.execute(f"ALTER TABLE {table} {triggers} TRIGGER USER")
    args = (rid, office.kplc) if "$2" in CHANGES[change] else (rid,)
    assert await conn.execute(CHANGES[change], *args) == "UPDATE 1"
    if triggers == "ENABLE":
        assert (await _approval(conn, rid))["status"] == "cancelled"

    if when == "pending":
        r = await office.finance.post(
            f"/admin/payouts/{rid}/approve", json={"approval_id": opened}
        )
    else:
        r = await client.post(f"/admin/institutional-payments/{rid}/confirm", json=TOKEN)
    assert r.status_code in (403, 409), r.text
    assert (await _approval(conn, rid))["status"] == "cancelled"
    await _nothing_paid(conn, rid)


async def test_an_approval_without_a_recipient_is_worthless(conn, client, office):
    """Records made before recipients were stored."""
    rid = await make_request(conn, amount=AMOUNT)
    await _ask(client, rid, "voucher", NAIVAS)
    await approve(conn, office.finance, rid)
    await conn.execute(
        "UPDATE payout_approvals SET recipient_details = NULL WHERE request_id = $1", rid
    )
    assert (await client.post(f"/fulfilment/requests/{rid}/voucher")).status_code == 409
    await _nothing_paid(conn, rid)


async def test_a_rejection_cannot_be_dodged_by_changing_the_recipient(conn, client, office):
    rid = await make_request(conn, amount=AMOUNT)
    await _ask(client, rid, "voucher", NAIVAS)
    body = {"approval_id": await approval_id(conn, rid), "reason": "Bill looks altered"}
    assert (await office.finance.post(f"/admin/payouts/{rid}/reject", json=body)).status_code == 200
    r = await _ask(client, rid, "voucher", OTHER_SHOP)
    assert r.status_code == 409 and "final" in r.json()["reason"]


# ── A transfer nobody is sure about ────────────────────────────────────────


async def _lost_transfer(conn, client, office) -> str:
    office.transfer = _timeout
    rid = await make_request(conn, amount=AMOUNT)
    await _ask(client, rid, "transfer", {"institution_id": office.kplc})
    assert (await approve(conn, office.finance, rid)).status_code == 502
    return rid


async def test_no_second_recipient_while_the_first_may_be_paid(conn, client, office):
    rid = await _lost_transfer(conn, client, office)
    other = {"institution_id": office.other}
    for lookup, status in (
        (_timeout, 502),
        (lambda: httpx.Response(404, json={"status": False, "message": "No"}), 409),
    ):
        office.lookup = lookup
        assert (await _ask(client, rid, "transfer", other)).status_code == status
        assert (await _approval(conn, rid))["status"] == "approved"

    await conn.execute(
        """UPDATE institutional_payments
           SET transfer_unresolved_since = clock_timestamp() - interval '2 hours'
           WHERE request_id = $1""",
        rid,
    )
    assert (await _ask(client, rid, "transfer", other)).status_code == 200


@pytest.mark.parametrize(
    ("found", "asked", "request_status"),
    [("failed", 200, "verified"), ("success", 409, "fulfilled"), ("pending", 409, "disbursing")],
)
async def test_what_paystack_says_decides(conn, client, office, found, asked, request_status):
    rid = await _lost_transfer(conn, client, office)
    office.lookup = lambda: httpx.Response(200, json={"status": True, "data": {"status": found}})
    assert (await _ask(client, rid, "voucher", NAIVAS)).status_code == asked
    assert await conn.fetchval("SELECT status FROM requests WHERE id = $1", rid) == request_status
    assert len(office.sent) == 1


async def test_without_a_paystack_key_the_method_can_be_changed(
    conn, client, office, monkeypatch
):
    """Nothing was sent, so there is nothing to wait for."""
    monkeypatch.setattr(settings, "paystack_secret_key", "")
    rid = await make_request(conn, amount=AMOUNT)
    await _ask(client, rid, "transfer", {"institution_id": office.kplc})
    assert (await approve(conn, office.finance, rid)).status_code == 502
    r = await _ask(client, rid, "settlement", {"institution_id": office.kplc})
    assert r.status_code == 200, r.text
    assert (await approve(conn, office.finance, rid)).status_code == 200


async def test_erasing_a_person_clears_their_account_number(conn, client, office):
    rid = await make_request(conn, amount=AMOUNT)
    await _ask(client, rid, "settlement", {"institution_id": office.kplc})
    assert (await approve(conn, office.finance, rid)).status_code == 200
    token = issue_token("+254700999111")
    await conn.execute(
        "UPDATE requests SET status = 'fulfilled', token_hash = $2 WHERE id = $1", rid, token
    )
    r = await client.post("/privacy/erase", headers={"X-Token": token})
    assert r.status_code == 200, r.text
    detail = (await office.finance.get(f"/admin/payouts/{rid}")).json()
    assert detail["recipient"]["account_number"] is None
    assert detail["recipient"]["name"] == "KPLC Prepaid"

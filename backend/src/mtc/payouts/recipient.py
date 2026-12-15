"""Who a payout goes to, written down before anyone approves it.

The same function describes the recipient when the payout is asked for and again
when it is paid. If the two differ, something changed and the approval is void.
"""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

import asyncpg

INSTITUTION_FOR = {
    "utility": "utility",
    "school_fee": "school",
    "hospital_invoice": "hospital",
}
VOUCHER_TYPES = ("retailer", "hospital")


class RecipientError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def tidy(name: str | None) -> str:
    return " ".join((name or "").split())


def voucher_recipient(partner_name: str | None, partner_type: str | None) -> dict[str, Any]:
    name = tidy(partner_name)
    if not name or partner_type not in VOUCHER_TYPES:
        raise RecipientError("Name the shop or hospital this voucher is for")
    return _details(type=partner_type, name=name)


async def institution_recipient(
    conn: asyncpg.Connection,
    request: Mapping[str, Any],
    method: str,
    institution_id: str | None,
) -> dict[str, Any]:
    """``request`` needs category and reference (the meter, admission or invoice number)."""
    wanted = INSTITUTION_FOR.get(request["category"])
    if method == "kplc_token" and wanted != "utility":
        raise RecipientError("Only electricity bills can be paid with a KPLC token")
    if not institution_id:
        raise RecipientError("Choose the institution to pay")
    try:
        key = UUID(institution_id)
    except ValueError as exc:
        raise RecipientError("That institution is not registered") from exc
    inst = await conn.fetchrow("SELECT * FROM institutions WHERE id = $1", key)
    if inst is None or not inst["active"]:
        raise RecipientError("That institution is not registered")
    if inst["type"] != wanted:
        raise RecipientError(f"{inst['name']} is the wrong kind of institution for this bill")

    # An institution's own account wins. Otherwise a paybill credits whatever
    # number is on the bill.
    account = inst["account_number"] or request["reference"]
    if method == "transfer" and not inst["paystack_recipient_code"]:
        raise RecipientError(f"{inst['name']} is not set up for Paystack transfers")
    if inst["paybill_number"] and not account:
        raise RecipientError("This bill has no account number for the paybill")
    return _details(
        type=inst["type"],
        name=inst["name"],
        institution_id=str(inst["id"]),
        paybill_number=inst["paybill_number"],
        account_number=account,
        recipient_code=inst["paystack_recipient_code"],
    )


def _details(**known: str | None) -> dict[str, Any]:
    fields = (
        "type",
        "name",
        "institution_id",
        "paybill_number",
        "account_number",
        "recipient_code",
    )
    return {field: known.get(field) for field in fields}


def shown(details: dict[str, Any] | None) -> dict[str, Any] | None:
    """What people see. Paystack's internal code means nothing to them."""
    if details is None:
        return None
    return {k: v for k, v in details.items() if k != "recipient_code"}


def in_words(details: Mapping[str, Any]) -> str:
    parts = [details["name"]]
    if details["paybill_number"]:
        parts.append(f"paybill {details['paybill_number']}")
    if details["account_number"]:
        parts.append(f"account {details['account_number']}")
    return ", ".join(parts)

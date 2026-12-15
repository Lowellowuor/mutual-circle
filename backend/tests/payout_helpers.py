"""An approved payout, made through the same service the API uses."""

from mtc.payouts import approval

_TYPE = {"utility": "utility", "school_fee": "school", "hospital_invoice": "hospital"}


async def institution_for(conn, request_id) -> str:
    """The first registered institution that fits the bill, or a new one."""
    category = await conn.fetchval("SELECT category FROM requests WHERE id = $1", request_id)
    kind = _TYPE[category]
    found = await conn.fetchval(
        "SELECT id FROM institutions WHERE type = $1 AND active"
        " AND paybill_number IS NULL ORDER BY created_at LIMIT 1", kind
    )
    return str(
        found
        or await conn.fetchval(
            "INSERT INTO institutions (name, type) VALUES ($1, $2) RETURNING id",
            f"Test {kind}",
            kind,
        )
    )


async def ask(
    conn, request_id, *, by="REQUESTER-01", method="settlement", institution_id=None
) -> str:
    """Ask for a payout and return the approval id."""
    if method == "voucher":
        to = {"partner_name": "Naivas Kibera", "partner_type": "retailer"}
    else:
        to = {"institution_id": institution_id or await institution_for(conn, request_id)}
    asked = await approval.request_approval(
        conn, request_id=str(request_id), requested_by=by, method=method, **to
    )
    return asked["id"]


async def approved(
    conn, request_id, approver="FULF-08", *, role="fulfilment", method="settlement",
    by="REQUESTER-01", institution_id=None,
) -> None:
    await approval.approve(
        conn,
        request_id=str(request_id),
        approval_id=await ask(
            conn, request_id, by=by, method=method, institution_id=institution_id
        ),
        approver_staff_id=approver,
        approver_roles=(role,),
    )

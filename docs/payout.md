# Money In and Money Out

Money in and money out are separate flows.

## Money in (donors)

Donations and pledges are paid through **Paystack hosted checkout** (`POST /donations/{id}/pay`, `POST /pledges/{id}/pay`), confirmed by `POST /paystack/webhook` and `GET /payments/verify/{reference}`. See [api.md](./api.md#payments-paystack). Paystack is not used for payouts.

Each confirmed payment is posted to the double-entry journal in one transaction:

| Event | Postings |
| :--- | :--- |
| Donation or paid pledge confirmed | `CASH` +amount, `DONATIONS_IN` -amount |

## Money out (to institutions and retailers)

Fulfilment staff pay institutions directly, outside the app, and record the result in the app. Requesters never pay and never receive cash for bills. Code: `backend/src/mtc/routes/fulfilment.py`, `backend/src/mtc/admin/dispatch.py`, `backend/src/mtc/routes/institutional.py`.

### 1. Direct settlement: `POST /fulfilment/requests/{id}/dispatch`

**Auth:** staff JWT, role `fulfilment`. No body.

In one transaction (the request row is locked `FOR UPDATE`):

- Posts to the ledger: `FULFILMENTS_OUT` +amount, `CASH` -amount, with `settled_by_hash` set to the staff ID.
- Sets `requests.status = submitted_to_partner`.
- Stores `metadata.receipt = MPESA-XXXXXXXX`. This is a **generated placeholder reference**, not a real M-PESA receipt; no payment API is called.
- Writes an audit entry and enqueues a `pool_dispatched` outbox message (the worker currently only logs it as acknowledged).
- Notifies the requester that the payment was dispatched.

Fails with `409` if the request is not a pool request, is not `verified`, or its object is already settled in the ledger.

**Use for:** billers the team pays by bank transfer or paybill (utility, school, hospital).

### 2. Voucher: `POST /fulfilment/requests/{id}/voucher`

**Auth:** staff JWT, role `fulfilment`. Body: `partner_name`, `partner_type` (`retailer` or `hospital`).

- Creates a voucher with a **6-digit PIN** (bcrypt-hashed in the database), valid for **30 days**, with `max_value_pence` equal to the request amount.
- Sets `requests.status = voucher_issued` and notifies the requester.

**Redemption.** The partner calls `POST /partner/redeem` with `pin` and `amount_pence`, or fulfilment staff use `POST /fulfilment/redeem` at the counter. A redemption is recorded as `success`, `already_redeemed`, `expired` or `exceeds_value`. Repeated wrong PINs lock the scope (3 failures, 15 minutes). A successful redemption marks the voucher `redeemed` and the request `collected`.

**Use for:** retail shops or hospital cashiers the requester visits in person.

### 3. KPLC token delivery: `POST /admin/institutional-payments/{request_id}/confirm`

**Auth:** staff JWT, role `fulfilment`. Body: `bank_transaction_ref`, `kplc_token`, optional `institution_id`.

Staff pay KPLC by bank transfer, then record it here. In one transaction the app upserts `institutional_payments` (status `paid`, bank reference, KPLC token) and sets the request `fulfilled`. It then SMSes the token to the requester as a best effort; a failed SMS never rolls back the payment.

Queue: `GET /admin/institutional-payments/queue`. Register the utility first with `POST /admin/institutions` (`type`: `utility`, `school` or `hospital`).

## Which path

| Request | Partner | Path |
| :--- | :--- | :--- |
| Food bundle (swap) | Locker hub | None: the swap PIN opens the locker |
| Utility bill | KPLC or water | Dispatch, or KPLC token delivery |
| School fee | School | Dispatch |
| Hospital invoice | Hospital | Voucher or dispatch |
| Retail pickup | Retailer | Voucher |

## What reaches the ledger

| Flow | Ledger entry today |
| :--- | :--- |
| Donation or pledge payment confirmed | Yes (`CASH` / `DONATIONS_IN`) |
| Dispatch (direct settlement) | Yes (`FULFILMENTS_OUT` / `CASH`) |
| Voucher issue and redemption | No |
| KPLC token delivery | No |

Vouchers and KPLC deliveries are tracked in `vouchers`, `voucher_redemptions` and `institutional_payments` and in the audit log, but they do not post to `ledger_postings`. As a result `GET /audit/reconcile` reflects pool money in and direct dispatches only. If you need vouchers and KPLC payments in the journal, add a `post_transaction` call to those paths.

## Audit

Staff actions write to the audit log through `append_audit`. The public ledger shows the entry but never staff identity.

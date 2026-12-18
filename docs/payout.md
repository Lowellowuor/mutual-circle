# Money In and Money Out

Money in and money out are separate flows.

## Money in (donors)

Donations and pledges are paid through **Paystack hosted checkout** (`POST /donations/{id}/pay`, `POST /pledges/{id}/pay`), confirmed by `POST /paystack/webhook` and `GET /payments/verify/{reference}`. See [api.md](./api.md#payments-paystack). Paystack also sends approved transfers to institutions (see below).

Each confirmed payment is posted to the double-entry journal in one transaction:

| Event | Postings |
| :--- | :--- |
| Donation or paid pledge confirmed | `CASH` +amount, `DONATIONS_IN` -amount |

## Money out (to institutions and retailers)

Fulfilment staff pay institutions directly and record the result in the app, or the app sends the money through Paystack. Requesters never pay and never receive cash for bills. Code: `backend/src/mtc/routes/fulfilment.py`, `backend/src/mtc/admin/dispatch.py`, `backend/src/mtc/routes/institutional.py`.

### Two people for every payout

This covers vouchers too, at any amount, and the server enforces it on every route below. The second person agrees to **who is paid** as well as how much.

Code: `backend/src/mtc/payouts/approval.py`, `backend/src/mtc/payouts/recipient.py`.

1. Fulfilment asks: `POST /admin/payouts/{id}/request` with `method`, an optional `note` and the recipient: `institution_id`, or `partner_name` and `partner_type` (`retailer` or `hospital`) for a voucher. Without a recipient: `409`.
2. The approval screen (`GET /admin/payouts/pending`) shows the amount and the recipient: name, paybill and account number, or the shop or hospital for a voucher.
3. A **different person** approves (`/approve`) or rejects (`/reject` with a reason). Both need the `approval_id` they were looking at, so nobody can approve details that changed while the page was open. Up to `PAYOUT_SECOND_APPROVER_THRESHOLD_PENCE` (default `500000`, KES 5,000) that can be fulfilment, finance or admin. **Above it, only finance or admin.**
4. The approval is checked again when the money is recorded or sent, or the voucher issued. It is good for that exact recipient, amount and `method`.

**Any change cancels the approval**, whether it was still waiting or already given, and a new one is needed:

- fulfilment asks again with another recipient or method;
- the amount or the account number on the bill changes;
- the institution's name, paybill or account number changes, or it is deactivated;
- someone tries to pay or issue to anyone else (that attempt is refused too).

Database triggers do this, so it holds even for a change made outside the app. The approval keeps its record with status `cancelled` and a `cancel_reason`.

Nobody can approve their own request, whatever roles they hold. A rejection is final: that request cannot be put forward again.

| `method` | On approval | Then |
| :--- | :--- | :--- |
| `settlement` | Dispatched and posted to the ledger in the same step | - |
| `transfer` | Paystack sends the money to the institution | If it fails, the approver can send it again (see [Transfer](#4-paystack-transfer-post-admininstitutional-paymentsrequest_iddisburse)) |
| `kplc_token` | Nothing yet | The person who asked pays KPLC and records the token with `/confirm` |
| `voucher` | Nothing yet | The person who asked issues the voucher |

A `kplc_token` payout is refused at step 1 if the requester has no phone number on file, because the token could not be delivered.

### 1. Direct settlement: `POST /fulfilment/requests/{id}/dispatch`

**Auth:** staff session, role `fulfilment`, after approval. No body. In the console this happens when a `settlement` payout is approved.

In one transaction (the request row is locked `FOR UPDATE`):

- Posts to the ledger: `FULFILMENTS_OUT` +amount, `CASH` -amount, with `settled_by_hash` set to a one-way hash of the request and staff IDs.
- Sets `requests.status = submitted_to_partner`.
- Stores `metadata.receipt = MPESA-XXXXXXXX`. This is a **generated placeholder reference**, not a real M-PESA receipt; no payment API is called.
- Writes an audit entry and enqueues a `pool_dispatched` outbox message (the worker currently only logs it as acknowledged).
- Notifies the requester that the payment was dispatched.

Fails with `409` if the request is not a pool request, is not `verified`, or its object is already settled in the ledger.

**Use for:** billers the team pays by bank transfer or paybill (utility, school, hospital).

### 2. Voucher: `POST /fulfilment/requests/{id}/voucher`

**Auth:** staff session, role `fulfilment`. No body needed: the voucher is for the approved shop or hospital. If `partner_name` and `partner_type` are sent, they must match it. Needs an approved `voucher` payout, whatever the amount. Without one, or after a rejection: `409`.

- Creates a voucher with a **6-digit PIN** (bcrypt-hashed in the database), valid for **30 days**, with `max_value_pence` equal to the request amount.
- Sets `requests.status = voucher_issued` and notifies the requester.

**Redemption.** The partner calls `POST /partner/redeem` with `pin` and `amount_pence`, or fulfilment staff use `POST /fulfilment/redeem` at the counter. A redemption is recorded as `success`, `already_redeemed`, `expired` or `exceeds_value`. Repeated wrong PINs lock the scope (3 failures, 15 minutes). A successful redemption marks the voucher `redeemed` and the request `collected`.

**Use for:** retail shops or hospital cashiers the requester visits in person.

### 3. KPLC token delivery: `POST /admin/institutional-payments/{request_id}/confirm`

**Auth:** staff session, role `fulfilment`, after approval. Body: `bank_transaction_ref`, `kplc_token`. An `institution_id` is optional and must be the approved one.

Staff pay KPLC by bank transfer, then record it here. In one transaction the app upserts `institutional_payments` (status `paid`, bank reference, KPLC token) and sets the request `fulfilled`. It then SMSes the token to the requester as a best effort; a failed SMS never rolls back the payment.

Queue: `GET /admin/institutional-payments/queue`. Register the utility first with `POST /admin/institutions` (`type`: `utility`, `school` or `hospital`).

### 4. Paystack transfer: `POST /admin/institutional-payments/{request_id}/disburse`

**Auth:** the person who approved the payout. Approval sends the first attempt; this route is for sending again.

- The payment is `processing` and the request `disbursing` until Paystack's webhook answers. `transfer.success` posts to the ledger, sets the request `fulfilled` and tells the requester by SMS. `transfer.failed` returns the request to `verified`. `transfer.reversed` does too, and posts the money back.
- **Sending again never pays twice.** The app first asks Paystack about the last attempt. Still moving or already paid: nothing is sent, and the reply has `already_sent: true`. No record of it: the same reference is used, which Paystack accepts only once. Failed or reversed: a new reference. No clear answer: `502`, and nothing is sent.
- A paybill is registered as Paystack type `mobile_money_business` with bank code `MPPAYBILL`. The transfer carries `account_reference`: the institution's own account number if it has one, otherwise the meter, admission or invoice number on the request.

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
| Voucher issue | No |
| Voucher redemption | Yes (`FULFILMENTS_OUT` / `CASH`, for the amount redeemed) |
| KPLC token delivery | Yes (`FULFILMENTS_OUT` / `CASH`) |
| Paystack transfer, on success | Yes (`FULFILMENTS_OUT` and the fee / `CASH`); a reversal posts the opposite |

A voucher that has been issued but not used is in `vouchers` and the audit log only. It reaches the ledger, and `GET /audit/reconcile`, when it is redeemed.

## Audit

Staff actions write to the audit log through `append_audit`. The public ledger shows the entry but never staff identity.

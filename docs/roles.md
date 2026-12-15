# Roles

Six kinds of user interact with Mutual Circle. Each has separate credentials, a separate scope and separate data visibility. Staff roles are mutually exclusive and enforced in the API layer (`require_role`); see [auth.md](./auth.md) for how each one authenticates.

## 1. Requester

**Who:** An end beneficiary who needs a food bundle or help paying a bill.

**Auth:** `X-Token`, a 16-hex token derived from the phone number by `POST /tokens`. The phone is stored only encrypted (for SMS delivery), never in plaintext.

**Typical journey**

1. Reaches the platform by web, SMS, USSD or WhatsApp.
2. Optionally declares household size (1 to 20).
3. Reserves a bundle (Tier 1, receives a 4-digit PIN) or submits a bill (Tier 2 or 3 by amount).
4. Collects at the locker with the PIN and confirms collection.

**Can do:** create swap and pool requests; view own requests; upload bill evidence; confirm collection; withdraw before dispatch; read notifications; set household size; express match interest; submit the intake survey; export or erase own data (`/privacy/*`).

**Cannot do:** see other requesters, donor identity, partner reconciliation data or the staff audit log.

## 2. Donor

**Who:** A person giving to the shared pool, or pledging goods or service credit.

**Auth:** `X-Donor-Session`, issued after SMS code sign-in (`/donor-auth/otp/*`) and checked server-side. Donors (and `audit` staff) can read the total donated via `GET /stats/donated`; public pages never show it.

**Can do:** give to the pool (`POST /donations`) and pay through Paystack; view own history; opt in to the leaderboard with a display name; create and pay pledges; view pledges and any linked request reference; read the public ledger.

**Cannot do:** see recipient identity or clinical data; see other donors.

**Privacy property.** Cash donations enter a shared pool and are never tied to a specific request: no column links a `donor_contributions` row to a `requests` row. **Pledges are different by design.** A fulfilment officer can match a pledge to a specific request (`requests.pledge_id`), and the donor can then see that request's reference. A matched pledge therefore does link that donor to that request; the recipient's identity is still never shown.

## 3. Enrolment staff

**Who:** Front-line intake at a hub.

**Auth:** `POST /staff/login` with `role=enrolment` (for example `staff_id=ENROL-04`), PIN, and a TOTP code once MFA is enabled.

**Can do:** read intake health (`GET /enrolment/metrics`: tokens created today, rate-limit hits today).

**Cannot do:** dispatch, issue vouchers, clear flags, see individual request details or donor data.

**Note.** The `channels` split and `active_salt_id` fields in that response are currently static placeholder values, not live measurements.

## 4. Fulfilment staff

**Who:** The operations team that processes the queue.

**Auth:** `role=fulfilment` (for example `FULF-08`).

**Can do:** view the queue (`GET /fulfilment/queue`); dispatch verified pool requests; issue vouchers (`retailer` or `hospital`); redeem a voucher at the counter (`POST /fulfilment/redeem`); match pledges to requests; handle match interests; register institutions and confirm KPLC token delivery (`/admin/institutions`, `/admin/institutional-payments/*`); view depot and locker stock; download partner statements.

**Cannot do:** complete OCR, review evidence, clear or route risk flags, or enrol tokens.

## 5. Audit staff

**Who:** Fraud and compliance reviewer.

**Auth:** `role=audit` (for example `AUDIT-02`).

**Can do:** review and clear risk flags or route them to Tier 4; process the OCR queue (`POST /audit/ocr/{id}/complete`); approve or reject Tier 2 photo evidence; read the audit log and export it as CSV; run `GET /audit/reconcile` to check the double-entry balances; review dedup items.

**Cannot do:** dispatch, issue vouchers, or enrol tokens.

## 6. Partner (external institution)

**Who:** KPLC, Chui lockers, schools, hospitals, retailers.

**Auth:** Per-request HMAC signatures (`X-Partner-Id`, `X-Key-Id`, `X-Timestamp`, `X-Nonce`, `X-Signature`), with per-partner rotating keys and replay protection. A legacy signed `X-Partner-Key` is still accepted. See [auth.md](./auth.md#4-partner-signed-requests).

**Can do:** view own profile and redemptions; redeem vouchers by PIN; confirm `delivered`, `settled` or `disputed`; download own statement CSV; report locker collections.

**Cannot do:** see other partners, requester identity (tokens are masked), donor data, or query the database directly.

## Permission matrix

| Action | Requester | Donor | Enrolment | Fulfilment | Audit | Partner |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Create request | own | - | - | - | - | - |
| Upload bill evidence | own | - | - | - | - | - |
| Confirm collection | own | - | - | - | - | locker only |
| Give to pool | - | yes | - | - | - | - |
| Create pledge | - | yes | - | - | - | - |
| View enrolment metrics | - | - | yes | - | - | - |
| Dispatch request | - | - | - | yes | - | - |
| Issue voucher | - | - | - | yes | - | - |
| Match pledge to request | - | - | - | yes | - | - |
| Confirm KPLC token delivery | - | - | - | yes | - | - |
| Complete OCR | - | - | - | - | yes | - |
| Approve or reject photo evidence | - | - | - | - | yes | - |
| Clear or route risk flag | - | - | - | - | yes | - |
| Read audit log, run reconcile | - | - | - | - | yes | - |
| Redeem voucher | - | - | - | yes | - | yes |
| Confirm settlement | - | - | - | - | - | own |
| View public ledger | yes | yes | yes | yes | yes | yes |

(`/admin/depot`, `/admin/locker-stock` and `/admin/dedup` are open to any authenticated staff role.)

## Separation of duties

- A staff member holds exactly one role per login, and the role is part of the signed session.
- Whoever dispatches money (fulfilment) cannot clear the flags or verify the evidence that gate it (audit).
- Every staff action writes to the audit log (`append_audit`) with the actor's role and ID, but the public ledger shows only an opaque `settled_by_hash`, never staff identity.

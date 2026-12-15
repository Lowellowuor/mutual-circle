# Roles

Eight kinds of user interact with Mutual Circle. Each has separate credentials, a separate scope and separate data visibility. Staff roles are enforced in the API layer (`require_role`, `require_any_role`, `require_console_role`); see [auth.md](./auth.md) for how each one authenticates. Staff work in the console (`console/`), each person with their own account.

## 1. Requester

**Who:** An end beneficiary who needs a food bundle or help paying a bill.

**Auth:** `X-Token`, a 16-hex token given after an SMS code (`POST /tokens/otp/verify`). The phone is stored only encrypted (for SMS delivery), never in plaintext.

**Typical journey**

1. Reaches the platform by web, SMS, USSD or WhatsApp.
2. Optionally declares household size (1 to 20).
3. Reserves a bundle (Tier 1, receives a 6-digit PIN) or submits a bill (Tier 2 or 3 by amount).
4. Collects at the locker with the PIN and confirms collection.

**Can do:** create swap and pool requests; view own requests; upload bill evidence; confirm collection; withdraw before dispatch; read notifications; set household size; express match interest; submit the intake survey; export or erase own data (`/privacy/*`).

**Cannot do:** see other requesters, donor identity, partner reconciliation data or the staff audit log.

## 2. Donor

**Who:** A person giving to the shared pool, or pledging goods or service credit.

**Auth:** a 6-digit SMS code to their phone, then a 30-day session sent as `X-Donor-Session` (see [auth.md](./auth.md#2-donor-sms-code-and-x-donor-session)).

**Can do:** give to the pool (`POST /donations`) and pay through Paystack; view own history; opt in to the leaderboard with a display name; create and pay pledges; view pledges and any linked request reference; read the public ledger.

**Cannot do:** see recipient identity or clinical data; see other donors.

**Privacy property.** Cash donations enter a shared pool and are never tied to a specific request: no column links a `donor_contributions` row to a `requests` row. **Pledges are different by design.** A fulfilment officer can match a pledge to a specific request (`requests.pledge_id`), and the donor can then see that request's reference. A matched pledge therefore does link that donor to that request; the recipient's identity is still never shown.

## 3. Enrolment staff

**Who:** Front-line intake at a hub.

**Auth:** a staff account with the `enrolment` role: password and authenticator code.

**Can do:** read intake health (`GET /enrolment/metrics`: tokens created today, rate-limit hits today); register partners and manage their signing keys (`/admin/partners`); view depot and locker stock.

**Cannot do:** dispatch, issue vouchers, clear flags, see individual request details or donor data.

**Note.** The `channels` split and `active_salt_id` fields in that response are currently static placeholder values, not live measurements.

## 4. Fulfilment staff

**Who:** The operations team that processes the queue.

**Auth:** a staff account with the `fulfilment` role.

**Can do:** view the queue (`GET /fulfilment/queue`); ask for a payout and approve other people's payouts up to the large-payout threshold; issue vouchers (`retailer` or `hospital`) once someone else has approved; redeem a voucher at the counter (`POST /fulfilment/redeem`); match pledges to requests; handle match interests; register institutions and confirm KPLC token delivery (`/admin/institutions`, `/admin/institutional-payments/*`); view depot and locker stock; download partner statements.

**Cannot do:** complete OCR, review evidence, clear or route risk flags, or enrol tokens.

## 5. Audit staff

**Who:** Fraud and compliance reviewer.

**Auth:** a staff account with the `audit` role.

**Can do:** approve or reject requests waiting for a check; review and clear risk flags or route them to Tier 4; process the OCR queue (`POST /audit/ocr/{id}/complete`); approve or reject Tier 2 photo evidence; read the audit log and export it as CSV; run `GET /audit/reconcile` to check the double-entry balances; review dedup items.

**Cannot do:** dispatch, issue vouchers, or enrol tokens.

## 6. Finance staff

**Who:** The second pair of eyes on large payouts.

**Auth:** a staff account with the `finance` role.

**Can do:** check the recipient and amount, then approve or reject payouts of any size that somebody else asked for; read the ledger and reconciliation, and export postings.

**Cannot do:** ask for payouts, issue vouchers, check evidence, clear flags or read the audit log.

## 7. Admin

**Who:** Runs the staff list.

**Auth:** a staff account with the `admin` role. The first one is created on the server (see [deploy.md](./deploy.md#staff-accounts)).

**Can do:** invite, change role, suspend, reactivate and remove staff; reset someone else's authenticator; approve or reject payouts that somebody else asked for.

**Cannot do:** anyone else's work. An admin who also does fulfilment needs the `fulfilment` role as well.

## 8. Partner (external institution)

**Who:** KPLC, Chui lockers, schools, hospitals, retailers.

**Auth:** Per-request HMAC signatures (`X-Partner-Id`, `X-Key-Id`, `X-Timestamp`, `X-Nonce`, `X-Signature`), with per-partner rotating keys and replay protection. A legacy signed `X-Partner-Key` is still accepted. See [auth.md](./auth.md#4-partner-signed-requests).

**Can do:** view own profile and redemptions; redeem vouchers by PIN; confirm `delivered`, `settled` or `disputed`; download own statement CSV; report locker collections.

**Cannot do:** see other partners, requester identity (tokens are masked), donor data, or query the database directly.

## Permission matrix

### People outside the team

| Action | Requester | Donor | Partner |
| :--- | :---: | :---: | :---: |
| Create request, upload bill evidence | own | - | - |
| Confirm collection | own | - | locker only |
| Give to pool, create pledge | - | yes | - |
| Redeem voucher | - | - | yes |
| Confirm settlement | - | - | own |
| View public ledger | yes | yes | yes |

### Staff

The server checks every row. The console only hides what a person cannot use.

| Action | Admin | Enrolment | Fulfilment | Audit | Finance |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Own account: password, sessions | yes | yes | yes | yes | yes |
| Invite, change role, suspend, reactivate, remove | yes | - | - | - | - |
| Reset an authenticator (never your own) | yes | - | - | - | - |
| View enrolment metrics | - | yes | - | - | - |
| Register partners, issue and revoke their keys | - | yes | - | - | - |
| View depot and locker stock | - | yes | yes | yes | - |
| View requests and their history | - | - | yes | yes | - |
| View evidence photos | - | - | - | yes | - |
| Approve or reject a request (evidence, OCR) | - | - | - | yes | - |
| Ask for a payout | - | - | yes | - | - |
| Approve a payout up to the threshold (never your own) | yes | - | yes | - | yes |
| Approve a payout above the threshold (never your own) | yes | - | - | - | yes |
| Issue or redeem a voucher, record a KPLC token | - | - | yes | - | - |
| Register an institution, match a pledge | - | - | yes | - | - |
| Clear or route a risk flag, review duplicates | - | - | - | yes | - |
| Read and export the audit log | - | - | - | yes | - |
| Read the ledger, export postings | - | - | - | yes | yes |
| Record a refund | - | - | - | yes | - |

The threshold is `PAYOUT_SECOND_APPROVER_THRESHOLD_PENCE` (default KES 5,000); see [payout.md](./payout.md#two-people-for-every-payout). An approval covers one recipient and one amount: changing either cancels it.

## Separation of duties

- A person holds **one working role** (enrolment, fulfilment, audit or finance), with or without `admin`. The database refuses any other mix, so nobody can both pay a bill and check the evidence for it.
- Roles are read from the account on every request, so a change applies at once.
- **Every payout and voucher needs two different people, whatever the amount.** The server enforces it on every route, so calling the API directly changes nothing. Above the threshold the second person must hold `finance` or `admin`.
- The last active admin cannot be suspended, removed or demoted. Keep at least two: an admin cannot reset their own authenticator.
- Every staff action writes to the audit log (`append_audit`) with the person's account ID. The public ledger shows only an opaque `settled_by_hash`, never staff identity.

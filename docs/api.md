# API Reference

Developer reference for the Mutual Circle backend, API `v1.0.0`. For integration patterns see [api-guide.md](./api-guide.md); for credentials see [auth.md](./auth.md). The authoritative contract is [openapi.json](./openapi.json) (also served at `/openapi.json` and `/docs`).

Paths below omit the `/api/v1` prefix. Every path also works unprefixed as a legacy alias.

## Quickstart

```bash
BASE=http://127.0.0.1:8000/api/v1

# 1. Get a requester token (16 hex characters)
curl -X POST $BASE/tokens -H "Content-Type: application/json" \
     -d '{"phone":"+254712345678"}'
# -> {"token":"a1b2c3d4e5f6a7b8"}

# 2. Reserve a food bundle (returns a 6-digit locker PIN)
curl -X POST $BASE/requests/swap -H "Content-Type: application/json" \
     -H "X-Token: a1b2c3d4e5f6a7b8" \
     -d '{"bundle_category":"food","locker_location":"Kibera Hub","locker_id":"kibera-hub"}'

# 3. List your requests
curl $BASE/requests/mine -H "X-Token: a1b2c3d4e5f6a7b8"
```

## Conventions

- **Errors:** `{"ok": false, "reason": "...", "status": <code>}`. Validation errors (`422`) also include an `errors` array.
- **Money:** integer `pence`. KES 5,000 = `500000`.
- **Rate limits:** 25 requests and KES 100,000 per requester token per day; `429` when exceeded.
- **Idempotency:** optional `Idempotency-Key` header on donation and pledge creation and `/pay` calls.

## Endpoints by actor

### Public (no credentials)

| Method and path | Purpose |
| :--- | :--- |
| `POST /tokens/otp/request`, `POST /tokens/otp/verify` | Requester SMS sign-in: text a 6-digit code to `{"phone"}`, then exchange `{"phone", "code"}` for `{"token", "session_token", "expires_at"}`. Send `session_token` as `X-Token` |
| `POST /tokens` | Derive a requester token from a phone number with no code (disabled in production and when `OTP_REQUIRED`) |
| `POST /donor-auth/otp/request`, `POST /donor-auth/otp/verify` | Donor SMS sign-in: text a 6-digit code, then exchange `{"phone", "code"}` for `{"session_token", "expires_at"}` (the `X-Donor-Session`) |
| `GET /stats/impact` | Outcome counts only: `bundles_delivered`, `utility_meters_paid`, `student_terms_paid` |
| `GET /stats/distribution` | Money paid **out**, split by payout category |
| `GET /campaigns`, `GET /opportunities`, `GET /helplines` | Informational lists |
| `GET /partners/public` | Public partner directory |
| `GET /ledger/public`, `GET /ledger/public.csv` | Public ledger of money in and out, never with a name or nickname: entries, `entry_count`, live chain check, latest anchor, and CSV export |
| `GET /ledger/head`, `GET /ledger/anchors` | Current chain head and signed anchors |
| `GET /surveys/aggregate`, `GET /surveys/basket-preview`, `GET /surveys/evaluate` | k-anonymised survey aggregates and basket preview |
| `GET /health`, `GET /ready`, `GET /metrics` | Operational endpoints (unversioned) |

### Requester (`X-Token`)

| Method and path | Purpose |
| :--- | :--- |
| `POST /requests/swap` | Reserve a food bundle. Body: `bundle_category`, `locker_location`, optional `locker_id` (from `GET /lockers`) and `household_size`. Returns a 6-digit PIN. |
| `POST /requests/pool` | Request bill support. Body: `category` (`utility`, `school_fee`, `hospital_invoice`), `hashed_object_id`, `amount_pence` (max 100,000,000), optional `institution`. |
| `GET /requests/mine` | Your requests (latest 30), with `timeline`, `institution`, `kplc_token`, `decline_reason` and `pickup_id` |
| `GET /requests/{id}` | One of your requests, the same fields; `404` for anyone else's |
| `POST /requests/{id}/withdraw` | Withdraw from `verified`, `pending_check` or `pending_evidence` |
| `POST /requests/{id}/collect` | Confirm collection with `{"pin": "..."}` (swap requests only) |
| `POST /requests/collect` | PIN-only collection for channels without a request ID |
| `POST /requests/pool/{id}/evidence` | Upload bill photo (multipart `file`; JPEG, PNG or PDF; 5 MB max) |
| `GET /requests/pool/{id}/evidence` | Retrieve your own evidence |
| `GET /requests/vouchers/mine` | Vouchers issued against your requests |
| `GET`/`POST /requests/household` | Read or set household size (1 to 20) |
| `POST /requests/match/{id}/interest` | Express interest in a match opportunity |
| `GET /notifications/mine`, `GET /notifications/unread_count` | Notifications |
| `PATCH /notifications/{id}/read`, `PATCH /notifications/read-all` | Mark read |
| `POST /surveys/intake`, `POST /surveys/{id}/followup`, `GET /surveys/status` | Intake questionnaire |
| `GET /privacy/export`, `POST /privacy/erase` | Data-subject access and erasure (ODPC) |
| `POST /tokens/logout` | Revoke this sign-in on the server |
| `GET /me`, `PATCH /me` | Own profile; set `{"nickname"}`. The phone is only ever returned masked. |
| `POST /me/registration` | Registration answers: `area`, `household_size` (1 to 20), `main_need`, `consent` (must be true) |
| `GET /me/helped` | `helped_total_pence` and `request_count` over **all** of your fulfilled or collected requests |
| `GET /me/limits` | What you can still ask for, per category, as the server enforces it |
| `POST /me/phone/start`, `POST /me/phone/verify` | Change phone with a code texted to the new number |
| `DELETE /me` | Delete the account: the ODPC erasure, then sign out everywhere. `409` while a request is in flight. |
| `GET /lockers`, `GET /pickups/mine` | Pickup lockers; your waiting bundles with PIN and QR data, and recently collected ones |

**Money-in visibility.** No public route returns the total donated in or any pool balance (available, held or committed). That figure is only served by `GET /stats/donated` to a signed-in donor or audit staff.

### Donor (`X-Donor-Session`)

The session comes from `POST /donor-auth/otp/verify` and lasts 30 days. A missing, expired or revoked session gets `401`.

| Method and path | Purpose |
| :--- | :--- |
| `POST /donor-auth/logout` | Revoke the current session |
| `GET /stats/donated` | Total donated into the circle (paid gifts only): `total_donated_pence`, `gift_count`, `donor_count`. Also accepts an `audit` staff session (`Authorization: Bearer`); other staff roles get `403`. Sent with `Cache-Control: private, no-store`. |
| `POST /donations` | Give to the pool. Body: `amount_pence`, `is_anonymous` (default true), `opt_in_ledger`, optional `category` or `campaign_id`, `monthly` |
| `GET /donations/mine`, `GET /donations/leaderboard` | History and leaderboard |
| `GET`/`POST /donations/profile` | Leaderboard display name and opt-in (`opt_in_ledger`). It never puts a name on the ledger |
| `POST /donations/{id}/pay` | Start Paystack checkout; returns `authorization_url` |
| `POST /pledges` | Pledge goods or service credit. Body: `type` (`goods`, `service_credit`), `description`, `locality`, optional `max_value_pence` |
| `GET /pledges/mine` | Your pledges |
| `POST /pledges/{id}/pay` | Start Paystack checkout for a cash-valued pledge |
| `GET /payments/verify/{reference}` | Confirm a payment (only your own reference) |
| `GET /donors/me/home`, `GET /donors/me/impact` | Own totals, families helped, split by cause, and badges |
| `GET /donors/me/campaigns` | Like `GET /campaigns`, with live progress (money in, so donors only) |
| `GET`/`PATCH`/`DELETE /donors/me/monthly` | Monthly gift: read, change `amount_pence` or `paused`, cancel. `404` if there is none. |
| `GET /donors/me/notifications`, `PATCH /donors/me/notifications/read-all` | Donor inbox |
| `DELETE /donors/me` | Delete the donor account |
| `GET /stats/week` | The circle in the last 7 days. Also accepts an `audit` staff session. |

### Staff (`Authorization: Bearer <jwt>`)

| Role | Endpoints |
| :--- | :--- |
| *(any)* | `POST /staff/login`, `POST /staff/logout`, `GET /staff/session`, `POST /staff/mfa/enroll`, `POST /staff/mfa/verify` |
| *(any staff)* | `GET /admin/depot`, `GET /admin/locker-stock`, `GET /admin/dedup` |
| `enrolment` | `GET /enrolment/metrics` |
| `fulfilment` | `GET /fulfilment/queue`, `POST /fulfilment/requests/{id}/dispatch`, `POST /fulfilment/requests/{id}/voucher`, `GET /fulfilment/vouchers`, `POST /fulfilment/redeem`, `GET /fulfilment/redemptions`, `GET /fulfilment/pledges`, `POST /fulfilment/pledges/{id}/match`, `GET /fulfilment/match-interests`, `POST /fulfilment/match-interests/{id}/close`, `GET`/`POST /admin/institutions`, `GET /admin/institutional-payments/queue`, `GET /admin/institutional-payments/{request_id}`, `POST /admin/institutional-payments/{request_id}/confirm` |
| `audit` | `GET /audit/flags`, `POST /audit/flags/{id}/clear`, `POST /audit/flags/{id}/route-tier4`, `GET /audit/ocr-queue`, `POST /audit/ocr/{id}/complete`, `GET /audit/evidence-queue`, `GET /audit/evidence/{id}/photo`, `POST /audit/evidence/{id}/approve`, `POST /audit/evidence/{id}/reject`, `GET /audit/log`, `GET /audit/export.csv`, `GET /audit/reconcile` |

### Partner (signed requests)

| Method and path | Purpose |
| :--- | :--- |
| `POST /partner/redeem` | Redeem a voucher. Body: `pin` (6 digits), `amount_pence` (max 10,000,000) |
| `GET /partner/redemptions` | Redemptions for this partner |
| `GET /partners/me`, `GET /partners/me/redemptions` | Profile and settlements (requester tokens masked) |
| `POST /partners/me/confirm/{request_id}` | Confirm `delivered`, `settled` or `disputed`, with optional `note` |
| `GET /partners/me/statement.csv` | Statement download |
| `POST /locker/collection-callback` | Locker reports a door opened. Body: `locker_id`, `pin` |

### Inbound channel and provider webhooks

| Method and path | Caller | Notes |
| :--- | :--- | :--- |
| `POST /sms` | Africa's Talking | Form fields `from`, `text`; stateful menu |
| `POST /ussd` | Africa's Talking | Form fields `sessionId`, `serviceCode`, `phoneNumber`, `text` |
| `POST /paystack/webhook` | Paystack | Signature verified; see below |
| `POST /webhooks/chui` | Chui lockers | `X-Webhook-Secret`; body `pin_last4`, `location`, optional `locker_id`; marks the matching `verified` swap `collected` |

## Request status lifecycle

Allowed statuses (database constraint `requests_status_check`): `reserved`, `pending_check`, `pending_evidence`, `verified`, `disbursing`, `submitted_to_partner`, `voucher_issued`, `fulfilled`, `collected`, `withdrawn`, `rejected`.

```text
Swap (Tier 1):          verified ───────────────────────────► collected
Pool, under KES 5,000   pending_evidence ─► pending_check ─► verified ─┬► submitted_to_partner (dispatch)
  (Tier 2):                                                             ├► voucher_issued ─► collected/fulfilled
Pool, KES 5,000+        pending_check ─► verified ─────────────────────┤
  (Tier 3):                                                             └► fulfilled (KPLC token delivered)
Any pre-dispatch state ─► withdrawn      Audit rejection ─► rejected
```

Swap requests are created directly as `verified` (the `reserved` status exists in the constraint but is not assigned on creation). Terminal states: `collected`, `fulfilled`, `withdrawn`, `rejected`. See [tiers.md](./tiers.md) and [payout.md](./payout.md).

## Payments (Paystack)

Donations and pledges are paid through Paystack hosted checkout. Paystack is used only for money in; see [payout.md](./payout.md) for money out.

**`POST /donations/{id}/pay`, `POST /pledges/{id}/pay`**

- Auth `X-Donor-Session`; optional `Idempotency-Key`; IP-throttled.
- Optional body `{"email": "..."}` is passed to Paystack and never stored (otherwise a placeholder address is used).
- Saves a pending payment with a unique `reference`, then returns `{"ok": true, "reference": "mc-don-...", "authorization_url": "https://checkout.paystack.com/..."}`. Redirect the browser to `authorization_url`.
- The amount comes from the donation (`amount_pence`) or pledge (`max_value_pence`), never from the request body.
- `409` if already paid or a checkout is in progress (a pending checkout older than 30 minutes is re-checked with Paystack first); `400` if a pledge has no cash value; `503` if Paystack is unreachable.

**`POST /paystack/webhook`**

- Requires `X-Paystack-Signature`, the HMAC-SHA512 of the raw body keyed with `PAYSTACK_SECRET_KEY`; `401` otherwise.
- Acts only on `charge.success`, and only after Paystack's verify API confirms the reference, amount and currency.
- Idempotent. Responses: `paid`, `duplicate`, `rejected` (mismatch, not marked paid), `ignored`, `unknown_reference`. Returns `500` on unexpected errors so Paystack retries.

**`GET /payments/verify/{reference}`**

- Auth `X-Donor-Session`; `404` for anyone else's reference. Used by the frontend return page `/donor/payment-return`.
- Returns `{"reference", "status": "pending|paid|failed|abandoned", "kind": "donation|pledge", "target_id", "amount_pence", "currency"}`.

**State.** `paystack_payments.status`: `pending` → `paid` | `failed` | `abandoned` (a late success still moves `failed` or `abandoned` to `paid`). Targets: `donor_contributions.status` and `pledges.payment_status` go `unpaid` → `pending_payment` → `paid` | `payment_failed`. A pledge's match `status` is never changed by payment. A confirmed payment posts to the ledger (`DR CASH`, `CR DONATIONS_IN`).

**Monthly gifts.** A paid gift sent with `monthly: true` starts the donor's plan. Cards are charged again by the worker each month, using the authorisation Paystack returns (stored encrypted). M-PESA and bank payments cannot be charged again, so those donors get a reminder in their inbox instead (`automatic: false`). Three failed charges in a row pause the plan.

Requester self-pay and the M-PESA STK callback were removed; `mpesa_transactions` is retained for history only.

## Tier 2 photo evidence

1. `POST /requests/pool/{id}/evidence` with multipart `file` (JPEG, PNG or PDF, max 5 MB) moves `pending_evidence` → `pending_check`. A Tier 3 request, already `pending_check`, accepts one photo too.
2. Audit staff see it in `GET /audit/evidence-queue` and view it with `GET /audit/evidence/{id}/photo`.
3. `POST /audit/evidence/{id}/approve` → `verified`. `POST /audit/evidence/{id}/reject` with `{"reason": "..."}` (3 to 500 characters) → `rejected`.

Files are stored under `EVIDENCE_STORAGE_DIR` and deleted by the worker after `EVIDENCE_RETENTION_DAYS` (default 30).

## Object identifiers

`GET /requests/mine` and `POST /requests/pool` return both `hashed_object_id` (a hash used by partners and the ledger) and `object_id_display` (the raw value the requester typed, for the requester and audit display only).

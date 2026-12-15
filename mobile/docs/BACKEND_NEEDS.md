# What the mobile app needs from the backend

This lists every endpoint and field the app uses: **what**, not how. The app talks to the
backend through `lib/core/api/http_api.dart`; every missing piece is marked `TODO(backend)`
there. Until these exist, the app runs on sample data (`USE_MOCK=true`, the default).

Conventions the app assumes:

- Money is sent and received in **cents** (`*_pence` fields, KSh x 100), like today.
- Times are ISO 8601 strings.
- Errors use FastAPI's `{"detail": "..."}`. Short `detail` strings (up to 140 chars) are shown
  to the user, so they must never contain tokens, phone numbers or codes.
- `401` means "session no longer valid": the app clears it and returns to sign-in.
- `429` means a limit was hit; `detail` (or `detail.reason`) is shown.
- Write endpoints accept an `Idempotency-Key` header (already true for donations, swap, pool).
- HTTPS only.

Legend: **Exists** = already in `../backend`, **Change** = exists but needs fields,
**New** = does not exist yet.

## 1. Sessions

Donors and people asking for help both sign in with a phone number and a 6-digit SMS code,
using the same two screens. The app never builds or sends a donor hash of its own.

| Who | Header the app sends | Where it comes from |
|---|---|---|
| Donor | `X-Donor-Session: <session_token>` | `POST /donor-auth/otp/verify` |
| Person asking for help | `X-Token: <token>` | `POST /tokens/otp/verify` |

The session is kept only in `flutter_secure_storage`.

| Endpoint | Status | Body | Returns |
|---|---|---|---|
| `POST /donor-auth/otp/request` | **Exists** | `phone` (`+2547XXXXXXXX` or `+2541XXXXXXXX`) | `{ok, expires_in_seconds}`. 429 if asked again within 60 s or more than 5 times an hour. |
| `POST /donor-auth/otp/verify` | **Exists** | `phone`, `code` | `{session_token, expires_at}`. 401 wrong or expired code; 429 after 5 wrong tries. |
| `POST /donor-auth/logout` | **Exists** | none (`X-Donor-Session`) | Revokes the donor session. Called by Me > Sign out before storage is cleared. |
| `POST /tokens/otp/request` | **Exists** | `phone` | `{ok, expires_in_seconds}` |
| `POST /tokens/otp/verify` | **Exists** | `phone`, `code` | `{token}`. 401 wrong or expired code; 429 after 5 wrong tries. |
| `POST /auth/donor/email/start`, `/verify` | **New** | `nickname`, `email` / `email`, `code` | Email sign-in. Until it exists the button shows "Coming soon" (`USE_MOCK=false`). |
| `POST /auth/donor/google/start`, `/finish` | **New** | none / `state` | `{url, state}` / `{token, needs_nickname}`. Until it exists the button shows "Coming soon". |
| Revoke a requester token | **New** | | Requester tokens are derived from the phone, so sign-out can only forget them on the device. |
| `DELETE /me` | **New** | none | 204. Deletes the account and personal data. Ledger rows stay (they never hold identity). |

How the app shows code errors: a wrong code says so and lets you retry; "expired" in the 401
`detail` offers "Resend code" at once; a 429 shows the wait (from `Retry-After` if sent, else 60 s
for "Please wait…", about an hour for "…in an hour") and pauses the keypad. A `Retry-After`
header on these 429s would make the wait exact.

The donor nickname typed on the phone screen is saved with `POST /donations/profile`
(`display_name`) after sign-in. People asking for help have no nickname on the backend yet
(see `GET /me`).

`POST /tokens` (exists) issues a requester token with no code. The app never uses it.

## 2. Donor profile

| Endpoint | Status | Needs |
|---|---|---|
| `GET /donations/profile` | **Change** | Add `email` (the app shows it masked: `k•••@gmail.com`). Keep `display_name` (= nickname) and `opt_in_ledger`. |
| `POST /donations/profile` | **Exists** | `display_name`, `opt_in_ledger`. Used for the nickname and "show my nickname on the ledger". |

## 3. Donor home and impact

| Endpoint | Status | Returns |
|---|---|---|
| `GET /donors/me/home` | **New** (optional) | `given_this_year_pence`, `families_helped`, `active_pledges`. Today the app adds these up from `/donations/mine` and `/pledges/mine`; `families_helped` shows 0 until this exists. |
| `GET /stats/week` | **New** | `given_pence`, `families_helped`, `tokens_sent`, `bundles_collected` for the last 7 days ("The circle this week", donors only). Falls back to `GET /stats/impact` counts and the donor-only `GET /stats/donated` total (all time). |
| `GET /stats/impact` | **Exists** | Public outcome counts only: `bundles_delivered`, `utility_meters_paid`, `student_terms_paid`. It has no money-in total. |
| `GET /stats/donated` | **Exists** | Donor session (or audit staff) only: `total_donated_pence`, `gift_count`, `donor_count`. The Impact screen's circle total and donor count come from here. No session gives 401. |
| `GET /donors/me/impact` | **New** | `total_pence`, `families_helped`, `by_category` (`{utility, school_fee, hospital_invoice, swap_bundle}` in pence), `level` (`name`, `next`, `progress` 0-1, `to_next_pence`), `badges` (`title`, `description`, `earned`). Today the app computes totals from receipts and uses built-in levels. |

## 4. Giving and Paystack

| Endpoint | Status | Needs |
|---|---|---|
| `POST /donations` | **Change** | Also accept `category` (`utility`/`school_fee`/`hospital_invoice`/`swap_bundle`, or null = anywhere), `campaign_id` (or null) and `monthly` (bool). |
| `POST /donations/{id}/pay` | **Exists** | Returns `authorization_url` (https) and `reference`. The app opens the URL in an in-app browser. |
| `GET /payments/verify/{reference}` | **Exists** | `status` (`paid`, `failed`, anything else = still pending), `amount_pence`. The app polls this every 3 s for up to 2 minutes, and again whenever it comes back to the foreground. |
| `GET /donations/mine` | **Change** | Add `reference` (Paystack reference shown on the receipt), `category`, `campaign_id`, `campaign_title`, `monthly`. |

Paystack's `callback_url` can stay on the web return page; the app does not need a deep link.
No Paystack keys are ever sent to the app.

## 5. Monthly giving (all **New**)

| Endpoint | Body | Returns |
|---|---|---|
| `GET /donors/me/monthly` | | `amount_pence`, `category`, `campaign_id`, `next_charge_at`, `paused`, or `404` if none. |
| `PATCH /donors/me/monthly` | `amount_pence?`, `paused?` | same object |
| `DELETE /donors/me/monthly` | | 204 |

Creating a plan happens through `POST /donations` with `monthly: true` (Paystack subscription or
authorisation reuse is a backend choice).

## 6. Pledges and campaigns

| Endpoint | Status | Needs |
|---|---|---|
| `GET /pledges/mine`, `POST /pledges` | **Exists** | `type`, `description`, `locality`, `max_value_pence`, `status` (`awaiting_match`, `matched`, `settled`), `created_at`. |
| `GET /campaigns` | **Change** | Add `category` per campaign (for its icon). Other fields as today. |

## 7. People asking for help

These screens show only the person's own figures. "You've been helped with KSh X" on Home is
added up in the app from their own `GET /requests/mine` (statuses `paid`, `fulfilled`,
`collected`). No ledger link and no circle-wide figure is shown to them.

| Endpoint | Status | Needs |
|---|---|---|
| `GET /me` | **New** | `nickname`, `phone_masked` or `phone_last9`, `registered` (bool), `area`, `household_size`, `main_need`. |
| `POST /me/registration` | **New** | `area` (Nairobi area name), `household_size` (1-20), `main_need` (category), `consent` (must be true). Returns the `/me` object. The app also calls `POST /requests/household` (exists). |
| `GET /me/limits` | **New** | `limits: [{category, min_pence, max_pence, frequency ("Once a week"), remaining}]`. |
| `POST /me/phone/start` | **New** | `phone`. Texts a code to the new number. |
| `POST /me/phone/verify` | **New** | `phone`, `code`. Returns the `/me` object. |
| `GET /lockers` | **New** | `lockers: [{id, name, area, address, hours}]` (Chui locker sites). |
| `POST /requests/swap` | **Exists** | `bundle_category` (`food` or `hygiene`), `locker_location` (locker `id`). |
| `POST /requests/pool` | **Change** | Today: `category`, `hashed_object_id` (meter / admission / invoice number), `amount_pence`. Add `institution` (school or hospital name). The school pattern `^[A-Z0-9]{6,10}$` rejects common admission numbers like `ADM-4471` or `4471/2024`; please allow `-` and `/` and 3-20 characters. |
| `POST /requests/pool/{id}/evidence` | **Exists** | Multipart `file` (bill or fee statement photo). |
| `GET /requests/mine` | **Change** | Add `title`/`institution`, `timeline: [{status, at}]`, `kplc_token`, `kplc_units`, `decline_reason`, `pickup_id`. |
| `GET /requests/{id}` | **New** | One request with the same fields. |
| `GET /pickups/mine` | **New** | `pickups: [{id, request_id, locker: {id, name, area, address, hours}, bundle ("food"/"hygiene"), pin, qr_payload, expires_at, collected}]`. |

Status values the app understands (mapped to Sent / Checking / Approved / Paid / Ready):
`submitted`, `pending`, `pending_evidence` -> Sent; `pending_check`, `flagged`, `in_review` ->
Checking; `verified`, `approved`, `submitted_to_partner` -> Approved; `voucher_issued`, `ready`,
`dispatched` -> Ready; `fulfilled`, `paid` -> Paid; `collected`; `rejected`/`declined`;
`withdrawn`.

## 8. Shared

| Endpoint | Status | Needs |
|---|---|---|
| `GET /ledger/public?limit=` | **Exists** | `entry_count`, `chain_ok`, `last_entries[]` (`amount_pence`, `category`, `created_at`, `entry_hash_prefix`). No money-in total or balance. Optional: `display_name` on entries where the donor opted in. Shown on donor screens only. |
| `GET /notifications/mine` | **Change** | Accept donor sessions too. Add `title` and `kind` (`payment`, `request`, `pickup`, `token`, `circle`). |
| `PATCH /notifications/read-all` | **Exists** | |
| `GET /helplines` | **Exists** | `name`, `number`, `sub`, `category`. The app lists `crisis`, `mental_health` and `emergency` categories first. |

## 9. Helplines in demo data

The demo data includes Kenyan support lines (999, Kenya Red Cross 1199, Befrienders Kenya,
Niskize, 1195 gender violence line, Childline 116). The programme team should verify them and
load the verified list into the `helplines` table before launch.

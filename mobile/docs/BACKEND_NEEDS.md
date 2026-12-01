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

## 1. Sessions (all **New**)

One session token per signed-in person, sent as `Authorization: Bearer <token>`.
Until the old routes read that header, the app also sends the same token as `X-Donor-Hash`
(donors) or `X-Token` (people asking for help).

| Endpoint | Body | Returns |
|---|---|---|
| `POST /auth/donor/email/start` | `nickname`, `email` | 204. Emails a 6-digit code (expires ~10 min, rate limited). |
| `POST /auth/donor/email/verify` | `email`, `code` | `{token}` |
| `POST /auth/donor/google/start` | none | `{url, state}`. `url` is the https Google consent page; `state` ties the result to this device. |
| `POST /auth/donor/google/finish` | `state` | `202` while waiting, then `{token, needs_nickname}` once Google redirected back to the backend. |
| `POST /auth/requester/sms/start` | `nickname`, `phone` (`+2547XXXXXXXX` or `+2541XXXXXXXX`) | 204. Texts a 6-digit code. |
| `POST /auth/requester/sms/verify` | `phone`, `code` | `{token}` |
| `POST /auth/sign-out` | none | 204, revokes the token. |
| `DELETE /me` | none | 204. Deletes the account and personal data (nickname, email or phone, history). Ledger rows stay (they never hold identity). |

Note: `POST /tokens` (exists) issues a requester token for any phone **without** a code. The app
does not use it, because that would skip the SMS check.

## 2. Donor profile

| Endpoint | Status | Needs |
|---|---|---|
| `GET /donations/profile` | **Change** | Add `email` (the app shows it masked: `k•••@gmail.com`). Keep `display_name` (= nickname) and `opt_in_ledger`. |
| `POST /donations/profile` | **Exists** | `display_name`, `opt_in_ledger`. Used for the nickname and "show my nickname on the ledger". |

## 3. Donor home and impact

| Endpoint | Status | Returns |
|---|---|---|
| `GET /donors/me/home` | **New** (optional) | `given_this_year_pence`, `families_helped`, `active_pledges`. Today the app adds these up from `/donations/mine` and `/pledges/mine`; `families_helped` shows 0 until this exists. |
| `GET /stats/week` | **New** | `given_pence`, `families_helped`, `tokens_sent`, `bundles_collected` for the last 7 days ("The circle this week"). Falls back to `GET /stats/impact` (all time). |
| `GET /stats/impact` | **Change** | Add `donor_count` (people giving). |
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
| `GET /ledger/public?limit=` | **Exists** | `total_pooled_pence`, `entry_count`, `chain_ok`, `last_entries[]` (`amount_pence`, `category`, `created_at`, `entry_hash_prefix`). Optional: `display_name` on entries where the donor opted in. |
| `GET /notifications/mine` | **Change** | Accept donor sessions too. Add `title` and `kind` (`payment`, `request`, `pickup`, `token`, `circle`). |
| `PATCH /notifications/read-all` | **Exists** | |
| `GET /helplines` | **Exists** | `name`, `number`, `sub`, `category`. The app lists `crisis`, `mental_health` and `emergency` categories first. |

## 9. Helplines in demo data

The demo data includes Kenyan support lines (999, Kenya Red Cross 1199, Befrienders Kenya,
Niskize, 1195 gender violence line, Childline 116). The programme team should verify them and
load the verified list into the `helplines` table before launch.

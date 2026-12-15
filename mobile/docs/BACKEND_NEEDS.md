# What the mobile app needs from the backend

Every screen now has a real endpoint, except donor sign-in with email or Google. Run the app
with `USE_MOCK=false` and an `API_BASE_URL`, and no sample data is used. `USE_MOCK=true` (the
default) keeps the demo mode.

The app talks to the backend through `lib/core/api/http_api.dart`. The full API reference is
`../docs/api.md`.

## Still needed

| What | Why | Needed |
|---|---|---|
| Donor email sign-in | The button shows "Coming soon" | `POST /auth/donor/email/start` `{nickname, email}`, `POST /auth/donor/email/verify` `{email, code}` -> a donor session. `GET /donations/profile` then also returns `email`. |
| Donor Google sign-in | The button shows "Coming soon" | `POST /auth/donor/google/start` -> `{url, state}`, `POST /auth/donor/google/finish` `{state}` -> a donor session and `needs_nickname` |
| KPLC units | The token screen can show "21.4 kWh"; the row is hidden without it | `kplc_units` on requests. The staff confirmation form records only the token, so finance would have to enter the units too. |

## Decisions for the team

Nothing here is broken. Each one is a choice about rules, wording or content, so nothing was
changed. The recommendation is a starting point.

| Decision | Today | Recommendation |
|---|---|---|
| **Daily limits** | A person can send 25 requests and ask for KSh 100,000 of bills a day (`MAX_REQUESTS_PER_DAY`, `MAX_VALUE_PENCE_PER_DAY` in `rate_limit/counter.py`). The app shows these real limits. The demo mode shows KSh 2,000 for power, 20,000 for school and 15,000 for health. | Lower them before launch: 3 requests a day, and a limit per bill type like the demo amounts. A limit per type needs a small backend change. |
| **Nicknames in public** | The ledger shows amount, category and time, never a name or nickname, and the app says so. A nickname shows only on the web leaderboard, with the donor's total, if the donor turned on "Join the leaderboard". Gifts given anonymously are left out. The app has no leaderboard screen. Rule 4.6 says public recognition must be totals only, with nothing about single gifts. | Keep names off the ledger. If the leaderboard matters to donors, add it to the app too. |
| **M-PESA and bank monthly gifts** | Only cards can be charged again without the donor, so M-PESA and bank donors get a reminder each month. The Monthly screen says "Next reminder" for them. | Keep the reminder. Also say so on the Give screen when "monthly" is turned on. |
| **Failed monthly charges** | We try again after 3 days and pause the gift after 3 failures in a row. The donor is told each time. | Keep. |
| **Refunds** | `POST /payments/refund` checks the payment but refuses to refund (`501`); engineering does it by hand. The app shows a gift with status `refunded` as "Refunded". | Finance and engineering agree the ledger reversal first, then automate it. Until then, whoever refunds by hand also sets the gift to `refunded`. |
| **Lockers and helplines** | The three lockers in the `lockers` table have placeholder addresses and opening hours. The helpline numbers have not been checked by the team. | Do not launch without this: confirm each locker with its partner, and call every helpline number. |
| **How long a bundle is held** | 7 days, then it is released and the person can ask again. | Keep, and agree it with the locker partners. |
| **Asking again after deleting an account** | Deleting an account erases everything, including the 7-day wait between bundles. A person could delete, join again and ask for another bundle straight away. | Accept it at launch and watch for it. Remembering a deleted phone, even as a hash, weakens the promise to erase everything, so get privacy advice first. |
| **"Families helped"** | Families the whole circle has helped since the donor's first gift, because gifts are pooled. | Keep, but change the label to "Families helped together". |
| **Donor sign-in with email or Google** | Both buttons say "Coming soon". | Launch with phone sign-in. Add email before Google: it needs no outside account. |
| **Web portal sessions** | The web portal still uses the older 16-character token, which is the same on every device. It now ends 30 days after the last sign-in. | Move the web portal to `session_token`, which the app already uses, then remove the older token. |

## Conventions

- Money is in **cents** (`*_pence`, KSh x 100). Times are ISO 8601.
- Errors are `{"ok": false, "reason": "...", "status": 409}`. If there is a `message`, the app
  shows that; otherwise it shows `reason` when it is 140 characters or less. Validation errors
  (with `errors`) show "Please check what you entered." None of these texts may contain tokens,
  phone numbers or codes.
- `401` on a signed-in call means the session ended: the app clears it and returns to sign-in.
  On sign-in calls it means a wrong or expired code.
- `429` shows the text, and the wait from `Retry-After` if it is sent.
- Writes send an `Idempotency-Key`. Sending a request again after a lost reply uses the same key.
- HTTPS only.

## Available now

### Sessions

| Who | Header | From |
|---|---|---|
| Donor | `X-Donor-Session: <session_token>` | `POST /donor-auth/otp/verify` |
| Person asking for help | `X-Token: <session_token>` | `POST /tokens/otp/verify` |

Both are opaque, last 30 days, are kept only in `flutter_secure_storage`, and stop working on the
server at sign-out. The app never sends an identifier that it made up itself.

| Endpoint | Used for |
|---|---|
| `POST /donor-auth/otp/request`, `/verify` | Donor sign-in by SMS code |
| `POST /tokens/otp/request`, `/verify` | Requester sign-in by SMS code |
| `POST /donor-auth/logout`, `POST /tokens/logout` | Sign out: revoke on the server, then clear storage |
| `DELETE /donors/me`, `DELETE /me` | Delete account. Requesters get `409` while a request is in progress. |

### Donor

| Endpoint | Used for |
|---|---|
| `GET`, `POST /donations/profile` | Nickname, "Join the leaderboard" (`opt_in_ledger`; it never affects the ledger) |
| `GET /donors/me/home`, `GET /stats/week` | Home |
| `GET /donors/me/impact`, `GET /stats/impact`, `GET /stats/donated` | Impact. Levels are worked out in the app from the donor's total; badges come from the server. |
| `POST /donations` (`category` or `campaign_id`, `monthly`), `POST /donations/{id}/pay`, `GET /payments/verify/{reference}` | Give. The app opens the checkout URL and then checks the payment; it never has a Paystack key. |
| `GET /donations/mine` | Receipts |
| `GET`, `PATCH`, `DELETE /donors/me/monthly` | Monthly giving. `automatic: false` means M-PESA or bank: the donor gets a reminder instead of a charge. |
| `GET /pledges/mine`, `POST /pledges` | Pledges |
| `GET /donors/me/campaigns` | Campaigns with live progress |
| `GET /donors/me/notifications`, `PATCH /donors/me/notifications/read-all` | Notifications |

"Families helped" counts the families the circle has helped since the donor's first paid gift.
Gifts are pooled and never traced to a person.

### People asking for help

Only the person's own figures. No ledger link and no circle-wide figure.

| Endpoint | Used for |
|---|---|
| `GET /me`, `PATCH /me` `{nickname}` | Profile. The phone comes back masked only. |
| `POST /me/registration` | `area`, `household_size` (1-20), `main_need`, `consent: true` |
| `GET /me/helped` | "You've been helped with", over all their requests |
| `GET /me/limits` | Your limits, as the server enforces them |
| `POST /me/phone/start`, `/verify` | Change phone, with a code sent to the new number. A wrong or expired code is `400`. |
| `GET /lockers` | Pickup lockers |
| `POST /requests/swap` | Food: `bundle_category` (`food`, `hygiene`), `locker_id`, `locker_location` (name), `household_size` |
| `POST /requests/pool`, `POST /requests/pool/{id}/evidence` | Power, school and health, and their photo. The app always sends a photo: without one, a bill under KSh 5,000 never reaches staff. |
| `GET /requests/mine` (latest 30), `GET /requests/{id}` | Requests, with `timeline`, `kplc_token`, `decline_reason`, `pickup_id` |
| `GET /pickups/mine` | PIN, QR code and time left. Bundles are held for 7 days; `pin` is null once collected. |
| `GET /notifications/mine`, `PATCH /notifications/read-all` | Notifications, with `title` and `kind` |

How backend statuses show in the app:

| Backend | App |
|---|---|
| `submitted`, `pending`, `pending_evidence` | Sent |
| `pending_check`, `flagged`, `in_review` | Checking |
| `verified` (bills), `approved`, `submitted_to_partner`, `disbursing` | Approved |
| `verified` (food), `reserved`, `voucher_issued`, `ready`, `dispatched` | Ready to collect |
| `fulfilled`, `paid` | Paid |
| `collected` | Collected |
| `rejected`, `declined` | Declined |
| `withdrawn` | Withdrawn |

### Both

| Endpoint | Used for |
|---|---|
| `GET /ledger/public` | Public ledger, on donor screens only |
| `GET /helplines` | Helplines: `crisis`, `mental_health` and `emergency` first |

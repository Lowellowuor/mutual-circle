# Authentication

Four credential types, one per caller class, plus two webhook verification schemes. All staff and partner checks happen in the API layer (`backend/src/mtc/auth/`).

| Caller | Credential | Header(s) | Code |
| :--- | :--- | :--- | :--- |
| Requester | 16-hex HMAC token | `X-Token` | `tokens/hmac.py` |
| Donor | Session token, after an SMS code | `X-Donor-Session` | `auth/donor.py`, `routes/donor_auth.py` |
| Staff | Cookie session with CSRF token | `__Host-mtc_console` cookie, `X-CSRF-Token` | `auth/accounts.py`, `auth/console_session.py`, `auth/deps.py` |
| Partner | Per-request HMAC (v2) or legacy signed key | see below | `auth/partner_signing.py` |

## 1. Requester: `X-Token`

- Issued by `POST /tokens/otp/verify` after `POST /tokens/otp/request` texts a 6-digit code. Kenyan mobile numbers only. See [Limits on SMS codes](#limits-on-sms-codes).
- `POST /tokens` gives a token without a code. It is for development and demos, and refuses (`403`) in production or with `OTP_REQUIRED=true`.
- The token is the first 16 hex characters of `HMAC-SHA256(TOKEN_HMAC_KEY_CURRENT, phone)`. The same phone always gives the same token, however the number is typed.
- The phone is **not** stored in plaintext. It is stored **encrypted at rest** (Fernet, keyed from `MESSAGING_ENCRYPTION_KEY`) together with a one-way hash, in the `requesters` table. The encrypted copy exists so the platform can send SMS (locker PINs, KPLC tokens). Decryption happens in memory only.
- No explicit expiry; ownership of a token is what authorises access. Every requester route checks that the request belongs to the calling token.
- Used by `/requests/*`, `/notifications/*`, `/surveys/*` (requester parts), `/privacy/*`.

## 2. Donor: SMS code and `X-Donor-Session`

Donors prove they hold a phone number, then use a session token.

1. `POST /donor-auth/otp/request` with `{"phone": "0712345678"}` sends a 6-digit code by SMS. Kenyan mobile numbers only.
2. `POST /donor-auth/otp/verify` with `{"phone": "0712345678", "code": "123456"}` returns `session_token` and `expires_at`.
3. Send the token as `X-Donor-Session` on every donor call. `401` means sign in again; `422` means the header is missing.
4. `POST /donor-auth/logout` with the same header ends the session.

The session lasts 30 days.

**What is stored.** A one-way hash of the phone number, a bcrypt hash of the code until it is used, and a SHA-256 digest of the session token. Never the number, the code or the token.

**Donor identity.** The first sign-in creates a random internal ID (`donor_hash`) for that phone number, and later sign-ins return to it on any device. Clients never send or receive it. Records made under the old `X-Donor-Hash` header, which the browser chose for itself, are not linked to anyone: the server cannot tell whose they were. That header is no longer read.

Used by `/donations/*`, `/pledges/*` and `/payments/verify/*`, except the public `GET /donations/leaderboard`. Payment verification returns `404` for another donor's reference.

### Limits on SMS codes

These cover requester (`/tokens/otp/*`) and donor (`/donor-auth/otp/*`) sign-in together. Code: `backend/src/mtc/auth/phone_codes.py`.

| Limit | Value |
| :--- | :--- |
| Code lifetime | 5 minutes, works once |
| Codes to one phone | 5 an hour and 10 a day |
| Between codes to one phone | 30 seconds for requesters, 60 for donors |
| Wrong codes for one phone | The 5th within an hour locks it for 15 minutes |
| Per IP address | 20 code requests and 30 checks a day ([how the address is found](./deploy.md#visitor-ip-addresses)) |

- **The phone limits hold whatever the IP address**, and both sign-ins count towards the same totals. `0712…`, `+254712…` and `254 712…` are one phone.
- **While a phone is locked**, the right code and requests for a new one are refused too, and any waiting code is cancelled. The right code clears earlier mistakes.
- A text that fails to send still counts.
- **Replies never depend on whether the number is registered.** A wrong, an expired and a missing code all return `401` with the same words. Limits and locks return `429`, with the seconds to wait in `Retry-After`.
- **Each lockout is written to the audit log** with the first 12 characters of the phone's keyed hash (`phone_ref`), so repeats can be seen without showing the number.
- Counts are kept in `phone_code_limits` under the keyed hash. The worker deletes them a day after their last use.

To unlock someone early, see [runbooks.md](./runbooks.md#2-pin-lockouts).

## 3. Staff: personal account and cookie session

Every staff member has their own row in `staff_accounts`: name, email or phone, roles, and a status of `invited`, `active`, `suspended` or `removed`. Who can do what is in [roles.md](./roles.md).

**Joining.** An admin calls `POST /console/staff/invites` and gets a link to pass on. The token is random, works once, expires after 48 hours and is stored only as a hash. It sits after the `#` in the link, so it never reaches a web server log. The person sets a password, adds the account to an authenticator app and confirms a code; only then does the account become `active`. Resending makes a new token and ends the old one. Links are not sent by email or SMS yet: the admin copies them.

**Passwords.** At least 12 characters with upper and lower case letters and a number, at most 72 bytes, and not a common word or the person's own name. Hashed with bcrypt.

**Sign in.** `POST /console/auth/login` with `identifier` (email or phone), `password` and either `totp_code` or `recovery_code`, never both. An authenticator code cannot be used twice. One `401` message covers every wrong detail. Repeated failures lock the account for 15 minutes (`429`).

**Session.**

- An opaque random value in the `__Host-mtc_console` cookie: `HttpOnly`, `Secure`, `SameSite=Strict`. Only its hash is stored, in `staff_sessions`.
- Ends after 30 idle minutes, after 12 hours, on sign-out, or when the account is suspended, removed, or its authenticator is reset. A password change ends the person's other sessions.
- Every request that changes something needs the `X-CSRF-Token` header (returned by sign-in and `GET /console/auth/session`) and an `Origin` listed in `CONSOLE_ORIGIN`.
- `SameSite=Strict` means the console and the API must share a registrable domain, such as `console.example.org` and `api.example.org`.

**Own account.** `GET /console/me` lists active sessions. `POST /console/me/password`, `DELETE /console/me/sessions/{id}` and `POST /console/me/sessions/sign-out` change them.

**Recovery codes.** Setting up an authenticator (invite, `create-admin`, or after a reset) returns 10 codes such as `7KQM-X2VD-PN4T-9HRC`, shown once. Only SHA-256 hashes are stored, tied to the account.

- Each code works once in place of `totp_code`. The password is still needed, and wrong codes count towards the same lockout.
- Using one writes `Signed in with a recovery code` to the audit log. The reply has `recovery_codes_left`, and the console shows it.
- `POST /console/me/recovery-codes` with `password` and `totp_code` replaces the whole set. A recovery code is not accepted there.
- Setting up a new authenticator replaces them. A reset, suspension or removal deletes them.

**Lost authenticator.** Sign in with a recovery code. A new phone needs a reset, because the codes do not set up an authenticator. Another admin calls `POST /console/staff/{id}/reset-authenticator`. All the person's sessions and recovery codes end, they cannot sign in, and the admin gets a 48-hour link for setting up a new one. The link still needs the person's existing password. The reset is in the audit log.

### Legacy shared logins (development and test only)

`POST /staff/login` with one shared ID and PIN per role still works when `ENVIRONMENT` is `development` or `test`. Everywhere else the login, its bearer sessions and `/admin/staff` are refused. See [deploy.md](./deploy.md#moving-from-shared-logins).

```json
{ "role": "fulfilment", "staff_id": "FULF-08", "pin": "••••", "totp_code": "123456" }
```

- Credentials come from `STAFF_*_ID` and `STAFF_*_PIN_HASH`. The staff ID must match the role.
- Returns an HS256 JWT signed with `JWT_SECRET`, valid for 8 hours and backed by a row in `staff_sessions`.
- `POST /staff/mfa/enroll` and `POST /staff/mfa/verify` add an authenticator to a legacy login.

## 4. Partner: signed requests

Partners (lockers, retailers, hospitals, utilities) authenticate in one of two ways. New integrations should use v2.

### v2: per-request HMAC (recommended)

| Header | Value |
| :--- | :--- |
| `X-Partner-Id` | Partner ID |
| `X-Key-Id` | Key ID, for example `pk_1a2b3c4d5e6f7a8b` |
| `X-Timestamp` | Unix epoch seconds |
| `X-Nonce` | Unique per request, 12 to 128 characters |
| `X-Signature` | Hex `HMAC-SHA256(secret_material, canonical)` |

Canonical string (newline-separated, no trailing newline):

```text
{METHOD}\n{PATH}\n{TIMESTAMP}\n{NONCE}\n{SHA256_HEX(BODY)}
```

`METHOD` is upper-case, `PATH` is the URL path including any `/api/v1` prefix, and `BODY` is the exact raw request bytes (empty body hashes the empty string).

```python
import hashlib, hmac, secrets, time, requests

def signed_headers(partner_id, key_id, secret, method, path, body=b""):
    ts, nonce = str(int(time.time())), secrets.token_hex(16)
    canonical = f"{method.upper()}\n{path}\n{ts}\n{nonce}\n{hashlib.sha256(body).hexdigest()}"
    sig = hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
    return {"X-Partner-Id": partner_id, "X-Key-Id": key_id, "X-Timestamp": ts,
            "X-Nonce": nonce, "X-Signature": sig, "Content-Type": "application/json"}
```

Server checks, in order: all headers present; nonce length; timestamp within **±300 seconds**; key exists, is active, not revoked and not expired, and its partner is active; signature matches (constant-time); nonce not seen before (atomic insert into `partner_nonces`, kept 5 minutes). Any failure returns `401`.

**Keys** live in `partner_keys` (per partner, with `active`, `expires_at`, `revoked_at`). Several keys can be active at once, so rotate by issuing a new key, moving the partner over, then revoking the old one. Issue a key with `issue_partner_key()` in `auth/partner_signing.py`; the secret is shown once at creation.

### Legacy: signed `X-Partner-Key`

Format `<raw-key>.<hex-signature>` where the signature is `HMAC-SHA256(PARTNER_HMAC_KEY, raw-key)`. Kept for migration. In production `PARTNER_HMAC_KEY` is required and unsigned keys are rejected; outside production, unsigned keys are accepted only when `PARTNER_HMAC_KEY` is unset. Generate a signed key:

```bash
python -c "from mtc.auth.partner_signing import sign_partner_key; print(sign_partner_key('<raw-key>'))"
```

All partner endpoints (`/partner/*`, `/partners/me*`, `/locker/collection-callback`) use the same dependency, so both schemes work everywhere.

## Webhook verification

| Endpoint | Scheme |
| :--- | :--- |
| `POST /paystack/webhook` | `X-Paystack-Signature` = HMAC-SHA512 of the raw body keyed with `PAYSTACK_SECRET_KEY`; constant-time compare; `401` on failure. The event is then confirmed with Paystack's verify API before anything is marked paid. |
| `POST /webhooks/chui` | `X-Webhook-Secret` must equal `CHUI_WEBHOOK_SECRET` (constant-time compare). In development an unset secret falls back to a dev value; in production it is required. |

## Failure modes

| Status | Cause |
| :--- | :--- |
| `401` | Missing or malformed credentials; bad, expired or revoked session; bad partner signature, stale timestamp, replayed nonce; MFA code missing or replayed |
| `403` | Wrong role; missing or wrong CSRF token or origin; a legacy staff login outside development; a requester accessing a request they do not own |
| `409` | MFA already enabled; request in an incompatible state; a change that would leave no active admin |
| `410` | Invite link used, cancelled, replaced or expired |
| `429` | Rate limit, or a PIN or phone lockout |

## Key rotation

- **Requester tokens:** only the SMS and USSD menus look up tokens derived from `TOKEN_HMAC_KEY_PREVIOUS`; **web token issuance does not**. Tokens are deterministic from the phone number, so changing `TOKEN_HMAC_KEY_CURRENT` changes every requester's token and orphans existing requests (`requests.token_hash`). Treat this key as permanent unless you first add dual-key lookup everywhere or a migration that re-hashes stored tokens.
- **Partner keys:** overlap old and new keys in `partner_keys` as described above.
- **`JWT_SECRET`:** rotating it ends legacy bearer sessions only. Console sessions are not signed with it; to end them see [runbooks.md](./runbooks.md#8-revoke-staff-sessions).
- **Ledger and anchor keys:** see [ledger-anchoring.md](./ledger-anchoring.md).

## Known limitations

These are properties of the current code, listed so integrators and reviewers can plan around them.

1. **`POST /tokens` outside production proves nothing.** Anyone who knows a phone number can get its token there. Set `OTP_REQUIRED=true` on any shared or staging server, and build the website with `VITE_DEMO_MODE=false`.
2. **The donor session token is kept in the browser's `localStorage`**, so a script injected into the public site could read it. It gives access to that donor's history, pledges and profile, not to money or to anyone else's data. Signing out ends it on the server.
3. **`POST /sms` and `POST /ussd` rely on a shared secret, not a signature.** `AT_WEBHOOK_SECRET` (required in production) must arrive as the `X-Webhook-Token` header or `?token=`, and `AT_ALLOWED_IPS` can restrict the source. Without the secret, development and staging accept any caller.
4. **Invite links are copied by hand** until an email or SMS provider is live, so the admin must send them over a private channel.
5. **Row-Level Security covers five tables only.** Requester paths run in a requester scope on `requests`, `notifications` and `vouchers`; other tables, such as household declarations and surveys, are isolated by `WHERE token_hash = ...` in application code. A connection with no scope is in system mode. See [database.md](./database.md#row-level-security).

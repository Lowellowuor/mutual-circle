# Authentication

Four credential types, one per caller class, plus two webhook verification schemes. All staff and partner checks happen in the API layer (`backend/src/mtc/auth/`).

| Caller | Credential | Header(s) | Code |
| :--- | :--- | :--- | :--- |
| Requester | Opaque session from SMS OTP sign-in, or the older 16-hex token | `X-Token` | `auth/requester.py`, `tokens/hmac.py` |
| Donor | Opaque session from SMS OTP sign-in | `X-Donor-Session` | `auth/donor.py`, `routes/donor_auth.py` |
| Staff | JWT with DB-backed session | `Authorization: Bearer <jwt>` | `auth/session.py`, `auth/deps.py` |
| Partner | Per-request HMAC (v2) or legacy signed key | see below | `auth/partner_signing.py` |

## 1. Requester: `X-Token`

- `POST /tokens/otp/verify` checks the SMS code from `POST /tokens/otp/request` (5-minute code, 5 wrong tries then `429` until a new code is requested) and returns two credentials. Either works as `X-Token`:
  - `session_token`: opaque and random. **New clients use this one.** The server stores only its SHA-256 digest in `requester_sessions`, and it expires after 30 days (`expires_at`).
  - `token`: the first 16 hex characters of `HMAC-SHA256(TOKEN_HMAC_KEY_CURRENT, phone)`, always the same for a phone. It stops working 30 days after the last sign-in (`requesters.signed_in_at`). The web portal still uses it.
- `POST /tokens/logout` revokes the credential it is called with. Every later call with it gets `401`. Signing in again by SMS works, and allows the derived token again.
- `POST /tokens` issues the derived token with no code and is disabled in production. Where it is enabled it counts as a sign-in, so it also brings back a signed-out or expired derived token.
- **Changing phone:** `POST /me/phone/start` texts a code to the **new** number and `POST /me/phone/verify` checks it. The account, its requests and its limits move to the new number, and every other sign-in is ended. A number that already has an account gets `409`.
- **Deleting the account:** `DELETE /me` runs the same erasure as `POST /privacy/erase` (`409` while a request is in flight) and ends every sign-in.
- The phone is **not** stored in plaintext. It is stored **encrypted at rest** (Fernet, keyed from `MESSAGING_ENCRYPTION_KEY`) together with a one-way hash, in the `requesters` table. The encrypted copy exists so the platform can send SMS (locker PINs, KPLC tokens). Decryption happens in memory only.
- Every requester route goes through `require_requester` and checks that the request belongs to the calling token.
- Used by `/requests/*`, `/notifications/*`, `/surveys/*` (requester parts), `/privacy/*`, `/me*`, `/lockers`, `/pickups/mine`.

## 2. Donor: `X-Donor-Session`

- Sign-in proves control of a Kenyan phone number: `POST /donor-auth/otp/request` texts a 6-digit code (5-minute expiry, 60-second resend gap, 5 codes an hour), and `POST /donor-auth/otp/verify` returns `{"session_token", "expires_at"}`. Wrong code: `401`; expired code: `401` asking for a new one; 5 wrong tries: `429` until a new code is requested.
- The session token is opaque and random; the server stores only its SHA-256 digest in `donor_sessions` and it expires after 30 days. `POST /donor-auth/logout` revokes it. Clients never build or send a donor hash of their own.
- Checked by `require_donor_session`. Used by `/donations/*`, `/pledges/*`, `/payments/verify/*`, `/donors/me/*`, `GET /stats/donated` and `GET /stats/week`. Payment verification returns `404` for references that belong to a different donor.
- The mobile app keeps the session only in the platform keystore (`flutter_secure_storage`).

## 3. Staff: `Authorization: Bearer <jwt>`

**Login.** `POST /staff/login` with:

```json
{ "role": "fulfilment", "staff_id": "FULF-08", "pin": "••••", "totp_code": "123456" }
```

- `role` is one of `enrolment`, `fulfilment`, `audit`. `pin` is 4 to 8 characters.
- Credentials come from environment variables (`STAFF_*_ID`, `STAFF_*_PIN_HASH`); there is no staff table. The PIN is checked with bcrypt, and the staff ID must match the role (a correct PIN with the wrong ID is rejected).
- `totp_code` is required **only if MFA has been enabled for that staff account** (see below).

**Session.** A successful login creates a row in `staff_sessions` and returns an HS256 JWT signed with `JWT_SECRET`, valid for **8 hours**. Claims: `sub` (staff ID), `role`, `sid` (session ID), `mfa`, `exp`.

**Validation on every request.** The JWT signature is checked, then the session row must exist, not be revoked, not be expired, and match the staff ID and role in the token. `POST /staff/logout` sets `revoked_at`, so a stolen token stops working immediately. `GET /staff/session` returns the current session.

**Role enforcement.** `require_role("<role>")` returns `403` for a valid session with the wrong role. Roles are mutually exclusive: `enrolment` cannot call fulfilment or audit routes, and so on. `/admin/depot`, `/admin/locker-stock` and `/admin/dedup` accept any authenticated staff session.

**TOTP MFA (RFC 6238, opt-in per account).**

1. `POST /staff/mfa/enroll` (authenticated) returns a Base32 `secret` and an `otpauth://` provisioning URI. Returns `409` if MFA is already enabled.
2. `POST /staff/mfa/verify` with a 6-digit `totp_code` activates MFA and marks the session MFA-verified.
3. From then on, login requires `totp_code`. Codes are SHA-1, 6 digits, 30-second steps, with 1 step of drift allowed, and **a used step cannot be replayed**.

MFA is not enforced for an account until that account has enrolled and verified. For production, enrol all three staff accounts before go-live.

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
| `403` | Wrong role, or a requester accessing a request they do not own |
| `409` | MFA already enabled; request in an incompatible state |
| `429` | Rate limit or PIN lockout |

## Key rotation

- **Requester tokens:** only the SMS and USSD menus look up tokens derived from `TOKEN_HMAC_KEY_PREVIOUS`; **web token issuance does not**. Tokens are deterministic from the phone number, so changing `TOKEN_HMAC_KEY_CURRENT` changes every requester's token and orphans existing requests (`requests.token_hash`). Treat this key as permanent unless you first add dual-key lookup everywhere or a migration that re-hashes stored tokens.
- **Partner keys:** overlap old and new keys in `partner_keys` as described above.
- **`JWT_SECRET`:** rotating it invalidates all staff sessions, so staff sign in again.
- **Ledger and anchor keys:** see [ledger-anchoring.md](./ledger-anchoring.md).

## Known limitations

These are properties of the current code, listed so integrators and reviewers can plan around them.

1. **`POST /tokens` skips phone ownership** outside production. Use `/tokens/otp/request` and `/tokens/otp/verify`, and set `OTP_REQUIRED=true` to turn the direct route off everywhere.
2. **The derived 16-hex requester token is the same on every device.** It expires 30 days after the last sign-in and sign-out revokes it, but both apply to every device using it, and each new sign-in extends it. Clients should use `session_token`; the web portal has not moved yet.
3. **`POST /sms` and `POST /ussd` rely on a shared secret, not a signature.** `AT_WEBHOOK_SECRET` (required in production) must arrive as the `X-Webhook-Token` header or `?token=`, and `AT_ALLOWED_IPS` can restrict the source. Without the secret, development and staging accept any caller.
4. **MFA is opt-in** per staff account (see above).
5. **Row-Level Security does not cover every table.** Requester and donor paths run in their own scope on the row-secured tables; other tables, such as household declarations and surveys, are isolated by `WHERE token_hash = ...` in application code. A connection with no scope is in system mode. See [database.md](./database.md#row-level-security).

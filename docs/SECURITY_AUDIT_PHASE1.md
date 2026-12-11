# Phase 1 Security Audit — Authentication & Identity

**Repository:** `scott-kenya/mutual-circle-lowell`  
**Audited ref:** `main`  
**Audit date:** 2026-12-11  
**Scope:** Static source review of requester, donor, staff and partner authentication paths. This is not a penetration test or a production configuration review.

## Executive summary

The codebase contains meaningful security controls, including server-generated requester OTPs, bcrypt password/OTP hashing, DB-backed staff sessions, staff lockouts, role checks, and a newer per-request partner HMAC scheme with timestamps and nonce replay protection.

However, two identity issues require priority remediation:

1. **Donor identity is not authenticated.** The browser generates a donor identifier and sends it in `X-Donor-Hash`; the API accepts any value of at least four characters. This affects donation history, donation creation, donor profile and pledge ownership.
2. **The web requester onboarding flow is inconsistent with production policy.** The backend disables direct `POST /tokens` issuance in production, but the frontend's `initializeSession` calls that endpoint. The frontend API client does not expose the OTP request/verify endpoints, so the normal web flow appears unable to complete production enrolment.

The requester OTP backend is substantially more mature than the older SECURITY.md description suggests, but OTP issuance still needs per-phone controls and verification needs IP-level abuse controls.

## Findings

### P0 — Donor identity can be impersonated

**Evidence**
- `frontend/src/lib/donorHash.ts` creates `donor-<Math.random()...>` and persists it in localStorage.
- `frontend/src/context/AppContext.tsx` loads this value as the donor identity and uses it for donor operations.
- `backend/src/mtc/routes/donors.py` accepts `X-Donor-Hash` if its length is at least four characters. There is no proof of ownership or server-side session lookup.
- `frontend/src/lib/apiClient.ts` sends the supplied value to donation and pledge endpoints.

**Impact**
A caller can choose another donor's identifier and access or alter data scoped to that identifier. The random localStorage value is an identifier, not an authentication factor. This affects `/donations/mine`, `/donations/profile`, donation creation/payment ownership, `/pledges/mine`, pledge creation and related donor operations.

**Required remediation**
- Introduce verified donor enrolment/login (SMS OTP or another explicitly selected verified channel).
- Issue high-entropy, server-generated opaque sessions; store only a hash of the session credential server-side.
- Add expiry, revocation, rotation and session/device management.
- Replace all `X-Donor-Hash` ownership checks with a single authenticated donor dependency that resolves donor identity from the verified session.
- Keep the public leaderboard aggregate and opt-in behavior.
- Plan legacy donor migration carefully. Do not attach old browser-generated identifiers to a person without a verified ownership claim. Preserve historic contributions as unclaimed/legacy records until a safe claim process exists.

### P0 — Requester web onboarding cannot use the production authentication policy

**Evidence**
- `backend/src/mtc/routes/public.py` implements `POST /tokens/otp/request` and `POST /tokens/otp/verify`. Direct `POST /tokens` returns 403 when `ENVIRONMENT=production` or `OTP_REQUIRED=true`.
- `frontend/src/context/AppContext.tsx` implements `initializeSession` by calling `api.issueTokenStrict(phone)`.
- `frontend/src/lib/apiClient.ts` implements `issueTokenStrict` by POSTing directly to `/tokens`. No corresponding OTP request/verify client functions were found in that file.

**Impact**
The normal web requester enrolment path will receive 403 in production unless another UI path bypasses this method. The OTP backend may work for other channels, but the web UI is not wired to it in the inspected code.

**Required remediation**
- Build an explicit two-step web flow: request OTP, verify OTP, then persist the returned requester token.
- Never display or log OTP values.
- Handle delivery failure, resend cooldown, expiry, attempt exhaustion and session logout.
- Add integration tests proving the web flow works with `ENVIRONMENT=production` and `OTP_REQUIRED=true`.
- Remove or clearly isolate the development-only direct token path so it cannot accidentally be called by production UI.

### P1 — OTP issuance and verification need stronger abuse controls

**Evidence**
- `backend/src/mtc/routes/public.py` uses a cryptographically secure six-digit OTP, hashes it, expires it after five minutes and limits verification attempts to five.
- OTP request currently calls `check_ip_rate_limit(... endpoint="otp_request")`; the generic default in `backend/src/mtc/rate_limit/counter.py` is 100 requests per IP per day.
- A new OTP request upserts the challenge for the phone and resets attempts to zero.
- OTP verification has a per-challenge attempt limit but no corresponding IP-level verification throttle in the route.

**Impact**
A single phone can be sent repeated messages within the IP quota, and an attacker can repeatedly request fresh challenges to reset the per-challenge attempt counter. Verification traffic can also be distributed across IPs. Exact exploitability depends on proxy/IP configuration and SMS provider limits.

**Required remediation**
- Add atomic per-phone send cooldowns and rolling quotas, in addition to per-IP quotas.
- Add per-phone and per-IP verification throttles that cannot be reset by requesting a new code.
- Add resend throttling, provider spend limits/alerts and abuse monitoring.
- Make the client-IP trust model explicit; only trust forwarded headers from known reverse proxies.
- Test concurrent OTP requests and concurrent verification attempts.

### P1 — Requester bearer tokens are deterministic and have no explicit session lifecycle

**Evidence**
- `backend/src/mtc/tokens/hmac.py` derives the requester token from the phone number and configured HMAC salt, truncating the result to 16 hexadecimal characters.
- Requester routes accept the token through `X-Token` after a format check. The token itself is the bearer credential.
- The inspected requester dependency does not check a session expiry or revocation record.

**Impact**
A copied token can be replayed until key rotation or another invalidation mechanism takes effect. There is no per-device logout/revocation model. A 16-hex-character token is also a shorter credential than a dedicated high-entropy session secret.

**Required remediation**
- Separate stable requester identity from session credentials.
- Issue random high-entropy session tokens after OTP verification; persist only a token hash.
- Add expiry, revocation, rotation and multi-device session handling.
- Keep phone-number lookup protected with a server-held HMAC; do not use the lookup pseudonym itself as the session secret.
- Design a backwards-compatible migration for existing requester records and all four access channels (web, SMS, USSD, WhatsApp).

### P1 — Partner authentication has a legacy compatibility path

**Evidence**
- `backend/src/mtc/auth/partner_signing.py` supports a newer per-request HMAC scheme with per-partner key IDs, timestamps, nonces and replay storage.
- The same module retains a legacy signed `X-Partner-Key` path for compatibility.

**Impact**
The newer scheme is a good improvement, but retaining two authentication protocols increases the attack surface and complicates key rotation and partner onboarding. Legacy credentials may remain valid longer than intended.

**Required remediation**
- Inventory active partners and identify which protocol each uses.
- Set a dated deprecation window for legacy signed keys.
- Enforce expiry, revocation and rotation for every partner credential.
- Add tests proving a revoked/expired legacy credential cannot authenticate.
- Remove the legacy path once partner clients have migrated.

### P1 — Staff accounts still need an individual-account rollout check

**Evidence**
- `backend/src/mtc/auth/staff.py` supports DB-backed staff identities, active flags and PIN hashes, but retains environment-variable fallback credentials and automatic migration.
- `backend/src/mtc/main.py` still requires the three legacy role credential environment variables at startup in production/staging.
- `backend/src/mtc/routes/staff.py` has IP and staff-ID lockouts and supports TOTP when enabled; production role dependencies reject sessions without MFA.

**Impact**
The implementation has moved beyond the old “three shared accounts” description, but production remains coupled to legacy role credentials. Individual-account coverage and actual MFA enrollment must be verified before relying on the policy.

**Required remediation**
- Confirm every active staff member has a distinct DB-backed identity.
- Verify TOTP is enabled for every production staff account.
- Remove legacy env credential fallback and startup requirements after migration.
- Add tests for inactive users, role changes, MFA disable/re-enrolment and lockout recovery.

## Positive controls confirmed in source

- Requester OTP uses a secure random generator, password hashing, a five-minute expiry and five failed attempts.
- Staff sessions are JWT-backed and checked against DB revocation/expiry state.
- Staff endpoints use role dependencies; production requires an MFA-verified session.
- Staff login has lockout counters scoped by IP and staff ID.
- Partner v2 authentication uses request-body hashing, timestamp skew checks, nonces and atomic replay prevention.
- Paystack webhook code verifies signatures and then verifies the transaction with Paystack before applying payment state changes.

## Recommended implementation sequence

1. **Donor identity/session redesign** — do not ship more donor functionality until ownership is trustworthy.
2. **Wire requester OTP into the web UI** — restore production requester onboarding.
3. **Harden OTP throttling** — per-phone and per-IP send/verify quotas, resend cooldown and SMS spend controls.
4. **Requester session lifecycle** — move from deterministic phone-derived bearer tokens to revocable session credentials, with a staged multi-channel migration.
5. **Partner protocol retirement** — migrate all partners to per-request HMAC and remove legacy compatibility.
6. **Staff identity cleanup** — verify individual accounts/MFA and retire shared environment credentials.

## Validation required before production

- Donor A cannot read, modify, pay, or create pledges under donor B's session.
- Random or guessed `X-Donor-Hash` values are rejected.
- Donor session expiry, revocation and logout are enforced on every donor route.
- Web requester OTP enrolment succeeds in production configuration; direct token issuance remains blocked.
- OTP resend and verification abuse tests pass under concurrent requests and multiple IPs.
- Requester session revocation/expiry is enforced consistently across web, SMS, USSD and WhatsApp.
- Expired/revoked partner credentials and replayed signatures are rejected.
- Every production staff account is individual and MFA-verified.

## Audit limitations

This was a static review of the repository's default `main` branch. It did not include production environment variables, deployed database contents, live provider configuration, a running application, penetration testing, or verification of the deployed Vercel/backend versions. Findings should be validated against the exact deployed commit before rollout.

# API Integration Guide

For frontend, mobile and partner developers. Endpoint-by-endpoint detail is in [api.md](./api.md); authentication detail is in [auth.md](./auth.md).

## Base URL and tooling

| Item | Value |
| :--- | :--- |
| Versioned base path | `/api/v1` (preferred) |
| Legacy aliases | The same routes without the prefix (for example `/tokens`) remain active |
| Local server | `http://127.0.0.1:8000` |
| Swagger UI / ReDoc | `/docs`, `/redoc` |
| OpenAPI 3.1 schema | `/openapi.json`, or the checked-in [`openapi.json`](./openapi.json) |
| Health | `GET /health` (liveness and DB), `GET /ready` (readiness), `GET /metrics` (Prometheus) |

Generate a typed TypeScript client:

```bash
npx openapi-typescript http://127.0.0.1:8000/openapi.json -o src/types/api.d.ts
```

## Authentication at a glance

| Caller | Credential | Header(s) |
| :--- | :--- | :--- |
| Requester | 16-hex token from `POST /tokens/otp/verify`, after an SMS code | `X-Token` |
| Donor | Session token from `POST /donor-auth/otp/verify`, after an SMS code | `X-Donor-Session` |
| Staff (`enrolment`, `fulfilment`, `audit`, `finance`, `admin`) | Personal account: `POST /console/auth/login` sets a session cookie | Cookie, plus `X-CSRF-Token` and `Origin` on writes |
| Partner | Per-request HMAC signature (recommended) or legacy signed key | `X-Partner-Id`, `X-Key-Id`, `X-Timestamp`, `X-Nonce`, `X-Signature`, or `X-Partner-Key` |
| Paystack webhook | HMAC-SHA512 of the raw body | `X-Paystack-Signature` |
| Chui locker webhook | Shared secret | `X-Webhook-Secret` |

Full details, including how to compute a partner signature, are in [auth.md](./auth.md).

## Error envelope

Every error from a handled path returns:

```json
{ "ok": false, "reason": "human-readable message", "status": 409 }
```

Validation failures (`422`) add an `errors` array with the Pydantic detail. Common statuses:

| Status | Meaning |
| :--- | :--- |
| `400` | Bad request |
| `401` | Missing or invalid credentials (also partner signature, nonce replay or skew failures) |
| `403` | Authenticated but the wrong role or owner |
| `404` | Not found |
| `409` | State conflict, duplicate settlement, or request already in flight |
| `422` | Validation error |
| `429` | Rate limit, or a PIN or phone lockout |
| `503` | An upstream provider (for example Paystack) is unreachable |

## Idempotency

Send `Idempotency-Key: <uuid>` on donation and pledge creation and on their `/pay` endpoints. The server claims the key, and if the same key is replayed it returns the stored response; if the original is still in flight it returns `409` and the client should retry. Keys are scoped per caller and kept for 24 hours. The web client generates a UUID automatically.

## Rate limits

| Limit | Value | Scope |
| :--- | :--- | :--- |
| Requests per day | 25 | Per requester token |
| Value per day | KES 100,000 (`10,000,000` pence) | Per requester token |
| SMS sign-in codes | 5 an hour and 10 a day; 5 wrong codes lock for 15 minutes | Per phone, requester and donor together ([auth.md](./auth.md#limits-on-sms-codes)) |
| SMS sign-in codes | 20 requests and 30 checks a day | Per client IP |
| IP throttling | Applied to `/pay` (donations and pledges) and partner `/redeem` | Per client IP |
| Locker PIN failures | 3 strikes, then a 15-minute lockout | Per locker scope |

Breaches return `429`. An IPv6 address counts together with the rest of its /64. Behind a proxy, set `TRUSTED_PROXIES` ([deploy.md](./deploy.md#visitor-ip-addresses)).

## Typical flows

**Requester (food bundle)**

1. `POST /tokens/otp/request` with `{"phone": "+2547..."}`, then `/tokens/otp/verify` with the SMS code, returns `{"token": "..."}`. Outside production, `POST /tokens` skips the code.
2. `POST /requests/swap` with `X-Token` returns a request and a 6-digit locker PIN.
3. The requester collects at the locker using the PIN. `POST /requests/{id}/collect` (or the locker webhook) marks it `collected`.

**Requester (bill)**

1. `POST /requests/pool` creates a request and assigns a tier ([tiers.md](./tiers.md)).
2. Tier 2: upload a bill photo with `POST /requests/pool/{id}/evidence`.
3. Staff verify; fulfilment asks for a payout to a named recipient, a second person approves that recipient and amount, and it is dispatched, transferred or issued as a voucher ([payout.md](./payout.md)).

**Donor**

1. `POST /donor-auth/otp/request`, then `/otp/verify` with the SMS code, returns a `session_token`. Send it as `X-Donor-Session` from here on.
2. `POST /donations` (or `/pledges`).
3. `POST /donations/{id}/pay` returns a Paystack `authorization_url`; redirect the browser there.
4. After checkout, call `GET /payments/verify/{reference}` from the return page.

## Webhooks you receive or expose

| Endpoint | Caller | Verification |
| :--- | :--- | :--- |
| `POST /paystack/webhook` | Paystack | `X-Paystack-Signature` (HMAC-SHA512 of raw body); `401` on mismatch |
| `POST /webhooks/chui` | Chui lockers | `X-Webhook-Secret` constant-time compare |
| `POST /locker/collection-callback` | Authenticated locker partner | Partner auth (see [auth.md](./auth.md)) |
| `POST /sms`, `POST /ussd` | Africa's Talking | See [Known limitations](./auth.md#known-limitations) |

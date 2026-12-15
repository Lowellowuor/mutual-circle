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
| Requester | `session_token` from `POST /tokens/otp/verify` (SMS code); the older 16-hex `token` also works | `X-Token` |
| Donor | Opaque session from `POST /donor-auth/otp/verify` (SMS code) | `X-Donor-Session` |
| Staff (`enrolment`, `fulfilment`, `audit`) | JWT from `POST /staff/login` (8-hour session) | `Authorization: Bearer <jwt>` |
| Partner | Per-request HMAC signature (recommended) or legacy signed key | `X-Partner-Id`, `X-Key-Id`, `X-Timestamp`, `X-Nonce`, `X-Signature`, or `X-Partner-Key` |
| Paystack webhook | HMAC-SHA512 of the raw body | `X-Paystack-Signature` |
| Chui locker webhook | Shared secret | `X-Webhook-Secret` |

Full details, including how to compute a partner signature, are in [auth.md](./auth.md).

## Error envelope

Every error from a handled path returns:

```json
{ "ok": false, "reason": "human-readable message", "status": 409 }
```

Some errors add a `message` to show to people (then `reason` is a code) and extra fields such as `retry_after_days`. Waits on a `429` are also sent as `Retry-After`. Validation failures (`422`) add an `errors` array with the Pydantic detail; do not show those to people. Common statuses:

| Status | Meaning |
| :--- | :--- |
| `400` | Bad request |
| `401` | Missing or invalid credentials (also partner signature, nonce replay or skew failures) |
| `403` | Authenticated but the wrong role or owner |
| `404` | Not found |
| `409` | State conflict, duplicate settlement, or request already in flight |
| `422` | Validation error |
| `429` | Rate limit or PIN lockout |
| `503` | An upstream provider (for example Paystack) is unreachable |

## Idempotency

Send `Idempotency-Key: <uuid>` on donation and pledge creation and on their `/pay` endpoints. The server claims the key, and if the same key is replayed it returns the stored response; if the original is still in flight it returns `409` and the client should retry. Keys are scoped per caller and kept for 24 hours. The web client generates a UUID automatically.

## Rate limits

| Limit | Value | Scope |
| :--- | :--- | :--- |
| Requests per day | 25 | Per requester token |
| Value per day | KES 100,000 (`10,000,000` pence) | Per requester token |
| IP throttling | Applied to `/pay` (donations and pledges) and partner `/redeem` | Per client IP |
| Locker PIN failures | 3 strikes, then a 15-minute lockout | Per locker scope |

Breaches return `429`.

## Typical flows

**Requester (food bundle)**

1. `POST /tokens/otp/request`, then `POST /tokens/otp/verify`, for the `session_token`.
2. `GET /lockers`, then `POST /requests/swap` with `X-Token`, returns a request and a 6-digit locker PIN. `GET /pickups/mine` shows it again.
3. The requester collects at the locker using the PIN. `POST /requests/{id}/collect` (or the locker webhook) marks it `collected`.

**Requester (bill)**

1. `POST /requests/pool` creates a request and assigns a tier ([tiers.md](./tiers.md)).
2. Tier 2: upload a bill photo with `POST /requests/pool/{id}/evidence`.
3. Staff verify; fulfilment dispatches or issues a voucher ([payout.md](./payout.md)).

**Donor**

1. Sign in: `POST /donor-auth/otp/request`, then `POST /donor-auth/otp/verify` for the session.
2. `POST /donations` (or `/pledges`) with `X-Donor-Session`.
3. `POST /donations/{id}/pay` returns a Paystack `authorization_url`; redirect the browser there.
4. After checkout, call `GET /payments/verify/{reference}` from the return page.

**Signing out and deleting an account.** Requesters: `POST /tokens/logout`, `DELETE /me`. Donors: `POST /donor-auth/logout`, `DELETE /donors/me`.

## Webhooks you receive or expose

| Endpoint | Caller | Verification |
| :--- | :--- | :--- |
| `POST /paystack/webhook` | Paystack | `X-Paystack-Signature` (HMAC-SHA512 of raw body); `401` on mismatch |
| `POST /webhooks/chui` | Chui lockers | `X-Webhook-Secret` constant-time compare |
| `POST /locker/collection-callback` | Authenticated locker partner | Partner auth (see [auth.md](./auth.md)) |
| `POST /sms`, `POST /ussd` | Africa's Talking | See [Known limitations](./auth.md#known-limitations) |

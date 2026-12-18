# Mutual Circle Documentation

Reference documentation for the Mutual Circle platform (API `v1.0.0`). Each document is checked against the code in this repository; where a document names a file, that file is the source of truth.

| Document | Read it to learn |
| :--- | :--- |
| [api-guide.md](./api-guide.md) | How to integrate: base URL, auth modes, errors, idempotency, rate limits, typed client |
| [api.md](./api.md) | Endpoint reference by actor, request lifecycle, payments and evidence |
| [auth.md](./auth.md) | The four authentication schemes, MFA, sessions, partner request signing, key rotation |
| [roles.md](./roles.md) | The eight roles, what each can do, and the permission matrix |
| [tiers.md](./tiers.md) | Verification tiers and how requests move through them |
| [payout.md](./payout.md) | Money in and money out: Paystack, dispatch, vouchers, KPLC delivery |
| [ledger-anchoring.md](./ledger-anchoring.md) | The ledger hash chain, signed anchors, and how to verify one |
| [database.md](./database.md) | Tables, migrations, double-entry accounts, Row-Level Security |
| [deploy.md](./deploy.md) | Local setup, environment variables, deployment targets, post-deploy checks |
| [runbooks.md](./runbooks.md) | Incident response and routine operations |
| [openapi.json](./openapi.json) | Machine-readable OpenAPI 3.1 contract (generated; do not edit by hand) |

## Conventions

- **Money** is always an integer in `pence`: 1 KES = 100 pence. KES 5,000 = `500000`.
- **Paths** are shown without the `/api/v1` prefix. Every path is served both at `/api/v1/<path>` (preferred) and at `/<path>` (legacy alias).
- **Errors** use one envelope: `{"ok": false, "reason": "...", "status": <http status>}`.

## Keeping these docs accurate

- Regenerate the contract after any API change: `python backend/scripts/export_openapi.py docs/openapi.json`. `tests/test_api_contract.py` guards drift.
- When you change auth, tiers, statuses or the ledger, update the matching document in the same pull request.

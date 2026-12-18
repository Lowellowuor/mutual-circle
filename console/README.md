# Staff console

The web app for Mutual Circle staff: requests, payouts, lockers, audit, ledger and the staff list. It is separate from the public app in `frontend/` and is meant to run on its own subdomain.

## Run it locally

Needs Node.js 22.22 or newer, and the backend on `http://localhost:8000`.

```bash
cp .env.example .env
npm ci
npm run dev          # http://localhost:5180
```

Use `localhost`, not `127.0.0.1`, for both the console and the API. Use Chrome or Firefox: Safari does not keep secure cookies on plain `http://localhost`.

No account yet? Create the first admin in `backend/`:

```bash
PYTHONPATH=src python -m mtc.cli create-admin
```

## Checks

```bash
npm run lint
npm run typecheck
npm test
npm run build        # output in dist/
```

## How it is put together

| Path | What is there |
| :--- | :--- |
| `src/lib/api.ts` | The only place that calls the API: cookie, CSRF token, errors |
| `src/lib/session.tsx` | Signed in, signed out, expired; keeps an active session alive |
| `src/lib/roles.ts` | Navigation, and which role sees what. The server enforces the same rules. |
| `src/ui/` | Shared pieces: buttons, cards, tables, dialogs |
| `src/screens/` | One file per screen |
| `src/index.css` | Colours and glass, light and dark |

Nothing about the session is kept in browser storage, only the light or dark choice.

Hosting, security headers and the subdomain: [`../docs/deploy.md`](../docs/deploy.md#staff-console). Roles: [`../docs/roles.md`](../docs/roles.md).

Poppins is bundled under the SIL Open Font License (`public/poppins-OFL.txt`).

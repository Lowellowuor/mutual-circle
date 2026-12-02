# Deployment

Backend: a stateless FastAPI service (Docker image) plus an outbox worker, on any container host. Database: PostgreSQL (Neon supported). Frontend: a static Vite build. See also [`../DEPLOYMENT.md`](../DEPLOYMENT.md) for the one-time first-deploy business setup, and [database.md](./database.md) for migrations.

## Local development

**Prerequisites:** Python 3.11+, Node.js 20+, and PostgreSQL 15+ (Docker is the easiest source).

```bash
# Database (from the repo root)
docker compose up -d postgres

# Backend
cd backend
python -m venv .venv
source .venv/bin/activate              # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt        # there is no pyproject.toml
cp .env.example .env                   # Windows: Copy-Item .env.example .env
# set DATABASE_URL_MAIN and the secrets in .env (see below)
alembic upgrade head
uvicorn mtc.main:app --reload --host 127.0.0.1 --port 8000 --app-dir src

# Worker (second terminal): delivers SMS and housekeeping
python scripts/run_worker.py --interval 5     # add --once for a single cycle

# Frontend (third terminal)
cd frontend
npm install --legacy-peer-deps
npm run dev                            # http://localhost:3000/mutual-circle/
```

The `/mutual-circle/` suffix is intentional (the `base` setting in `frontend/vite.config.ts`).

**Full stack in Docker:** `docker compose up --build` starts Postgres (`:5432`), the API (`:8000`) and the worker. Compose overrides `DATABASE_URL_MAIN` to its own Postgres and reads the rest from `backend/.env`.

**Tests.** `cd backend && pytest -q` needs a live Postgres, migrations applied, and the dummy environment from `.github/workflows/ci.yml`. `scripts/integration-test.ps1` runs an end-to-end check against a temporary backend on port 8010 (it stops stray venv Python processes first, so stop your dev server before running it).

## Environment variables (backend)

Defaults live in `backend/src/mtc/config.py`. Generate each secret independently:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

| Variable | Required | Notes |
| :--- | :--- | :--- |
| `ENVIRONMENT` | | `development` (default), `staging`, `production` |
| `DATABASE_URL_MAIN` | yes | `postgresql://user:pass@host/db`; add `?sslmode=require` for Neon or any remote host |
| `JWT_SECRET` | prod | Signs staff session JWTs |
| `LEDGER_HMAC_KEY` | prod | Keys the ledger hash chain. Never change after launch without a migration plan. |
| `TOKEN_HMAC_KEY_CURRENT` | prod | Derives requester tokens. Do not change after launch (see [auth.md](./auth.md#key-rotation)). |
| `TOKEN_HMAC_KEY_PREVIOUS` | | Declared but not used by any code path |
| `PARTNER_HMAC_KEY` | prod | Legacy signed partner keys |
| `CHUI_WEBHOOK_SECRET` | prod | Compared with the `X-Webhook-Secret` header |
| `PAYSTACK_SECRET_KEY` | prod | `sk_test_...` locally, `sk_live_...` in production; also verifies webhook signatures |
| `AT_API_KEY` | prod | Africa's Talking |
| `MESSAGING_ENCRYPTION_KEY` | yes in practice | Encrypts stored phone numbers (Fernet). Not in the startup check, but `POST /tokens` and SMS fail without it. |
| `STAFF_ENROL_ID`, `STAFF_FULF_ID`, `STAFF_AUDIT_ID` | prod, staging | Staff login IDs |
| `STAFF_ENROL_PIN_HASH`, `STAFF_FULF_PIN_HASH`, `STAFF_AUDIT_PIN_HASH` | prod, staging | bcrypt hashes: `python -c "import bcrypt; print(bcrypt.hashpw(b'PIN', bcrypt.gensalt()).decode())"` |
| `PAYSTACK_CURRENCY` | | Default `KES`; must be a currency your account can charge |
| `PAYSTACK_CALLBACK_URL` | | Default `http://localhost:3000/mutual-circle/donor/payment-return`; production: your deployed return page |
| `AT_ENVIRONMENT`, `AT_USERNAME`, `AT_SENDER_ID` | | Default `sandbox`; set `production` and your credentials live |
| `EVIDENCE_STORAGE_DIR`, `EVIDENCE_MAX_SIZE_MB`, `EVIDENCE_RETENTION_DAYS` | | Defaults `uploads/evidence`, `5`, `30` |
| `LOG_LEVEL`, `DB_COMMAND_TIMEOUT` | | Defaults `info`, `10` seconds |
| `LEDGER_ANCHOR_HMAC_KEY`, `LEDGER_ANCHOR_REPO_DIR`, `LEDGER_ANCHOR_REPO_URL` | anchoring only | Read by the publisher script from the process environment; see [ledger-anchoring.md](./ledger-anchoring.md) |

**Production fail-fast.** With `ENVIRONMENT=production` the app refuses to start unless `JWT_SECRET`, `LEDGER_HMAC_KEY`, `TOKEN_HMAC_KEY_CURRENT`, `PARTNER_HMAC_KEY`, `CHUI_WEBHOOK_SECRET`, `PAYSTACK_SECRET_KEY` and `AT_API_KEY` are each at least 32 characters. In `staging` and `production`, missing staff IDs or PIN hashes also stop startup. Run `python backend/scripts/preflight_check.py` before every cutover.

## Backend targets

All targets run the same image and the same start command: `alembic upgrade head`, then Uvicorn. **Always run the worker as well as the API**, or SMS and housekeeping will not run.

| Target | Config | Notes |
| :--- | :--- | :--- |
| **Docker** | `backend/Dockerfile` | Multi-stage, Python 3.11-slim, non-root user `mtc`, exposes 8000, `HEALTHCHECK` on `/health` |
| **Fly.io** | `fly.toml` | Region `jnb`; process groups `app` (migrates then serves) and `worker`; HTTPS forced; one machine always on; `/health` check every 15 s |
| **Railway** | `railway.toml` | Dockerfile build, `/health` check, restart on failure (5 retries). Add a second service running `python scripts/run_worker.py --interval 5` for the worker. |
| **Procfile hosts** | `backend/Procfile` | `web` and `worker` entries |
| **Vercel (serverless)** | `vercel.json`, `api/index.py` | Serves the API from the same project as the frontend. See the caveats below. |

**Vercel caveats.** `api/index.py` strips the `/api` prefix before handing the request to FastAPI, so call the legacy unversioned paths there (`/api/tokens`, not `/api/api/v1/...`); `VITE_API_URL=/api` does this. A serverless function cannot run the worker and has no persistent disk, so SMS delivery and photo evidence need a separate worker and storage.

**Persistent evidence storage.** Mount a volume (or object-storage mount) at `EVIDENCE_STORAGE_DIR`. Container filesystems are ephemeral, so uploads vanish on redeploy otherwise.

## Frontend

The frontend is a static build (`npm run build` in `frontend/`, output `frontend/dist`). Set `VITE_API_URL` at build time; there is no runtime config. See [`../frontend/README.md`](../frontend/README.md).

- **GitHub Pages:** `VITE_API_URL=https://<api-host> npm run deploy` in `frontend/`. It builds, copies `index.html` to `404.html` (SPA fallback), and publishes with `gh-pages`. There is no GitHub Actions workflow for the frontend deploy; the repository's workflows are `ci.yml` (lint, build, tests) and `anchor.yml` (hourly ledger anchor).
- **Vercel:** `vercel.json` builds with `npm run build` and rewrites `/api/*` to the function and everything else to `index.html`.
- **Other static hosts:** serve `dist/` with a fallback to `index.html` (nginx: `try_files $uri $uri/ /index.html;`; Netlify and similar: rewrite all paths).

The backend must allow the frontend origin in CORS (`backend/src/mtc/main.py`). `localhost`/`127.0.0.1` on ports 3000 and 5173 and `https://lowellowuor.github.io` are allowed by default. `127.0.0.1` and `localhost` are different origins to a browser.

## Continuous integration

`.github/workflows/ci.yml` runs on pushes and pull requests to `main`:

1. **Frontend:** Node 20, `npm install --legacy-peer-deps`, `tsc --noEmit`, `npm run build`.
2. **Backend:** PostgreSQL 16, install `requirements.txt`, run migrations, run the no-database tests, then the full suite.

## Paystack webhooks

Two things confirm a payment, and both ask Paystack's verify API before marking anything paid:

1. **Return page.** After checkout Paystack redirects the donor to `PAYSTACK_CALLBACK_URL`, and the page calls `GET /payments/verify/{reference}`. This works on localhost with no tunnel.
2. **Webhook.** Paystack posts `charge.success` to `POST /paystack/webhook`, which catches donors who closed the tab before returning. Paystack must reach it, so production needs the URL set in the dashboard and local testing needs a tunnel.

Production: set the **Live** webhook URL to `https://<api-host>/api/v1/paystack/webhook`.

Local testing with a tunnel:

```bash
cloudflared tunnel --url http://localhost:8000      # copy the https://<random>.trycloudflare.com URL
```

In the Paystack dashboard, **Test mode** → Settings → API Keys & Webhooks → **Test Webhook URL**: `https://<random>.trycloudflare.com/api/v1/paystack/webhook`.

- No `.env` change or restart is needed; signatures are checked with `PAYSTACK_SECRET_KEY`. Bad or missing signatures get `401`.
- Quick tunnels get a new URL each time cloudflared restarts, so paste the new one each time.
- To confirm: make a test donation with a Paystack test card and look for `Paystack webhook: reference=... outcome=paid` in the log. A second delivery logs `duplicate` and changes nothing.
- A tunnel exposes your local backend to the internet while it runs. Stop it afterwards, and never point the Live webhook at a laptop tunnel.

## Post-deploy smoke test

1. `GET /health` returns `{"ok": true, "db": "connected", ...}` and `GET /ready` returns `{"ready": true}`.
2. `GET /stats/impact` and `GET /partners/public` return JSON.
3. `GET /metrics` shows `mtc_outbox_queue_depth` with `dead_letter` at 0.
4. Open the frontend; impact numbers appear (this proves CORS and `VITE_API_URL`).
5. A full swap round trip: token, reserve, PIN, collect.
6. A staff login succeeds, and you can enrol MFA.
7. The worker log shows cycles completing; `job_runs` has a recent `security_housekeeping` success.

## Operational gotchas

- **Windows port 8000 stuck in LISTEN:** stop Uvicorn with Ctrl+C. `Stop-Process` can leave the port bound for hours; a reboot is the reliable fix. The integration test uses port 8010 for this reason.
- **Stale bytecode:** if source changes seem ignored, delete `__pycache__` under `backend/src` and restart.
- **`/health` reports `version: 0.6.0`** while the OpenAPI schema reports `1.0.0`; the strings in `main.py` have not been updated together.
- **Docker Compose:** the worker waits for the API healthcheck, so first startup can take a short while.

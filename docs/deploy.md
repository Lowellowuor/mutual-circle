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
| `DATABASE_URL_BACKUP` | backups only | Read only by `scripts/backup.sh`, never by the app. A separate role with `BYPASSRLS`; see [Backups](#backups). Keep it on the machine that makes the backups. |
| `JWT_SECRET` | prod | Signs staff session JWTs |
| `LEDGER_HMAC_KEY` | prod | Keys the ledger hash chain. Never change after launch without a migration plan. |
| `TOKEN_HMAC_KEY_CURRENT` | prod | Derives requester tokens. Do not change after launch (see [auth.md](./auth.md#key-rotation)). |
| `TOKEN_HMAC_KEY_PREVIOUS` | | Leave empty. Only the SMS and USSD menus check it, so it does not make rotation safe (see [auth.md](./auth.md#key-rotation)) |
| `PARTNER_HMAC_KEY` | prod | Legacy signed partner keys |
| `CHUI_WEBHOOK_SECRET` | prod | Compared with the `X-Webhook-Secret` header |
| `METRICS_TOKEN` | prod | Bearer token for `GET /metrics` |
| `SENTRY_DSN` | | Sends API and worker errors to Sentry, including messages the worker gives up on; empty means off. The worker reports the same job failing with the same error once an hour at most. Set it on both processes. Request bodies, headers, query strings, phone numbers, codes and tokens are never sent. If Sentry cannot start, the process still runs and logs a warning |
| `PAYSTACK_SECRET_KEY` | prod | `sk_test_...` locally, `sk_live_...` in production; also verifies webhook signatures |
| `PAYSTACK_WEBHOOK_SECRET` | | Optional override for webhook signature checks; empty means `PAYSTACK_SECRET_KEY` |
| `AT_API_KEY` | prod | Africa's Talking |
| `AT_WEBHOOK_SECRET` | prod | Africa's Talking must send it to `/sms` and `/ussd` as the `X-Webhook-Token` header or `?token=`. Once set, calls without it get `401` in every environment. |
| `AT_ALLOWED_IPS` | | Optional comma-separated IPs or CIDR ranges allowed to call `/sms` and `/ussd` |
| `OTP_REQUIRED` | | Default `false`; SMS verification before issuing tokens is always on in production |
| `MESSAGING_ENCRYPTION_KEY` | yes in practice | Encrypts stored phone numbers (Fernet). Not in the startup check, but `POST /tokens` and SMS fail without it. |
| `STAFF_ENROL_ID`, `STAFF_FULF_ID`, `STAFF_AUDIT_ID` | prod, staging | Staff login IDs |
| `STAFF_ENROL_PIN_HASH`, `STAFF_FULF_PIN_HASH`, `STAFF_AUDIT_PIN_HASH` | prod, staging | bcrypt hashes: `python -c "import bcrypt; print(bcrypt.hashpw(b'PIN', bcrypt.gensalt()).decode())"` |
| `PAYSTACK_CURRENCY` | | Default `KES`; must be a currency your account can charge |
| `PAYSTACK_CALLBACK_URL` | | Default `http://localhost:3000/mutual-circle/donor/payment-return`; production: your deployed return page |
| `AT_ENVIRONMENT`, `AT_USERNAME`, `AT_SENDER_ID` | | Default `sandbox`; set `production` and your credentials live |
| `EVIDENCE_STORAGE_DIR`, `EVIDENCE_MAX_SIZE_MB`, `EVIDENCE_RETENTION_DAYS` | | Defaults `uploads/evidence`, `5`, `30` |
| `LOG_LEVEL`, `DB_COMMAND_TIMEOUT` | | Defaults `info`, `10` seconds |
| `LEDGER_ANCHOR_HMAC_KEY`, `LEDGER_ANCHOR_REPO_DIR`, `LEDGER_ANCHOR_REPO_URL` | anchoring only | Read by the publisher script from the process environment; see [ledger-anchoring.md](./ledger-anchoring.md) |

**Production fail-fast.** With `ENVIRONMENT=production` the app refuses to start unless `JWT_SECRET`, `LEDGER_HMAC_KEY`, `TOKEN_HMAC_KEY_CURRENT`, `PARTNER_HMAC_KEY`, `CHUI_WEBHOOK_SECRET`, `PAYSTACK_SECRET_KEY`, `AT_API_KEY`, `AT_WEBHOOK_SECRET` and `METRICS_TOKEN` are each at least 32 characters. In `staging` and `production`, missing staff IDs or PIN hashes also stop startup. Run `python backend/scripts/preflight_check.py` before every cutover.

## Database roles

Connect the app and run migrations as a normal role that owns the database. It must **not** be a superuser and must not have `BYPASSRLS`: both skip row-level security. `CREATEROLE` is not needed.

```sql
-- as an admin
CREATE ROLE mtc_app LOGIN PASSWORD '<generate-one>' NOSUPERUSER NOCREATEROLE NOBYPASSRLS;
CREATE DATABASE mtc_main OWNER mtc_app;
```

Check what you are connected as. Both columns must be `f`:

```sql
SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user;
```

**Optional role `mtc_rls_scoped`.** Queries made for a signed-in requester or donor switch to this non-login role, which has privileges on the row-secured tables only. Migration 032 creates it when the app role has `CREATEROLE`. Otherwise the migration prints a notice and continues, and requester isolation is still enforced on the app role by `FORCE ROW LEVEL SECURITY`. To have the extra layer on a server without `CREATEROLE`, an admin pre-creates the role **before** `alembic upgrade head`:

```sql
CREATE ROLE mtc_rls_scoped NOLOGIN;
GRANT mtc_rls_scoped TO mtc_app;
```

If the migrations have already run, also grant the table privileges that the migrations skipped, as the table owner:

```sql
GRANT SELECT, INSERT, UPDATE, DELETE
  ON requests, notifications, vouchers, staff_sessions, partner_keys,
     requester_profiles, donor_monthly_plans, donor_notifications TO mtc_rls_scoped;
GRANT SELECT, INSERT ON request_status_history, pickup_pins TO mtc_rls_scoped;
```

The role is optional only for a normal app role. If your provider gives you a login that has `BYPASSRLS` and you cannot change it, `mtc_rls_scoped` is what makes isolation work, so make sure it exists.

## Backups

`backend/scripts/backup.sh` writes a compressed `pg_dump` and checks that it can be read back. It uses `DATABASE_URL_BACKUP` only. The app's own user cannot make a full backup: row-level security is forced on it, so the script refuses that user, and any role without `BYPASSRLS`.

**1. Create the backup role** once, as a database admin. It can read everything and change nothing:

```sql
CREATE ROLE mtc_backup LOGIN PASSWORD '<generate-one>' BYPASSRLS NOSUPERUSER;
GRANT pg_read_all_data TO mtc_backup;
```

If your provider does not let you create a `BYPASSRLS` role, use its admin role here. Never give this role to the app.

**2. Run it** on a machine that is not the app server, with `psql` and `pg_dump` at least as new as the server:

```bash
export DATABASE_URL_BACKUP='postgresql://mtc_backup:<password>@<direct-host>/mtc_main?sslmode=require'
backend/scripts/backup.sh /var/backups/mutual-circle
```

Use the direct host, not a connection pooler (on Neon, the host without `-pooler`).

| Setting | Meaning |
| :--- | :--- |
| `BACKUP_DIR` | Where dumps go when no directory is given. Default `backend/backups`, which git and Docker ignore. |
| `BACKUP_KEEP_DAYS` | Deletes this script's own dumps older than this many days. Unset keeps everything. |

**3. Schedule it.** Put the variables in a file that only the backup user can read (`chmod 600`), then in cron:

```cron
15 2 * * * . /etc/mutual-circle/backup.env && /srv/mutual-circle/backend/scripts/backup.sh >> /var/log/mtc-backup.log 2>&1
```

The file must `export` the variables. The script exits non-zero when anything fails, so alert on that.

**4. Protect the files.** Dumps hold encrypted phone numbers and request details. Files are created readable by their owner only. Encrypt any copy that leaves the machine, and store `MESSAGING_ENCRYPTION_KEY` somewhere else: phone numbers cannot be read without it. Someone who deletes their account is still in older dumps, so keep dumps no longer than your privacy notice allows, and repeat recent erasures after a restore.

**5. Test a restore** regularly, into an empty scratch database:

```bash
createdb mtc_restore_test
pg_restore --no-owner --exit-on-error -d mtc_restore_test mtc-<date>.dump
```

Then follow [runbooks.md](./runbooks.md#10-backup-and-restore).

## Backend targets

All targets run the same image and the same start command: `alembic upgrade head`, then Uvicorn. **Always run the worker as well as the API**, or SMS, housekeeping, monthly gifts and the release of uncollected bundles will not run.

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
2. **Backend:** PostgreSQL 16, install `requirements.txt`, then connect as a `NOSUPERUSER NOCREATEROLE` app role, as in production, so row-level security is really tested. Migrations run once without `mtc_rls_scoped` (up, down to 031, up) and once with the role pre-created; then the no-database tests and the full suite.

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
- **Docker Compose** starts Postgres, then the one-off `migrate` service, then the API and the worker once migrations have finished, so first startup can take a short while.

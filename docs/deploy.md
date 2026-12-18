# Deployment

Backend: a stateless FastAPI service (Docker image) plus an outbox worker, on any container host. Database: PostgreSQL (Neon supported). Frontend and staff console: two separate static Vite builds. See also [`../DEPLOYMENT.md`](../DEPLOYMENT.md) for the one-time first-deploy business setup, and [database.md](./database.md) for migrations.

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

# Staff console (fourth terminal), needs Node.js 22.22+
cd console
npm ci
npm run dev                            # http://localhost:5180
```

Open the console at `http://localhost:5180`, not `127.0.0.1`: its cookie is same-site only. Create the first admin as described in [Staff accounts](#staff-accounts).

The `/mutual-circle/` suffix is intentional (the `base` setting in `frontend/vite.config.ts`).

**Full stack in Docker:** `docker compose up --build` starts Postgres (`:5432`), the API (`:8000`) and the worker. Compose overrides `DATABASE_URL_MAIN` to its own Postgres and reads the rest from `backend/.env`.

**Tests.** `cd backend && pytest -q` needs a live Postgres, migrations applied, and the dummy environment from `.github/workflows/ci.yml`.

**End-to-end check.** `scripts/integration-test.sh` (Linux, macOS) or `scripts/integration-test.ps1` (Windows) starts a private Postgres and backend on free ports, walks through donor and requester sign-in, two-person approval, vouchers, bundles and pledges over HTTP, then deletes everything. It never touches your dev database, sends no SMS and can run beside your dev server. It needs the backend's `.venv` and the Postgres server programs; set `PG_BIN` if they are not found. Exit code: `0` passed, `1` a check failed, `2` it could not start. Both scripts run the same steps, in `scripts/integration_test.py`.

## Environment variables (backend)

Defaults live in `backend/src/mtc/config.py`. Generate each secret independently:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

| Variable | Required | Notes |
| :--- | :--- | :--- |
| `ENVIRONMENT` | | `development` (default), `staging`, `production` |
| `DATABASE_URL_MAIN` | yes | `postgresql://user:pass@host/db`; add `?sslmode=require` for Neon or any remote host |
| `JWT_SECRET` | prod | Signs legacy staff JWTs, and encrypts evidence photos if `MESSAGING_ENCRYPTION_KEY` is empty |
| `LEDGER_HMAC_KEY` | prod | Keys the ledger hash chain. Never change after launch without a migration plan. |
| `TOKEN_HMAC_KEY_CURRENT` | prod | Derives requester tokens. Do not change after launch (see [auth.md](./auth.md#key-rotation)). |
| `TOKEN_HMAC_KEY_PREVIOUS` | | Leave empty. Only the SMS and USSD menus check it, so it does not make rotation safe (see [auth.md](./auth.md#key-rotation)) |
| `PARTNER_HMAC_KEY` | prod | Legacy signed partner keys |
| `CHUI_WEBHOOK_SECRET` | prod | Compared with the `X-Webhook-Secret` header |
| `METRICS_TOKEN` | prod | Bearer token for `GET /metrics` |
| `PAYSTACK_SECRET_KEY` | prod | `sk_test_...` locally, `sk_live_...` in production; also verifies webhook signatures |
| `PAYSTACK_WEBHOOK_SECRET` | | Optional override for webhook signature checks; empty means `PAYSTACK_SECRET_KEY` |
| `AT_API_KEY` | prod | Africa's Talking |
| `AT_WEBHOOK_SECRET` | prod | Africa's Talking must send it to `/sms` and `/ussd` as the `X-Webhook-Token` header or `?token=`. Once set, calls without it get `401` in every environment. |
| `AT_ALLOWED_IPS` | | Optional comma-separated IPs or CIDR ranges allowed to call `/sms` and `/ussd` |
| `TRUSTED_PROXIES` | behind a proxy | Your own proxies, as comma-separated IPs or CIDR ranges. Default empty: `X-Forwarded-For` is ignored. See [Visitor IP addresses](#visitor-ip-addresses). |
| `OTP_REQUIRED` | | Default `false`; SMS verification before issuing tokens is always on in production |
| `MESSAGING_ENCRYPTION_KEY` | yes in practice | Encrypts stored phone numbers (Fernet). Not in the startup check, but `POST /tokens` and SMS fail without it. |
| `CONSOLE_ORIGIN` | prod, staging | Exact origin of the staff console, such as `https://console.example.org`; commas separate several. Staff routes answer no other browser origin. Must be `https` outside development. |
| `PAYOUT_SECOND_APPROVER_THRESHOLD_PENCE` | | Default `500000` (KES 5,000). Payouts above it need a finance or admin approver. |
| `STAFF_ENROL_ID`, `STAFF_FULF_ID`, `STAFF_AUDIT_ID` | dev only | Legacy shared login IDs. Ignored outside development and test. |
| `STAFF_ENROL_PIN_HASH`, `STAFF_FULF_PIN_HASH`, `STAFF_AUDIT_PIN_HASH` | dev only | bcrypt hashes: `python -c "import bcrypt; print(bcrypt.hashpw(b'PIN', bcrypt.gensalt()).decode())"` |
| `PAYSTACK_CURRENCY` | | Default `KES`; must be a currency your account can charge |
| `PAYSTACK_CALLBACK_URL` | | Default `http://localhost:3000/mutual-circle/donor/payment-return`; production: your deployed return page |
| `AT_ENVIRONMENT`, `AT_USERNAME`, `AT_SENDER_ID` | | Default `sandbox`; set `production` and your credentials live |
| `EVIDENCE_STORAGE_DIR`, `EVIDENCE_MAX_SIZE_MB`, `EVIDENCE_RETENTION_DAYS` | | Defaults `uploads/evidence`, `5`, `30` |
| `LOG_LEVEL`, `DB_COMMAND_TIMEOUT` | | Defaults `info`, `10` seconds |
| `LEDGER_ANCHOR_HMAC_KEY`, `LEDGER_ANCHOR_REPO_DIR`, `LEDGER_ANCHOR_REPO_URL` | anchoring only | Read by the publisher script from the process environment; see [ledger-anchoring.md](./ledger-anchoring.md) |

**Production fail-fast.** With `ENVIRONMENT=production` the app refuses to start unless `JWT_SECRET`, `LEDGER_HMAC_KEY`, `TOKEN_HMAC_KEY_CURRENT`, `PARTNER_HMAC_KEY`, `CHUI_WEBHOOK_SECRET`, `PAYSTACK_SECRET_KEY`, `AT_API_KEY`, `AT_WEBHOOK_SECRET` and `METRICS_TOKEN` are each at least 32 characters. In `staging` and `production`, a missing or non-`https` `CONSOLE_ORIGIN` also stops startup. Run `python backend/scripts/preflight_check.py` before every cutover.

## Visitor IP addresses

The limits on sign-in codes, payments and vouchers, the staff sign-in lockout and `AT_ALLOWED_IPS` all need the visitor's real address. Anyone can send an `X-Forwarded-For` header, so the app believes it only from proxies you name.

- **`TRUSTED_PROXIES` empty (default):** forwarding headers are ignored and the address that connected is used. Right when nothing sits in front of the app.
- **Set:** when the connecting address is in the list, the app reads `X-Forwarded-For` from the right and takes the first address that is not in the list. `X-Real-IP`, `Forwarded` and similar headers are never read.

**Behind any proxy or hosting platform you must set it.** Otherwise all visitors look like one address and share one limit: after 20 sign-in codes in a day, nobody gets another. A missing proxy makes limits too strict. It never lets anyone avoid them.

### Finding the right value

Works on any host:

1. Sign in to the staff console and open **My account**. It shows the address the app saw for this session.
2. If that is your own public address, you are done.
3. If not, it is a proxy. Add it, or the range it belongs to, to `TRUSTED_PROXIES`, restart, then sign out and in again. Repeat until it shows your own.
4. Check that faking fails. Send one request with a made-up address, then look for it in the database. There must be no rows:

```bash
curl -H 'X-Forwarded-For: 1.2.3.4' -H 'Content-Type: application/json' \
  -d '{"phone": "+254700000000", "code": "000000"}' https://api.example.org/tokens/otp/verify
```

```sql
SELECT * FROM rate_counters WHERE token_hash LIKE 'IP:1.2.3.4:%';
```

Trust only ranges that outsiders cannot connect from. `0.0.0.0/0` and `*` are refused at startup.

| Host | What to set |
| :--- | :--- |
| **Fly.io** | Two parts. The private address Fly's proxy connects from, found as above. And **your app's own public IPs** (`fly ips list`), because Fly adds one at the right-hand end of the header. Update it if those IPs change. |
| **Render** | Render publishes no fixed proxy ranges that we could find, and its traffic passes through Cloudflare. Find the connecting address as above, and expect to add [Cloudflare's ranges](https://www.cloudflare.com/ips/) too. |
| **Railway** | Railway does not publish or promise a range. Containers have seen `100.64.0.0/10`, sometimes with a Railway CDN address in the header as well. Find both as above and check again after platform changes. Do not give this service a TCP proxy. |
| **Cloudflare in front** | [Cloudflare's IPv4 and IPv6 ranges](https://www.cloudflare.com/ips/), which change now and then, plus whatever your host itself needs. Let only Cloudflare reach your server, or visitors can go around it. |
| **Your own nginx** | The address nginx connects from: `127.0.0.1` on the same machine, or its private IP. If Cloudflare is in front of nginx, add Cloudflare's ranges as well. |

For nginx, connect over TCP, not a Unix socket, and pass the header on:

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

**Start Uvicorn with `--no-proxy-headers`.** By default Uvicorn reads `X-Forwarded-For` itself when the connection is local, before the app can decide. The Docker image and the `Procfile` already switch this off. Do not set `FORWARDED_ALLOW_IPS` on the host.

In `staging` and `production` the app logs a warning at startup while `TRUSTED_PROXIES` is empty, and once when it ignores the header from an address you may have forgotten.

Sources: [Fly.io request headers](https://fly.io/docs/networking/request-headers/), [Railway staff on proxy ranges](https://station.railway.com/questions/fastapi-uvicorn-trusted-proxy-configura-9c06fa12), [Cloudflare IP ranges](https://www.cloudflare.com/ips/). Checked December 2026.

## Staff accounts

**First admin.** Run once on the server, with the app's environment and after `alembic upgrade head`. No web route can do this, and it refuses when an admin already exists.

```bash
cd backend
PYTHONPATH=src python -m mtc.cli create-admin --name "Full Name" --email you@example.org
```

It asks for a password, shows an authenticator setup key once, and asks for a code to confirm. Then it prints 10 recovery codes, also once: store them away from the phone. Sign in to the console and invite everyone else from **Staff**.

**Create a second admin straight away.** Nobody can reset their own authenticator, so a lone admin who loses their phone and their recovery codes needs database access (see [runbooks.md](./runbooks.md#4-staff-device-loss-totp)).

### Moving from shared logins

Earlier versions had one shared ID and PIN per role in `STAFF_*` variables. Outside development and test these are now refused, so plan the switch:

1. Give the console its address and set `CONSOLE_ORIGIN`.
2. Deploy the backend. Migrations 046 to 050 add `staff_accounts`, `staff_invites` and `staff_recovery_codes`. **Shared logins stop working at this point.**
3. Run `create-admin`, sign in, and invite each person with their own role.
4. Delete the `STAFF_*` variables from the host.

The old audit entries keep the shared IDs (`FULF-08` and so on). New entries carry the person's account ID.

The old console in `frontend/` is gone. Its `/admin` page now tells staff that the console has moved, with a link to `VITE_CONSOLE_URL`.

### Payouts waiting during an upgrade

Migration 049 cancels every approval that has not been paid yet, because the old ones do not say who is paid. Fulfilment opens **Payouts** and asks again, this time choosing the recipient. Payments already made are not touched.

A bill sent in before account numbers were kept cannot be paid by paybill unless the institution has its own account number.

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

**Optional role `mtc_rls_scoped`.** Requester queries switch to this non-login role, which has privileges on the five RLS tables only. Migration 032 creates it when the app role has `CREATEROLE`. Otherwise the migration prints a notice and continues, and requester isolation is still enforced on the app role by `FORCE ROW LEVEL SECURITY`. To have the extra layer on a server without `CREATEROLE`, an admin pre-creates the role **before** `alembic upgrade head`:

```sql
CREATE ROLE mtc_rls_scoped NOLOGIN;
GRANT mtc_rls_scoped TO mtc_app;
```

If the migrations have already run, also grant the table privileges that 032 skipped, as the table owner:

```sql
GRANT SELECT, INSERT, UPDATE, DELETE
  ON requests, notifications, vouchers, staff_sessions, partner_keys TO mtc_rls_scoped;
```

The role is optional only for a normal app role. If your provider gives you a login that has `BYPASSRLS` and you cannot change it, `mtc_rls_scoped` is what makes isolation work, so make sure it exists.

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

The frontend is a static build (`npm run build` in `frontend/`, output `frontend/dist`). Set these at build time; there is no runtime config: `VITE_API_URL`, `VITE_CONSOLE_URL` (the staff console's address) and, for production, `VITE_DEMO_MODE=false`. In demo mode requesters cannot sign in to a production backend. See [`../frontend/README.md`](../frontend/README.md).

- **GitHub Pages:** `VITE_API_URL=https://<api-host> VITE_CONSOLE_URL=https://<console-host> VITE_DEMO_MODE=false npm run deploy` in `frontend/`. It builds, copies `index.html` to `404.html` (SPA fallback), and publishes with `gh-pages`. There is no GitHub Actions workflow for the frontend deploy; the repository's workflows are `ci.yml` (lint, build, tests) and `anchor.yml` (hourly ledger anchor).
- **Vercel:** `vercel.json` builds with `npm run build` and rewrites `/api/*` to the function and everything else to `index.html`.
- **Other static hosts:** serve `dist/` with a fallback to `index.html` (nginx: `try_files $uri $uri/ /index.html;`; Netlify and similar: rewrite all paths).

The backend must allow the frontend origin in CORS (`backend/src/mtc/main.py`). `localhost`/`127.0.0.1` on ports 3000 and 5173 and `https://lowellowuor.github.io` are allowed by default. `127.0.0.1` and `localhost` are different origins to a browser.

## Staff console

A separate static build (`npm ci && npm run build` in `console/`, output `console/dist`). See [`../console/README.md`](../console/README.md).

- **Address.** The console and API must share a registrable domain, such as `https://console.example.org` and `https://api.example.org`. The session cookie is `SameSite=Strict`, so a console on your domain with an API on `*.fly.dev` cannot sign in.
- **Build.** Set `VITE_API_BASE_URL=https://api.example.org` at build time. It is also written into the page's content security policy, so rebuild if it changes.
- **Backend.** Set `CONSOLE_ORIGIN=https://console.example.org`.
- **Serve** `dist/` at the root of the subdomain, with every unknown path falling back to `index.html`.
- **Headers** to add at the host, because a page cannot set them itself:

```
Strict-Transport-Security: max-age=31536000
Content-Security-Policy: frame-ancestors 'none'
X-Content-Type-Options: nosniff
Referrer-Policy: no-referrer
Cache-Control: no-store            (index.html only; files in /assets can be cached for a year)
```

## Continuous integration

`.github/workflows/ci.yml` runs on pushes and pull requests to `main`:

1. **Frontend:** Node 20, `npm install --legacy-peer-deps`, `tsc --noEmit`, `npm run build`.
2. **Console:** Node 24, `npm ci`, lint, type-check, tests, `npm run build`.
3. **Backend:** PostgreSQL 16, install `requirements.txt`, then connect as a `NOSUPERUSER NOCREATEROLE` app role, as in production, so row-level security is really tested. Migrations run once without `mtc_rls_scoped` (up, down to 031, up) and once with the role pre-created; then the no-database tests and the full suite.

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
6. An admin signs in to the console, invites someone, and the link opens. `POST /staff/login` returns `403`.
7. The worker log shows cycles completing; `job_runs` has a recent `security_housekeeping` success.

## Operational gotchas

- **Windows port 8000 stuck in LISTEN:** stop Uvicorn with Ctrl+C. `Stop-Process` can leave the port bound for hours; a reboot is the reliable fix. The integration test uses port 8010 for this reason.
- **Stale bytecode:** if source changes seem ignored, delete `__pycache__` under `backend/src` and restart.
- **`/health` reports `version: 0.6.0`** while the OpenAPI schema reports `1.0.0`; the strings in `main.py` have not been updated together.
- **Docker Compose:** the worker waits for the API healthcheck, so first startup can take a short while.

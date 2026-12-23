# Mutual Circle: how to run everything

Parts: `backend/` (FastAPI), `console/` (staff admin, React/Vite), `mobile/` (Flutter, run in Chrome for dev), Postgres (Docker), Cloudflare tunnel (public URL for SMS, USSD and Paystack callbacks).

## Requirements
- Windows with PowerShell, Docker Desktop, Python 3.11, Node 20+, Flutter, cloudflared
- Backend venv: `backend\.venv` with `pip install -r requirements.txt`
- Console: `cd console; npm install`
- Mobile: `cd mobile; flutter pub get`

## One command (dev)
```powershell
.\start-dev.ps1                 # Docker, Postgres, backend, console, mobile web app
.\start-dev.ps1 -Tunnel         # plus a quick tunnel (URL changes every run)
.\start-dev.ps1 -ResetLimits    # also clears OTP rate limits
```
Check: `Invoke-RestMethod http://localhost:8000/health` must show `db: connected`.

## Ports
| Part | URL |
|---|---|
| Backend | http://localhost:8000 |
| Console | http://localhost:5180 (must equal `CONSOLE_ORIGIN`) |
| Mobile web | http://localhost:5000 |
| Postgres | 127.0.0.1:5433 (db `mtc_main`) |

## Manual start
1. Docker Desktop, then `docker start mutual-circle-postgres-1` (first time: `$env:POSTGRES_PORT="5433"; docker compose up -d postgres`).
2. Migrations: `cd backend; $env:PYTHONPATH="src"; alembic upgrade head`
3. Backend: `uvicorn mtc.main:app --host 127.0.0.1 --port 8000`
4. Console: `cd console; npm run dev`
5. Mobile: `cd mobile; flutter run -d chrome --web-port 5000 --dart-define=USE_MOCK=false --dart-define=API_BASE_URL=http://localhost:8000`

## Configuration (`backend/.env`, never commit)
Copy `backend/.env.example`. Key settings: `DATABASE_URL_MAIN`, `CONSOLE_ORIGIN`, `PAYSTACK_*`, `AT_*`, `TWILIO_*`.
After editing `.env`, restart uvicorn.

Gotcha: a leftover shell variable `DATABASE_URL_MAIN` overrides `.env`. Run `Remove-Item Env:DATABASE_URL_MAIN`.

## First admin
```powershell
cd backend; $env:PYTHONPATH="src"
python -m mtc.cli create-admin --name "Name" --email "you@example.com" --phone "+2547XXXXXXXX"
```
Add the printed setup key to an authenticator app, enter the code, and store the recovery codes safely.

## Staff accounts
- Invite from Console > Staff (one role per person).
- Roles `enrolment`, `fulfilment`, `audit`, `finance` may activate with a texted code ("Text me a code instead").
- `admin` must use an authenticator app.
- Sign-in: phone or email + password + SMS code (or authenticator / recovery code).
- Staff session cookie is `__Host-`, `Secure`, `SameSite=strict`: use HTTPS in production, console and API under one registrable domain.

## Africa's Talking
Sandbox: launch the phone number in the simulator to see messages; messages also appear under SMS > Outbox.
Callbacks (replace `<api>` with the public API host):
- USSD channel: `https://<api>/ussd`
- SMS incoming (shortcode): `https://<api>/sms`
- Delivery reports: `https://<api>/webhooks/sms-delivery`
Save, then reload the page to confirm each one stuck.

## Paystack
- `PAYSTACK_CALLBACK_URL` = `<mobile web origin>/payment-return.html`
- Webhook: `https://<api>/paystack/webhook`
- Use test keys and test cards in dev.

## Cloudflare tunnel (public URL)
Quick (dev, URL changes each run): `cloudflared tunnel --protocol http2 --url http://127.0.0.1:8000`
Named (stable): see `cloudflared/config.example.yml`. Credentials stay in `%USERPROFILE%\.cloudflared`, never in git.
Update every callback above if the hostname changes.

## Mobile
Dev: Chrome as above. Web photo upload uses `Image.network` and bytes upload. For store builds set `API_BASE_URL` to the production API and use a real HTTPS or deep-link payment return.

## Troubleshooting
| Symptom | Fix |
|---|---|
| Docker pipe not found | Docker Desktop is still starting; wait for `docker info` |
| `db: error` / WinError 1225 | Postgres not healthy, or stale `DATABASE_URL_MAIN` variable |
| Port 8000 in use | Stop the old uvicorn (`Get-NetTCPConnection -LocalPort 8000`) |
| 429 on code requests | `DELETE FROM phone_code_limits; DELETE FROM rate_counters;` |
| Origin not allowed (403) | `CONSOLE_ORIGIN` must match the console origin exactly |
| AT "network problem" | Callback URL stale after a tunnel restart |
| Console pages empty | Restart `npm run dev` (Vite proxies /console /admin /fulfilment /audit /enrolment /staff) |

## Going to production
Set `ENVIRONMENT=production`, real secrets (`PARTNER_HMAC_KEY`, `AT_WEBHOOK_SECRET`, `CHUI_WEBHOOK_SECRET`, `METRICS_TOKEN`), live AT/Paystack/Twilio keys, managed Postgres with backups, HTTPS hostnames, then create a fresh admin on the production database. Never copy dev accounts.

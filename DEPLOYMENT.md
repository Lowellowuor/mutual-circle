# Production Deployment

This document describes what a human admin must do after a fresh
production deploy. Everything here is manual — there is no seed script.

## What migrations handle (automatic)

`alembic upgrade head` creates the full schema: all tables, columns,
indexes, and constraints. After migrations, the application starts and
serves requests.

## What a human must configure (one-time, after first deploy)

### 1. Staff accounts (one per person)

Every staff member signs in to the staff console with their own account: email
or phone, password, and a 6-digit authenticator code. Nothing is shared.

1. **Set `CONSOLE_ORIGIN`** to the console's exact address, for example
   `https://console.example.org`. In staging and production the backend does
   not start without it.

2. **Create the first admin.** Run this once on the server, with the app's
   environment, after `alembic upgrade head`:

       cd backend
       PYTHONPATH=src python -m mtc.cli create-admin --name "Full Name" --email you@example.org

   It asks for a password, shows a setup key for your authenticator app, and
   asks for a code to check it works. Then it prints 10 recovery codes, once.
   Store them away from your phone: each one signs you in once if the phone is
   lost. The command refuses to run when an admin already exists.

3. **Add a second admin before anyone else.** Sign in to the console, open
   **Staff**, choose **Invite** and select admin. Send the link privately. It
   works once, for 48 hours. You need two because an admin cannot reset their
   own authenticator.

4. **Invite everyone else** the same way, each with one role: enrolment,
   fulfilment, audit or finance. Payouts need two people, and large ones need
   finance or an admin as the second. The second person approves the recipient
   and the amount, and changing either cancels the approval.

The old shared logins (`STAFF_ENROL_*`, `STAFF_FULF_*`, `STAFF_AUDIT_*`) are
refused outside development and test. If they are still set on the host,
delete them. More detail: [docs/deploy.md](docs/deploy.md#staff-accounts).

### 2. Visitor IP addresses

Set `TRUSTED_PROXIES` to the proxies in front of the backend. Nearly every host
has one. Left empty there, all visitors count as one and share the same limits,
so sign-in codes stop for everyone after 20 in a day. How to find the value for
your host:
[docs/deploy.md](docs/deploy.md#visitor-ip-addresses).

### 3. Public website (build settings)

Set these when building `frontend/`. They are fixed at build time:

    VITE_API_URL=https://api.example.org          # or /api on Vercel
    VITE_CONSOLE_URL=https://console.example.org  # /admin points staff here
    VITE_DEMO_MODE=false                          # text real sign-in codes

With demo mode left on, requesters cannot sign in to a production backend.

### 4. First partner (API, one-time)

Partners are real organisations. They are not seeded. Someone with the
enrolment role creates them. The console has no screen for this yet, so use the
API with that person's own sign-in:

    API=https://api.example.org/api/v1
    ORIGIN=https://console.example.org     # same as CONSOLE_ORIGIN
    read -rp 'Email: ' EMAIL; read -rsp 'Password: ' PASSWORD; echo; read -rp 'Code: ' CODE

    CSRF=$(EMAIL="$EMAIL" PASSWORD="$PASSWORD" CODE="$CODE" python3 -c '
    import json, os
    print(json.dumps({"identifier": os.environ["EMAIL"],
                      "password": os.environ["PASSWORD"],
                      "totp_code": os.environ["CODE"]}))' |
      curl -sS -c cookies.txt -H "Origin: $ORIGIN" -H 'Content-Type: application/json' \
        --data-binary @- "$API/console/auth/login" |
      python3 -c 'import json, sys; print(json.load(sys.stdin)["csrf_token"])')

    curl -sS -b cookies.txt -H "Origin: $ORIGIN" -H "X-CSRF-Token: $CSRF" \
      -H 'Content-Type: application/json' \
      -d '{"partner_id": "PARTNER-ID", "name": "Actual Partner Name", "type": "retail"}' \
      "$API/admin/partners"
    rm cookies.txt

`type` is `retail`, `locker` or `institution`. The reply holds `key_id` and
`secret_material`, which the partner uses to sign requests. The secret is shown
once. Share it through a secure channel and never commit it to git.

### 5. Initial depot inventory (SQL)

Depot stock is real inventory. Set initial values from the actual supplier
delivery. `depot_state` holds one row with the depot totals; `locker_stock` has
one row for each bundle type at each locker:

    INSERT INTO depot_state
        (received_units, quality_checked_units, packed_bundles, loaded_locker_units)
    VALUES (0, 0, 0, 0);

    INSERT INTO locker_stock (location, bundle_type, available, capacity)
    VALUES ('Actual Locker Location', 'family', 0, 40);

Start at 0 and increment as real inventory arrives. The depot tab shows
"no inventory configured" until these rows exist — that is the correct
empty state, not a bug.

## Verify the deploy

- `GET /health` returns 200 with `{"ok": true}` — DB reachable, app live.
- An admin signs in to the console, opens **Staff**, and sees a second active
  admin — proves staff accounts work.
- In the console, **My account** shows your own public IP address, not a
  proxy's — proves `TRUSTED_PROXIES` is right.
- On the public website, request a requester code and a donor code: both arrive
  by SMS.
- `POST /staff/login` returns 403 — the shared logins are off.
- Migrations at head: `alembic current` shows the latest revision.

## What we do NOT do

- No demo partners — a fake partner in production appears in partner
  lists and reconciliation reports, contaminating financial records.
- No seeded inventory — fake stock numbers produce phantom orders.
- No seeded donor profiles — fake donor recognition data contaminates
  the leaderboard.
- No seed_baseline.py — migrations handle schema. Humans handle
  business data.

## Testing fresh deploy

`pytest tests/test_fresh_deploy.py` asserts:

- Every live table is created by a migration (no orphans).
- Every expected table exists after migrations.
- Staff tables, including recovery codes, are locked down by row-level security.
- `verify_pin.py` uses bcrypt.

This runs in CI on every PR.

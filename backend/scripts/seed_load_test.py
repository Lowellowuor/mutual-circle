"""Seed load-test fixtures. Schema-adaptive. Idempotent."""
import argparse
import asyncio
import hashlib
import json
import secrets
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import asyncpg
import jwt as pyjwt

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from mtc.auth.donor import SESSION_DAYS, token_digest
from mtc.config import settings

STATE_FILE = BACKEND.parent / "load-test-state.json"

FULFILLMENT_ID = "LOADTEST-FULF"
ENROLMENT_ID = "LOADTEST-ENROL"
AUDIT_ID = "LOADTEST-AUDIT"
PARTNER_API_KEY = "loadtest-partner-key-32-chars-minimum-1"


async def _columns(conn, table):
    rows = await conn.fetch(
        """SELECT column_name FROM information_schema.columns
           WHERE table_schema = 'public' AND table_name = $1""",
        table,
    )
    return {r["column_name"] for r in rows}


async def _insert(conn, table, values, on_conflict=""):
    cols = await _columns(conn, table)
    if not cols:
        raise RuntimeError(f"Table {table!r} does not exist")
    usable = {k: v for k, v in values.items() if k in cols}
    if not usable:
        raise RuntimeError(f"No usable columns for {table!r}. Table has: {sorted(cols)}")
    fields = list(usable.keys())
    args = list(usable.values())
    placeholders = ",".join(f"${i+1}" for i in range(len(fields)))
    sql = f'INSERT INTO {table} ({",".join(fields)}) VALUES ({placeholders}) {on_conflict}'
    return await conn.execute(sql, *args)


async def _seed_staff(conn, staff_id, role):
    now = datetime.now(UTC)
    exp = now + timedelta(days=30)
    session_id = str(uuid.uuid4())
    payload = {
        "sub": staff_id, "staff_id": staff_id, "role": role,
        "sid": session_id, "session_id": session_id,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()), "exp": int(exp.timestamp()),
    }
    secret = settings.jwt_secret or "dev-secret-not-for-prod"
    token = pyjwt.encode(payload, secret, algorithm="HS256")

    await _insert(conn, "staff_sessions", {
        "id": session_id,
        "staff_id": staff_id,
        "role": role,
        "expires_at": exp,
        "created_at": now,
        "revoked_at": None,
        "mfa_verified": True,
    }, on_conflict="ON CONFLICT DO NOTHING")
    return token


async def _seed_partner(conn):
    import hmac as _hmac
    partner_id = "LOADTEST-RETAIL"
    secret = settings.partner_hmac_key or ""
    if secret:
        signed_key = PARTNER_API_KEY + "." + _hmac.new(
            secret.encode(), PARTNER_API_KEY.encode(), hashlib.sha256
        ).hexdigest()
    else:
        signed_key = PARTNER_API_KEY
    await _insert(conn, "partners", {
        "id": partner_id,
        "name": "LOADTEST-RETAIL",
        "type": "retail",
        "partner_type": "retail",
        "api_key": PARTNER_API_KEY,
        "active": True,
        "contact_email": "loadtest@example.test",
    }, on_conflict="ON CONFLICT DO NOTHING")
    return signed_key


async def _seed_paid(conn, i):
    # Deterministic UUID so re-running reuses the same row (idempotent)
    contrib_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"loadtest-donor-{i:03d}"))
    donor_hash = f"loadtest-donor-{i:03d}"
    reference = f"mc-don-LOADTEST{i:04d}"
    amount = 25000 + i * 100
    await _insert(conn, "donor_contributions", {
        "id": contrib_id,
        "donor_hash": donor_hash,
        "amount_pence": amount,
        "status": "paid",
    }, on_conflict="ON CONFLICT DO NOTHING")
    await _insert(conn, "paystack_payments", {
        "reference": reference,
        "target_table": "donor_contributions",
        "target_id": contrib_id,
        "donor_hash": donor_hash,
        "amount_pence": amount,
        "currency": "KES",
        "status": "paid",
        "paid_at": datetime.now(UTC),
        "paystack_transaction_id": 9000000000 + i,
        "channel": "card",
    }, on_conflict="ON CONFLICT DO NOTHING")
    # A signed-in donor, as if they had entered an SMS code.
    await _insert(conn, "donor_profiles", {
        "donor_hash": donor_hash,
        "phone_hash": donor_hash,
    }, on_conflict="ON CONFLICT DO NOTHING")
    session_token = secrets.token_urlsafe(48)
    await _insert(conn, "donor_sessions", {
        "donor_hash": donor_hash,
        "phone_hash": donor_hash,
        "token_hash": token_digest(session_token),
        "expires_at": datetime.now(UTC) + timedelta(days=SESSION_DAYS),
    })
    return {"reference": reference, "donor_session": session_token}


async def _seed_request(conn, i):
    request_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"loadtest-request-{i:03d}"))
    obj_hash = hashlib.sha256(f"loadtest-obj-{i}".encode()).hexdigest()
    await _insert(conn, "requests", {
        "id": request_id,
        "token_hash": f"loadtest-token-{i:03d}",
        "type": "pool",
        "category": "utility",
        "amount_pence": 50000 + i * 500,
        "tier": 2,
        "hashed_object_id": obj_hash,
        "status": "verified",
    }, on_conflict="ON CONFLICT DO NOTHING")
    return request_id


async def clean(conn):
    await conn.execute("DELETE FROM staff_sessions WHERE staff_id LIKE 'LOADTEST-%'")
    await conn.execute("DELETE FROM partners WHERE name = 'LOADTEST-RETAIL'")
    await conn.execute("DELETE FROM paystack_payments WHERE reference LIKE 'mc-don-LOADTEST%'")
    await conn.execute("DELETE FROM donor_sessions WHERE donor_hash LIKE 'loadtest-donor-%'")
    await conn.execute("DELETE FROM donor_profiles WHERE donor_hash LIKE 'loadtest-donor-%'")
    await conn.execute("DELETE FROM donor_contributions WHERE donor_hash LIKE 'loadtest-donor-%'")
    await conn.execute("DELETE FROM requests WHERE token_hash LIKE 'loadtest-token-%'")
    print("ok: cleaned load-test rows")


async def seed(conn, n_pay, n_req):
    print("Seeding staff sessions...")
    tokens = {
        "fulfilment": await _seed_staff(conn, FULFILLMENT_ID, "fulfilment"),
        "enrolment": await _seed_staff(conn, ENROLMENT_ID, "enrolment"),
        "audit": await _seed_staff(conn, AUDIT_ID, "audit"),
    }
    print("  ok: 3 staff sessions")

    print("Seeding partner...")
    partner_key = await _seed_partner(conn)
    print("  ok: partner row")

    print(f"Seeding {n_pay} paid payments...")
    payments = [await _seed_paid(conn, i) for i in range(n_pay)]
    print(f"  ok: {len(payments)}")

    print(f"Seeding {n_req} verified requests...")
    req_ids = [await _seed_request(conn, i) for i in range(n_req)]
    print(f"  ok: {len(req_ids)}")

    state = {
        "staff_tokens": tokens,
        "partner_key": partner_key,
        "payments": payments,
        "request_ids": req_ids,
    }
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(f"ok: wrote {STATE_FILE}")


async def main(args):
    url = settings.database_url_main
    if not url:
        print("ERROR: DATABASE_URL_MAIN not set"); return 1
    if "neon.tech" in url and not args.force_remote:
        print("REFUSING: DATABASE_URL_MAIN points to Neon. Use --force-remote to override."); return 1

    conn = await asyncpg.connect(url, statement_cache_size=0)
    try:
        if args.dry_run:
            print("DRY RUN - schema only")
            for t in ["staff_sessions", "partners", "donor_contributions", "paystack_payments", "requests"]:
                try:
                    cols = await _columns(conn, t)
                    print(f"  {t}: {sorted(cols)}")
                except Exception as e:
                    print(f"  {t}: ERROR {e}")
            return 0
        if args.clean:
            await clean(conn); return 0
        await seed(conn, args.n_pay, args.n_req)
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--clean", action="store_true")
    parser.add_argument("--force-remote", action="store_true")
    parser.add_argument("--n-pay", type=int, default=20)
    parser.add_argument("--n-req", type=int, default=20)
    sys.exit(asyncio.run(main(parser.parse_args())))
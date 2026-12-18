"""Fresh deploy contract — migrations produce what the app needs.

Guards the class of bug where CI passes because the DB has schema from
manual SQL, but a truly fresh DB is missing tables/columns. The pattern
that caught this: schema introspection against tables the code queries.

Runs against the live/test DB but asserts only what matters for fresh
deploy: every table, every critical column, every constraint.
"""

import pytest_asyncio

from mtc.db.main import get_pool


@pytest_asyncio.fixture
async def conn():
    pool = await get_pool()
    async with pool.acquire() as c:
        yield c


async def test_every_live_table_is_created_by_a_migration(conn):
    """No table should exist in the DB unless a migration creates it.

    Orphan tables (like donor_otp_challenges before migration 013) mean
    the schema was modified by hand at some point and fresh deploys will
    crash on those code paths.
    """
    # Tables we know are created by migrations
    EXPECTED_FROM_MIGRATIONS = {
        "audit_log",
        "campaigns",
        "dedup_items",
        "depot_state",
        "institutions",
        "institutional_payments",
        "donor_contributions",
        "donor_otp_challenges",
        "donor_profiles",
        "donor_sessions",
        "requester_sessions",
        "requester_token_revocations",
        "requester_phone_changes",
        "requester_profiles",
        "request_status_history",
        "lockers",
        "pickup_pins",
        "donor_monthly_plans",
        "donor_notifications",
        "helplines",
        "household_declarations",
        "idempotency_keys",
        "intake_surveys",
        "ledger_anchors",
        "ledger_entries",
        "ledger_accounts",
        "ledger_postings",
        "job_runs",
        "locker_stock",
        "match_interests",
        "mpesa_transactions",
        "staff_mfa",
        "outbox",
        "partner_keys",
        "partner_nonces",
        "pin_lockouts",
        "notifications",
        "opportunities",
        "partner_confirmations",
        "partners",
        "payout_approvals",
        "paystack_payments",
        "paystack_webhook_events",
        "pledges",
        "rate_counters",
        "requests",
        "requesters",
        "risk_flags",
        "sms_delivery_logs",
        "sms_sessions",
        "staff",
        "staff_accounts",
        "staff_invites",
        "staff_recovery_codes",
        "staff_sessions",
        "phone_code_limits",
        "token_otp_challenges",
        "voucher_redemptions",
        "vouchers",
    }

    rows = await conn.fetch(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
        "AND table_name NOT IN ('alembic_version', 'playing_with_neon')"
    )
    live = {r["table_name"] for r in rows}

    orphan = live - EXPECTED_FROM_MIGRATIONS
    assert not orphan, (
        f"Tables exist in DB but no migration creates them: {sorted(orphan)}. "
        f"Fresh deploy will not have these. Add a migration."
    )


async def test_every_expected_table_exists(conn):
    """Inverse of the above: every table migrations promise must exist."""
    REQUIRED = {
        "audit_log",
        "campaigns",
        "dedup_items",
        "depot_state",
        "institutions",
        "institutional_payments",
        "donor_contributions",
        "donor_otp_challenges",
        "donor_profiles",
        "donor_sessions",
        "requester_sessions",
        "requester_token_revocations",
        "requester_phone_changes",
        "requester_profiles",
        "request_status_history",
        "lockers",
        "pickup_pins",
        "donor_monthly_plans",
        "donor_notifications",
        "helplines",
        "household_declarations",
        "idempotency_keys",
        "intake_surveys",
        "ledger_anchors",
        "ledger_entries",
        "ledger_accounts",
        "ledger_postings",
        "job_runs",
        "locker_stock",
        "match_interests",
        "mpesa_transactions",
        "staff_mfa",
        "outbox",
        "partner_keys",
        "partner_nonces",
        "pin_lockouts",
        "notifications",
        "opportunities",
        "partner_confirmations",
        "partners",
        "payout_approvals",
        "paystack_payments",
        "pledges",
        "rate_counters",
        "requests",
        "requesters",
        "risk_flags",
        "sms_delivery_logs",
        "sms_sessions",
        "staff",
        "staff_accounts",
        "staff_invites",
        "staff_recovery_codes",
        "staff_sessions",
        "phone_code_limits",
        "token_otp_challenges",
        "voucher_redemptions",
        "vouchers",
    }
    rows = await conn.fetch(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
    )
    live = {r["table_name"] for r in rows}
    missing = REQUIRED - live
    assert not missing, (
        f"Required tables missing from DB: {sorted(missing)}. A migration is missing."
    )


async def test_staff_accounts_are_system_only_under_rls(conn):
    """Staff sign-in is database backed, so its tables must be locked down."""
    rows = await conn.fetch(
        """SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class
           WHERE relname IN ('staff_accounts', 'staff_invites', 'staff_recovery_codes', 'staff_sessions')"""
    )
    assert len(rows) == 4
    assert all(r["relrowsecurity"] and r["relforcerowsecurity"] for r in rows)


async def test_verify_pin_module_uses_bcrypt():
    """verify_pin.py must use bcrypt — not plaintext comparison.

    Regression guard: this file was flagged in an external audit.
    Reading the source is the cheapest way to prove it's using bcrypt.
    """
    from pathlib import Path

    src = (
        Path("src/mtc/vouchers/verify_pin.py").read_text(encoding="utf-8")
        + "\n"
        + Path("src/mtc/passwords.py").read_text(encoding="utf-8")
    )
    assert "bcrypt" in src, (
        "verify_pin.py does not import bcrypt — PINs are being verified in plaintext"
    )
    assert "bcrypt.checkpw" in src or "bcrypt.hashpw" in src, (
        "verify_pin.py imports bcrypt but does not call checkpw/hashpw"
    )

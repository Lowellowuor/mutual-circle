"""Individual staff accounts, invitations and cookie sessions for the console.

Each person has one account. A role set may hold at most one working role
(enrolment, fulfilment, audit, finance) plus, optionally, admin. That keeps the
people who pay apart from the people who verify, even on one account.

The older `staff` table (shared IDs with a PIN) is left in place for
development and test only; see docs/deploy.md.

Revision ID: 046_staff_accounts
Revises: 045_donor_web_sessions
"""

from collections.abc import Sequence

from alembic import op

revision: str = "046_staff_accounts"
down_revision: str | None = "045_donor_web_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SYSTEM_ONLY = (
    "COALESCE(NULLIF(current_setting('app.rls_mode', true), ''), 'system') = 'system'"
)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE staff_accounts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            display_name TEXT NOT NULL,
            email TEXT,
            phone TEXT,
            roles TEXT[] NOT NULL,
            status TEXT NOT NULL DEFAULT 'invited'
                CHECK (status IN ('invited', 'active', 'suspended', 'removed')),
            password_hash TEXT,
            password_changed_at TIMESTAMPTZ,
            totp_secret_encrypted TEXT,
            totp_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            totp_last_used_step BIGINT,
            created_by UUID REFERENCES staff_accounts(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            activated_at TIMESTAMPTZ,
            last_login_at TIMESTAMPTZ,
            CONSTRAINT staff_accounts_contact_check
                CHECK (email IS NOT NULL OR phone IS NOT NULL),
            CONSTRAINT staff_accounts_roles_check CHECK (
                cardinality(roles) >= 1
                AND roles <@ ARRAY['admin', 'enrolment', 'fulfilment', 'audit', 'finance']
                AND cardinality(array_remove(roles, 'admin')) <= 1
            ),
            CONSTRAINT staff_accounts_active_check CHECK (
                status <> 'active' OR password_hash IS NOT NULL
            )
        )
    """)
    # A removed person's address can be invited again as a new account.
    op.execute(
        "CREATE UNIQUE INDEX uq_staff_accounts_email "
        "ON staff_accounts (lower(email)) WHERE email IS NOT NULL AND status <> 'removed'"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_staff_accounts_phone "
        "ON staff_accounts (phone) WHERE phone IS NOT NULL AND status <> 'removed'"
    )

    op.execute("""
        CREATE TABLE staff_invites (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            account_id UUID NOT NULL REFERENCES staff_accounts(id) ON DELETE CASCADE,
            purpose TEXT NOT NULL DEFAULT 'invite'
                CHECK (purpose IN ('invite', 'totp_reset')),
            token_hash TEXT NOT NULL UNIQUE,
            created_by UUID REFERENCES staff_accounts(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL,
            started_at TIMESTAMPTZ,
            used_at TIMESTAMPTZ,
            cancelled_at TIMESTAMPTZ
        )
    """)
    # One live link per account: creating a new one kills the old one.
    op.execute(
        "CREATE UNIQUE INDEX uq_staff_invites_open ON staff_invites (account_id) "
        "WHERE used_at IS NULL AND cancelled_at IS NULL"
    )

    for table in ("staff_accounts", "staff_invites"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_system_only ON {table} FOR ALL "
            f"USING ({_SYSTEM_ONLY}) WITH CHECK ({_SYSTEM_ONLY})"
        )

    # Console sessions share staff_sessions (already under RLS) with the older
    # bearer sessions. Only a digest of the cookie value is stored.
    op.execute("""
        ALTER TABLE staff_sessions
            ADD COLUMN account_id UUID REFERENCES staff_accounts(id) ON DELETE CASCADE,
            ADD COLUMN token_hash TEXT,
            ADD COLUMN last_seen_at TIMESTAMPTZ,
            ADD COLUMN ip_address TEXT,
            ADD COLUMN user_agent TEXT
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_staff_sessions_token_hash "
        "ON staff_sessions (token_hash) WHERE token_hash IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX idx_staff_sessions_account "
        "ON staff_sessions (account_id) WHERE revoked_at IS NULL"
    )

    # How the money will move, and in which capacity the approver acted.
    op.execute("""
        ALTER TABLE payout_approvals
            ADD COLUMN method TEXT
                CHECK (method IN ('settlement', 'transfer', 'kplc_token', 'voucher')),
            ADD COLUMN approver_role TEXT
    """)


def downgrade() -> None:
    op.execute(
        "ALTER TABLE payout_approvals "
        "DROP COLUMN IF EXISTS approver_role, DROP COLUMN IF EXISTS method"
    )
    op.execute("DELETE FROM staff_sessions WHERE account_id IS NOT NULL")
    op.execute("DROP INDEX IF EXISTS idx_staff_sessions_account")
    op.execute("DROP INDEX IF EXISTS uq_staff_sessions_token_hash")
    op.execute("""
        ALTER TABLE staff_sessions
            DROP COLUMN IF EXISTS user_agent,
            DROP COLUMN IF EXISTS ip_address,
            DROP COLUMN IF EXISTS last_seen_at,
            DROP COLUMN IF EXISTS token_hash,
            DROP COLUMN IF EXISTS account_id
    """)
    op.execute("DROP TABLE IF EXISTS staff_invites")
    op.execute("DROP TABLE IF EXISTS staff_accounts")

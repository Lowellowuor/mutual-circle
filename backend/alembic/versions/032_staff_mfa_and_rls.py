"""P7 staff TOTP MFA and PostgreSQL Row-Level Security (RLS).

Revision ID: 032_staff_mfa_and_rls
Revises: 031_outbox_and_jobs
"""

from collections.abc import Sequence

from alembic import op

revision: str = "032_staff_mfa_and_rls"
down_revision: str | None = "031_outbox_and_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE staff_mfa (
            staff_id TEXT PRIMARY KEY,
            totp_secret TEXT NOT NULL,
            enabled BOOLEAN NOT NULL DEFAULT FALSE,
            last_used_step BIGINT,
            enrolled_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "ALTER TABLE staff_sessions "
        "ADD COLUMN IF NOT EXISTS mfa_verified BOOLEAN NOT NULL DEFAULT FALSE"
    )

    # Optional non-superuser NOLOGIN role used via SET LOCAL ROLE. Creating it
    # needs CREATEROLE, which most hosted Postgres users do not have. Without
    # it the policies below still apply: FORCE ROW LEVEL SECURITY covers the
    # table owner. An admin may pre-create the role (see docs/deploy.md).
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mtc_rls_scoped') THEN
                CREATE ROLE mtc_rls_scoped NOLOGIN;
            END IF;
        EXCEPTION
            WHEN insufficient_privilege THEN
                RAISE NOTICE 'Skipping role mtc_rls_scoped: % lacks CREATEROLE. '
                    'Row-level security stays enforced without it.', current_user;
        END
        $$;
    """)
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mtc_rls_scoped') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON
                    requests, notifications, vouchers, staff_sessions, partner_keys
                    TO mtc_rls_scoped;
            END IF;
        END
        $$;
    """)

    for tbl in (
        "requests",
        "notifications",
        "vouchers",
        "staff_sessions",
        "partner_keys",
    ):
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY {tbl}_system_bypass ON {tbl}
            FOR ALL
            USING (COALESCE(current_setting('app.rls_mode', true), 'system') = 'system')
            WITH CHECK (COALESCE(current_setting('app.rls_mode', true), 'system') = 'system')
        """)

    # Requester-scoped RLS policies (active when app.rls_mode = 'requester')
    op.execute("""
        CREATE POLICY requests_requester_isolation ON requests
        FOR ALL
        USING (
            current_setting('app.rls_mode', true) = 'requester'
            AND token_hash = current_setting('app.token_hash', true)
        )
        WITH CHECK (
            current_setting('app.rls_mode', true) = 'requester'
            AND token_hash = current_setting('app.token_hash', true)
        )
    """)
    op.execute("""
        CREATE POLICY notifications_requester_isolation ON notifications
        FOR ALL
        USING (
            current_setting('app.rls_mode', true) = 'requester'
            AND token_hash = current_setting('app.token_hash', true)
        )
        WITH CHECK (
            current_setting('app.rls_mode', true) = 'requester'
            AND token_hash = current_setting('app.token_hash', true)
        )
    """)
    op.execute("""
        CREATE POLICY vouchers_requester_isolation ON vouchers
        FOR SELECT
        USING (
            current_setting('app.rls_mode', true) = 'requester'
            AND EXISTS (
                SELECT 1 FROM requests r
                WHERE r.id = vouchers.request_id
                  AND r.token_hash = current_setting('app.token_hash', true)
            )
        )
    """)


def downgrade() -> None:
    for tbl in ("vouchers", "notifications", "requests"):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_requester_isolation ON {tbl}")
    for tbl in (
        "requests",
        "notifications",
        "vouchers",
        "staff_sessions",
        "partner_keys",
    ):
        op.execute(f"DROP POLICY IF EXISTS {tbl}_system_bypass ON {tbl}")
        op.execute(f"ALTER TABLE {tbl} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE staff_sessions DROP COLUMN IF EXISTS mfa_verified")
    op.execute("DROP TABLE IF EXISTS staff_mfa")

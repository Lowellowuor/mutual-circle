"""One-time recovery codes for staff who cannot reach their authenticator.

Only hashes are stored. A used code keeps its row so the count stays honest;
a new set replaces the old one.

Revision ID: 047_staff_recovery_codes
Revises: 046_staff_accounts
"""

from collections.abc import Sequence

from alembic import op

revision: str = "047_staff_recovery_codes"
down_revision: str | None = "046_staff_accounts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SYSTEM_ONLY = (
    "COALESCE(NULLIF(current_setting('app.rls_mode', true), ''), 'system') = 'system'"
)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE staff_recovery_codes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            account_id UUID NOT NULL REFERENCES staff_accounts(id) ON DELETE CASCADE,
            code_hash TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            used_at TIMESTAMPTZ,
            UNIQUE (account_id, code_hash)
        )
    """)
    op.execute("ALTER TABLE staff_recovery_codes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE staff_recovery_codes FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY staff_recovery_codes_system_only ON staff_recovery_codes FOR ALL "
        f"USING ({_SYSTEM_ONLY}) WITH CHECK ({_SYSTEM_ONLY})"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS staff_recovery_codes")

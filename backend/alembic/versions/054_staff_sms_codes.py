from alembic import op

revision = "054staffsmscodes"
down_revision = "053_monthly_giving"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staff_sms_codes (
            id BIGSERIAL PRIMARY KEY,
            account_id UUID NOT NULL REFERENCES staff_accounts(id) ON DELETE CASCADE,
            code_hash TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL,
            used_at TIMESTAMPTZ NULL,
            attempts INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_staff_sms_codes_account_created
            ON staff_sms_codes (account_id, created_at DESC)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_staff_sms_codes_account_created")
    op.execute("DROP TABLE IF EXISTS staff_sms_codes")

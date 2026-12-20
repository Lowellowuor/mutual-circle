"""Staff sign-in codes sent by SMS."""

from alembic import op

revision = "054_staff_sms_codes"
down_revision = "053_monthly_giving"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE staff_sms_codes (
               id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
               account_id uuid NOT NULL REFERENCES staff_accounts(id) ON DELETE CASCADE,
               code_hash text NOT NULL,
               expires_at timestamptz NOT NULL,
               attempts integer NOT NULL DEFAULT 0,
               used_at timestamptz,
               created_at timestamptz NOT NULL DEFAULT now()
           )"""
    )
    op.execute(
        "CREATE INDEX ix_staff_sms_codes_account ON staff_sms_codes (account_id, created_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE staff_sms_codes")

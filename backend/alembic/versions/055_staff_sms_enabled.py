"""Staff accounts that sign in with texted codes only."""

from alembic import op

revision = "055_staff_sms_enabled"
down_revision = "054staffsmscodes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE staff_accounts ADD COLUMN sms_enabled boolean NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE staff_accounts DROP COLUMN sms_enabled")

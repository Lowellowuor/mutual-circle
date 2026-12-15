"""Limits on SMS sign-in codes for each phone number.

One row per phone (keyed hash, never the number), shared by requester and donor
sign-in. It is separate from the codes, so using a code or letting it expire
does not reset the counts. The worker deletes rows a day after their last use.

Revision ID: 050_phone_code_limits
Revises: 049_approval_recipient
"""

from collections.abc import Sequence

from alembic import op

revision: str = "050_phone_code_limits"
down_revision: str | None = "049_approval_recipient"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE phone_code_limits (
            phone_hash   TEXT PRIMARY KEY,
            sent_at      TIMESTAMPTZ[] NOT NULL DEFAULT '{}',
            wrong_at     TIMESTAMPTZ[] NOT NULL DEFAULT '{}',
            locked_until TIMESTAMPTZ,
            updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX idx_phone_code_limits_updated ON phone_code_limits (updated_at)")
    # The cooldown now lives in the table above.
    op.execute("ALTER TABLE donor_otp_challenges ALTER COLUMN resend_after SET DEFAULT now()")


def downgrade() -> None:
    op.execute("ALTER TABLE donor_otp_challenges ALTER COLUMN resend_after DROP DEFAULT")
    op.execute("DROP TABLE phone_code_limits")

"""Let an institutional payment be marked 'reversed'.

The transfer.reversed webhook has always written this status, but the check
constraint refused it, so a reversal failed and the money never came back into
the ledger.

Revision ID: 048_transfer_reversed_status
Revises: 047_staff_recovery_codes
"""

from collections.abc import Sequence

from alembic import op

revision: str = "048_transfer_reversed_status"
down_revision: str | None = "047_staff_recovery_codes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _allow(*statuses: str) -> None:
    listed = ", ".join(f"'{s}'" for s in statuses)
    op.execute(
        "ALTER TABLE institutional_payments "
        "DROP CONSTRAINT IF EXISTS institutional_payments_status_check"
    )
    op.execute(
        "ALTER TABLE institutional_payments ADD CONSTRAINT "
        f"institutional_payments_status_check CHECK (status IN ({listed}))"
    )


def upgrade() -> None:
    _allow("pending", "processing", "paid", "failed", "reversed")


def downgrade() -> None:
    op.execute(
        "UPDATE institutional_payments SET status = 'failed' WHERE status = 'reversed'"
    )
    _allow("pending", "processing", "paid", "failed")

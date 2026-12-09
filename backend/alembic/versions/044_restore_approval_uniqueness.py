"""restore UNIQUE on payout_approvals.request_id
Revision ID: 044_restore_approval_uniqueness
Revises: 043_approval_binding
"""
from typing import Sequence, Union
from alembic import op

revision: str = "044_restore_approval_uniqueness"
down_revision: Union[str, None] = "043_approval_binding"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_payout_approvals_pending")
    op.execute(
        "ALTER TABLE payout_approvals "
        "ADD CONSTRAINT payout_approvals_request_id_key UNIQUE (request_id)"
    )

def downgrade() -> None:
    op.execute(
        "ALTER TABLE payout_approvals "
        "DROP CONSTRAINT IF EXISTS payout_approvals_request_id_key"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_payout_approvals_pending "
        "ON payout_approvals(request_id) WHERE status = 'pending'"
    )

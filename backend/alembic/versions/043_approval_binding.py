"""bind approvals to amount and recipient
Revision ID: 043_approval_binding
Revises: 042_sms_delivery_logs
"""
from typing import Sequence, Union
from alembic import op

revision: str = "043_approval_binding"
down_revision: Union[str, None] = "042_sms_delivery_logs"

def upgrade() -> None:
    op.execute("ALTER TABLE payout_approvals ADD COLUMN IF NOT EXISTS amount_pence BIGINT")
    op.execute("ALTER TABLE payout_approvals ADD COLUMN IF NOT EXISTS recipient TEXT")
    op.execute("ALTER TABLE payout_approvals DROP CONSTRAINT IF EXISTS payout_approvals_request_id_key")
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_payout_approvals_pending 
        ON payout_approvals(request_id) WHERE status = 'pending'
    """)

def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_payout_approvals_pending")
    op.execute("ALTER TABLE payout_approvals DROP COLUMN IF EXISTS recipient")
    op.execute("ALTER TABLE payout_approvals DROP COLUMN IF EXISTS amount_pence")

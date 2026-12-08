"""payout_approvals: dual-control gate for money-out

Revision ID: 040_payout_approvals
Revises: 039_staff_management
Create Date: 2026-12-08

Every payout (fulfilment dispatch) requires an approval record that
identifies who requested and who approved it. dispatch_pool_request
refuses to run unless an 'approved' record exists with approved_by
matching the dispatching staff_id.

The UNIQUE constraint on request_id ensures one approval per request.
"""
from typing import Sequence, Union
from alembic import op

revision: str = "040_payout_approvals"
down_revision: Union[str, None] = "039_staff_management"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS payout_approvals (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            request_id UUID NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
            requested_by TEXT NOT NULL,
            requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            approved_by TEXT,
            approved_at TIMESTAMPTZ,
            rejected_by TEXT,
            rejected_at TIMESTAMPTZ,
            rejection_reason TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'rejected')),
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            UNIQUE (request_id)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_payout_approvals_status ON payout_approvals (status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payout_approvals_requested_by ON payout_approvals (requested_by)")

def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS payout_approvals")

"""Allow disbursing status on requests table.

Revision ID: 038_allow_disbursing_status
Revises: 037_block_audit_log_truncate
Create Date: 2026-12-04
"""

from alembic import op

revision = "038_allow_disbursing_status"
down_revision = "037_block_audit_log_truncate"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("requests_status_check", "requests", type_="check")
    op.create_check_constraint(
        "requests_status_check",
        "requests",
        "status IN ("
        "'reserved', 'pending_check', 'pending_evidence', 'verified', "
        "'submitted_to_partner', 'voucher_issued', 'disbursing', "
        "'fulfilled', 'collected', 'withdrawn', 'rejected'"
        ")",
    )


def downgrade() -> None:
    op.drop_constraint("requests_status_check", "requests", type_="check")
    op.create_check_constraint(
        "requests_status_check",
        "requests",
        "status IN ("
        "'reserved', 'pending_check', 'pending_evidence', 'verified', "
        "'submitted_to_partner', 'voucher_issued', "
        "'fulfilled', 'collected', 'withdrawn', 'rejected'"
        ")",
    )

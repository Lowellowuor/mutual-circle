"""evidence_storage_key for S3-backed evidence

Revision ID: 041_evidence_storage
Revises: 040_payout_approvals
Create Date: 2026-12-09
"""
from typing import Sequence, Union
from alembic import op

revision: str = "041_evidence_storage"
down_revision: Union[str, None] = "040_payout_approvals"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE requests ADD COLUMN IF NOT EXISTS evidence_storage_key TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE requests DROP COLUMN IF EXISTS evidence_storage_key")
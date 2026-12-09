"""evidence_storage_key for S3-backed evidence

Revision ID: 041_evidence_storage
Revises: 040_payout_approvals
Create Date: 2026-12-09
"""
from collections.abc import Sequence

from alembic import op

revision: str = "041_evidence_storage"
down_revision: str | None = "040_payout_approvals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE requests ADD COLUMN IF NOT EXISTS evidence_storage_key TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE requests DROP COLUMN IF EXISTS evidence_storage_key")
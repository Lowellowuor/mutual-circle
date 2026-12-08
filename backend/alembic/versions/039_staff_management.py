"""add staff table for individual accounts

Revision ID: 039_staff_management
Revises: 038_allow_disbursing_status
Create Date: 2026-12-08
"""
from typing import Sequence, Union
from alembic import op

revision: str = "039_staff_management"
down_revision: Union[str, None] = "038_allow_disbursing_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS staff (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            staff_id TEXT UNIQUE NOT NULL,
            name TEXT,
            role TEXT NOT NULL CHECK (role IN ('enrolment', 'fulfilment', 'audit')),
            pin_hash TEXT NOT NULL,
            active BOOLEAN NOT NULL DEFAULT true,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS staff")

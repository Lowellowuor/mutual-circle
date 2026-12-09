"""sms_delivery_logs table
Revision ID: 042_sms_delivery_logs
Revises: 041_evidence_storage
"""
from typing import Sequence, Union
from alembic import op

revision: str = "042_sms_delivery_logs"
down_revision: Union[str, None] = "041_evidence_storage"

def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS sms_delivery_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            message_id TEXT NOT NULL,
            phone_hash TEXT,
            status TEXT NOT NULL,
            network_code TEXT,
            failure_reason TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sms_delivery_logs")

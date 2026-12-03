"""P15 expert Paystack operations: recipients, B2B transfers, webhook deduplication & fee account.

Revision ID: 035_paystack_expert_ops
Revises: 034_audit_log_immutability
"""
from typing import Sequence, Union
from alembic import op

revision: str = "035_paystack_expert_ops"
down_revision: Union[str, None] = "034_audit_log_immutability"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE institutions
        ADD COLUMN IF NOT EXISTS paystack_recipient_code TEXT
    """)
    op.execute("""
        ALTER TABLE institutional_payments
        ADD COLUMN IF NOT EXISTS paystack_transfer_code TEXT,
        ADD COLUMN IF NOT EXISTS paystack_transfer_ref TEXT,
        ADD COLUMN IF NOT EXISTS transfer_fee_pence INTEGER NOT NULL DEFAULT 0
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_institutional_payments_transfer_ref
        ON institutional_payments (paystack_transfer_ref)
        WHERE paystack_transfer_ref IS NOT NULL
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS paystack_webhook_events (
            event_key   TEXT PRIMARY KEY,
            event_type  TEXT NOT NULL,
            reference   TEXT,
            outcome     TEXT NOT NULL,
            received_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        INSERT INTO ledger_accounts (code, name, kind) VALUES
            ('PAYMENT_FEES_OUT', 'Payment processor transfer fees', 'expense')
        ON CONFLICT (code) DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS paystack_webhook_events")
    op.execute("DROP INDEX IF EXISTS uq_institutional_payments_transfer_ref")
    op.execute("""
        ALTER TABLE institutional_payments
        DROP COLUMN IF EXISTS transfer_fee_pence,
        DROP COLUMN IF EXISTS paystack_transfer_ref,
        DROP COLUMN IF EXISTS paystack_transfer_code
    """)
    op.execute("ALTER TABLE institutions DROP COLUMN IF EXISTS paystack_recipient_code")

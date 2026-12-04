"""Allow 'donation' category in ledger_entries

Revision ID: 027_category_donation
Revises: 026_ledger_revenue_framing

Phase 1b wiring uses ledger_entries to record both fulfilments
(categories: utility, school_fee, hospital_invoice, swap_bundle) and
donations (new category: donation). Expand-only migration.

Existing rows are all fulfilment categories and remain valid.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "027_category_donation"
down_revision: str | None = "026_ledger_revenue_framing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE ledger_entries DROP CONSTRAINT IF EXISTS ledger_entries_category_check"
    )
    op.execute("""
        ALTER TABLE ledger_entries ADD CONSTRAINT ledger_entries_category_check
        CHECK (category IN (
            'utility', 'school_fee', 'hospital_invoice', 'swap_bundle', 'donation'
        ))
    """)


def downgrade() -> None:
    op.execute(
        "ALTER TABLE ledger_entries DROP CONSTRAINT IF EXISTS ledger_entries_category_check"
    )
    op.execute("""
        ALTER TABLE ledger_entries ADD CONSTRAINT ledger_entries_category_check
        CHECK (category IN (
            'utility', 'school_fee', 'hospital_invoice', 'swap_bundle'
        ))
    """)

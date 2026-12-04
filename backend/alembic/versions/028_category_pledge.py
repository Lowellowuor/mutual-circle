"""Allow 'pledge' category in ledger_entries

Revision ID: 028_category_pledge
Revises: 027_category_donation

Phase 2.5 wires service_credit pledge payments into the journal. Pledge
money-in is distinct from donation money-in at the category level so
operator reports can split "direct donations" from "pledged funds
earmarked for specific categories" without joining back to the pledges
table on every read.

Expand-only. Existing rows are unaffected.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "028_category_pledge"
down_revision: str | None = "027_category_donation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE ledger_entries DROP CONSTRAINT IF EXISTS ledger_entries_category_check"
    )
    op.execute("""
        ALTER TABLE ledger_entries ADD CONSTRAINT ledger_entries_category_check
        CHECK (category IN (
            'utility', 'school_fee', 'hospital_invoice', 'swap_bundle',
            'donation', 'pledge'
        ))
    """)


def downgrade() -> None:
    op.execute(
        "ALTER TABLE ledger_entries DROP CONSTRAINT IF EXISTS ledger_entries_category_check"
    )
    op.execute("""
        ALTER TABLE ledger_entries ADD CONSTRAINT ledger_entries_category_check
        CHECK (category IN (
            'utility', 'school_fee', 'hospital_invoice', 'swap_bundle', 'donation'
        ))
    """)

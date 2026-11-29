"""Reframe ledger accounts to revenue semantics.

Revision ID: 026_ledger_revenue_framing
Revises: 025_ledger_accounts_postings

Phase 1a modeled accounts as DONOR_FUNDS (liability) + FULFILMENTS
(expense), which does not reconcile cleanly with 2 postings per
transaction. This migration renames to the revenue framing:

  CASH           asset      current cash held
  DONATIONS_IN   revenue    cumulative donations received (credit-normal)
  FULFILMENTS_OUT expense   cumulative fulfilments paid (debit-normal)

Identity: CASH == -DONATIONS_IN - FULFILMENTS_OUT at all times.

Refuses to run if any postings exist. Phase 1b wires postings after
this migration, so at migration time ledger_postings MUST be empty.
"""
from typing import Sequence, Union

from alembic import op


revision: str = "026_ledger_revenue_framing"
down_revision: Union[str, None] = "025_ledger_accounts_postings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        DO $$
        DECLARE v_count INTEGER;
        BEGIN
            SELECT COUNT(*) INTO v_count FROM ledger_postings;
            IF v_count > 0 THEN
                RAISE EXCEPTION
                    'Refusing to rename accounts: % postings exist. '
                    'Run Phase 1b data migration to rename postings first.',
                    v_count;
            END IF;
        END $$;
    """)
    op.execute("""
        UPDATE ledger_accounts
        SET code = 'DONATIONS_IN',
            name = 'Total donations received',
            kind = 'revenue'
        WHERE code = 'DONOR_FUNDS'
    """)
    op.execute("""
        UPDATE ledger_accounts
        SET code = 'FULFILMENTS_OUT',
            name = 'Total fulfilments paid',
            kind = 'expense'
        WHERE code = 'FULFILMENTS'
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE ledger_postings SET account_code = 'DONOR_FUNDS'
        WHERE account_code = 'DONATIONS_IN'
    """)
    op.execute("""
        UPDATE ledger_postings SET account_code = 'FULFILMENTS'
        WHERE account_code = 'FULFILMENTS_OUT'
    """)
    op.execute("""
        UPDATE ledger_accounts
        SET code = 'DONOR_FUNDS',
            name = 'Restricted donor funds (obligation)',
            kind = 'liability'
        WHERE code = 'DONATIONS_IN'
    """)
    op.execute("""
        UPDATE ledger_accounts
        SET code = 'FULFILMENTS',
            name = 'Cumulative fulfilments paid',
            kind = 'expense'
        WHERE code = 'FULFILMENTS_OUT'
    """)

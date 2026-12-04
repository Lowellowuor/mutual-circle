"""ledger_accounts + ledger_postings: double-entry accounting

Revision ID: 025_ledger_accounts_postings
Revises: 024_survey_deep_context

Adds the accounting layer alongside the existing event log
(ledger_entries). ledger_postings decomposes each event into balanced
debits and credits against named accounts, so reconcile() can prove
that cash + donor_funds + fulfilments == 0 at any moment.

Design:
  - ledger_accounts: fixed chart of accounts. Seeded, not user-editable.
  - ledger_postings: signed integer amounts. Positive = debit,
    negative = credit. Sum per entry MUST equal zero (enforced by a
    deferred constraint trigger so it fires at COMMIT, not at INSERT).

Accounts seeded:
  CASH         asset      what we actually hold (Paystack balance + bank)
  DONOR_FUNDS  liability  restricted funds owed to fulfil (credit-normal)
  FULFILMENTS  expense    cumulative amount paid to fulfil

Sign conventions:
  Donation received: DR CASH +N        / CR DONOR_FUNDS -N
  Fulfilment paid:   DR DONOR_FUNDS +N / CR FULFILMENTS -N

Invariants (checked by reconcile(), not the DB):
  cash >= 0
  donor_funds <= 0
  cash + donor_funds + fulfilments == 0
"""

from collections.abc import Sequence

from alembic import op

revision: str = "025_ledger_accounts_postings"
down_revision: str | None = "024_survey_deep_context"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS ledger_accounts (
            code       TEXT PRIMARY KEY,
            name       TEXT NOT NULL,
            kind       TEXT NOT NULL CHECK (kind IN (
                'asset', 'liability', 'expense', 'equity', 'revenue'
            )),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        INSERT INTO ledger_accounts (code, name, kind) VALUES
            ('CASH',        'Cash and equivalents',                'asset'),
            ('DONOR_FUNDS', 'Restricted donor funds (obligation)', 'liability'),
            ('FULFILMENTS', 'Cumulative fulfilments paid',         'expense')
        ON CONFLICT (code) DO NOTHING
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS ledger_postings (
            id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            entry_id     UUID NOT NULL REFERENCES ledger_entries(id) ON DELETE RESTRICT,
            account_code TEXT NOT NULL REFERENCES ledger_accounts(code),
            amount_pence BIGINT NOT NULL CHECK (amount_pence <> 0),
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS ledger_postings_entry_idx ON ledger_postings(entry_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ledger_postings_account_idx ON ledger_postings(account_code)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ledger_postings_created_idx ON ledger_postings(created_at DESC)"
    )

    op.execute("""
        CREATE OR REPLACE FUNCTION ledger_postings_balance_check()
        RETURNS TRIGGER AS $$
        DECLARE
            v_entry_id UUID;
            v_sum BIGINT;
        BEGIN
            v_entry_id := COALESCE(NEW.entry_id, OLD.entry_id);
            SELECT COALESCE(SUM(amount_pence), 0) INTO v_sum
            FROM ledger_postings WHERE entry_id = v_entry_id;
            IF v_sum <> 0 THEN
                RAISE EXCEPTION
                    'ledger_postings: entry % postings sum to %, must be 0',
                    v_entry_id, v_sum
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql
    """)

    op.execute("""
        DROP TRIGGER IF EXISTS ledger_postings_balance ON ledger_postings
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER ledger_postings_balance
            AFTER INSERT OR UPDATE OR DELETE ON ledger_postings
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW
            EXECUTE FUNCTION ledger_postings_balance_check()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS ledger_postings_balance ON ledger_postings")
    op.execute("DROP FUNCTION IF EXISTS ledger_postings_balance_check")
    op.execute("DROP TABLE IF EXISTS ledger_postings")
    op.execute("DROP TABLE IF EXISTS ledger_accounts")

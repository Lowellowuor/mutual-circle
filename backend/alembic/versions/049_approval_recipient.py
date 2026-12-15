"""Bind a payout approval to the exact recipient, and cancel it on any change.

recipient_details is a copy of who is paid (name, paybill, account), taken when
the payout is asked for, so the approver and the payment see the same thing.
Triggers cancel an unpaid approval when the bill or the institution changes,
whichever way the change is made.

transfer_unresolved_since marks a transfer that got no clear answer. Until it is
settled, the payout cannot be sent to anyone else.

Revision ID: 049_approval_recipient
Revises: 048_transfer_reversed_status
"""

from collections.abc import Sequence

from alembic import op

revision: str = "049_approval_recipient"
down_revision: str | None = "048_transfer_reversed_status"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _allow_statuses(*statuses: str) -> None:
    listed = ", ".join(f"'{s}'" for s in statuses)
    op.execute(
        "ALTER TABLE payout_approvals DROP CONSTRAINT IF EXISTS payout_approvals_status_check"
    )
    op.execute(
        "ALTER TABLE payout_approvals ADD CONSTRAINT payout_approvals_status_check "
        f"CHECK (status IN ({listed}))"
    )


def upgrade() -> None:
    op.execute("""
        ALTER TABLE payout_approvals
            ADD COLUMN recipient_details JSONB,
            ADD COLUMN cancelled_at TIMESTAMPTZ,
            ADD COLUMN cancel_reason TEXT
    """)
    _allow_statuses("pending", "approved", "rejected", "cancelled")
    # Nobody agreed to a recipient on these, so they have to be asked for again.
    op.execute("""
        UPDATE payout_approvals p
        SET status = 'cancelled', cancelled_at = now(),
            cancel_reason = 'The recipient was not recorded'
        FROM requests r
        WHERE r.id = p.request_id AND r.status = 'verified'
          AND p.status IN ('pending', 'approved')
    """)

    op.execute(
        "ALTER TABLE institutional_payments ADD COLUMN transfer_unresolved_since TIMESTAMPTZ"
    )
    op.execute("""
        UPDATE institutional_payments SET transfer_unresolved_since = now()
        WHERE status = 'failed' AND paystack_transfer_ref IS NOT NULL
    """)

    op.execute("""
        CREATE FUNCTION cancel_approval_on_bill_change() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            UPDATE payout_approvals
            SET status = 'cancelled', cancelled_at = now(), cancel_reason = 'The bill changed'
            WHERE request_id = NEW.id AND status IN ('pending', 'approved');
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER requests_cancel_approval
        AFTER UPDATE ON requests FOR EACH ROW
        WHEN (OLD.status = 'verified' AND NEW.status = 'verified' AND (
              OLD.amount_pence IS DISTINCT FROM NEW.amount_pence
              OR OLD.category IS DISTINCT FROM NEW.category
              OR OLD.metadata->>'raw_object_id' IS DISTINCT FROM NEW.metadata->>'raw_object_id'))
        EXECUTE FUNCTION cancel_approval_on_bill_change()
    """)
    op.execute("""
        CREATE FUNCTION cancel_approvals_on_institution_change() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            UPDATE payout_approvals p
            SET status = 'cancelled', cancelled_at = now(),
                cancel_reason = 'The recipient''s details changed'
            FROM requests r
            WHERE r.id = p.request_id AND r.status = 'verified'
              AND p.recipient = OLD.id::text AND p.status IN ('pending', 'approved');
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER institutions_cancel_approvals
        AFTER UPDATE ON institutions FOR EACH ROW
        WHEN (ROW(OLD.name, OLD.type, OLD.paybill_number, OLD.account_number,
                  OLD.paystack_recipient_code, OLD.active)
              IS DISTINCT FROM
              ROW(NEW.name, NEW.type, NEW.paybill_number, NEW.account_number,
                  NEW.paystack_recipient_code, NEW.active))
        EXECUTE FUNCTION cancel_approvals_on_institution_change()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS institutions_cancel_approvals ON institutions")
    op.execute("DROP TRIGGER IF EXISTS requests_cancel_approval ON requests")
    op.execute("DROP FUNCTION IF EXISTS cancel_approvals_on_institution_change()")
    op.execute("DROP FUNCTION IF EXISTS cancel_approval_on_bill_change()")
    op.execute(
        "ALTER TABLE institutional_payments DROP COLUMN IF EXISTS transfer_unresolved_since"
    )
    # The older code has no such status. Without a record, the payout can be asked for again.
    op.execute("DELETE FROM payout_approvals WHERE status = 'cancelled'")
    _allow_statuses("pending", "approved", "rejected")
    op.execute("""
        ALTER TABLE payout_approvals
            DROP COLUMN IF EXISTS cancel_reason,
            DROP COLUMN IF EXISTS cancelled_at,
            DROP COLUMN IF EXISTS recipient_details
    """)

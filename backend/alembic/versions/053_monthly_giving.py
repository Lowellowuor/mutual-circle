"""Where a gift goes, monthly giving and donor notifications.

donor_contributions    gains category, campaign_id, monthly and monthly_renewal
campaigns              gains category (for its icon and the impact breakdown)
donor_monthly_plans    one monthly gift per donor; the Paystack authorisation
                       that lets us charge the card again is encrypted
donor_notifications    the donor inbox

institutional_payments may also be 'reversed' (the webhook already writes it).

Both donor tables use a new RLS mode, 'donor', where app.token_hash carries the
donor hash.

Revision ID: 053_monthly_giving
Revises: 052_request_history_and_pickups
"""

from collections.abc import Sequence

from alembic import op

revision: str = "053_monthly_giving"
down_revision: str | None = "052_request_history_and_pickups"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SYSTEM = (
    "COALESCE(NULLIF(current_setting('app.rls_mode', true), ''), 'system') = 'system'"
)
_OWNER = (
    "current_setting('app.rls_mode', true) = 'donor' "
    "AND donor_hash = current_setting('app.token_hash', true)"
)
_CATEGORIES = "('swap_bundle', 'utility', 'school_fee', 'hospital_invoice')"


def upgrade() -> None:
    op.execute(
        f"ALTER TABLE campaigns ADD COLUMN category TEXT CHECK (category IN {_CATEGORIES})"
    )
    op.execute(f"""
        ALTER TABLE donor_contributions
            ADD COLUMN category TEXT CHECK (category IN {_CATEGORIES}),
            ADD COLUMN campaign_id UUID REFERENCES campaigns(id) ON DELETE SET NULL,
            ADD COLUMN monthly BOOLEAN NOT NULL DEFAULT FALSE,
            ADD COLUMN monthly_renewal BOOLEAN NOT NULL DEFAULT FALSE
    """)
    op.execute(f"""
        CREATE TABLE donor_monthly_plans (
            donor_hash TEXT PRIMARY KEY REFERENCES donor_profiles(donor_hash) ON DELETE CASCADE,
            amount_pence INTEGER NOT NULL CHECK (amount_pence > 0),
            category TEXT CHECK (category IN {_CATEGORIES}),
            campaign_id UUID REFERENCES campaigns(id) ON DELETE SET NULL,
            is_anonymous BOOLEAN NOT NULL DEFAULT TRUE,
            paused BOOLEAN NOT NULL DEFAULT FALSE,
            next_charge_at TIMESTAMPTZ NOT NULL,
            authorization_encrypted TEXT,
            failed_charges INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX idx_donor_monthly_plans_due ON donor_monthly_plans(next_charge_at) "
        "WHERE NOT paused"
    )
    op.execute("""
        CREATE TABLE donor_notifications (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            donor_hash TEXT NOT NULL REFERENCES donor_profiles(donor_hash) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK (kind IN ('payment', 'request', 'circle')),
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            read_at TIMESTAMPTZ
        )
    """)
    op.execute(
        "CREATE INDEX idx_donor_notifications_donor "
        "ON donor_notifications(donor_hash, created_at DESC)"
    )
    for tbl in ("donor_monthly_plans", "donor_notifications"):
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tbl}_system_bypass ON {tbl} FOR ALL "
            f"USING ({_SYSTEM}) WITH CHECK ({_SYSTEM})"
        )
        op.execute(
            f"CREATE POLICY {tbl}_donor_isolation ON {tbl} FOR ALL "
            f"USING ({_OWNER}) WITH CHECK ({_OWNER})"
        )
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mtc_rls_scoped') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON
                    donor_monthly_plans, donor_notifications TO mtc_rls_scoped;
            END IF;
        END
        $$;
    """)


    # The transfer.reversed webhook has always written 'reversed', which this
    # constraint refused. feat/staff-console fixes it too (048): both leave the
    # same constraint behind, in either order.
    op.execute(
        "ALTER TABLE institutional_payments "
        "DROP CONSTRAINT IF EXISTS institutional_payments_status_check"
    )
    op.execute(
        "ALTER TABLE institutional_payments ADD CONSTRAINT "
        "institutional_payments_status_check CHECK (status IN "
        "('pending', 'processing', 'paid', 'failed', 'reversed'))"
    )


def downgrade() -> None:
    # 'reversed' stays allowed: rows may already use it.
    op.execute("DROP TABLE IF EXISTS donor_notifications")
    op.execute("DROP TABLE IF EXISTS donor_monthly_plans")
    op.execute("""
        ALTER TABLE donor_contributions
            DROP COLUMN IF EXISTS monthly_renewal,
            DROP COLUMN IF EXISTS monthly,
            DROP COLUMN IF EXISTS campaign_id,
            DROP COLUMN IF EXISTS category
    """)
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS category")

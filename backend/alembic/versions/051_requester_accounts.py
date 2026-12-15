"""Requester sign-in sessions, profiles and phone changes.

requester_sessions            opaque sign-in tokens, stored only as a digest,
                              so signing out can really end a session
requester_token_revocations   digests of derived X-Tokens that were signed out
requester_phone_changes       the SMS code for a new number, bound to the account
requester_profiles            nickname and the registration answers
requesters.signed_in_at       last sign-in; a derived X-Token stops working 30
                              days after it. Existing accounts count from now
requesters.phone_changed_at   set when the number on an account changes, so a
                              recycled old number never opens that account

Numbered from 051 because feat/staff-console owns 046 to 050. When both
branches are merged, point down_revision at 050_phone_code_limits.

Revision ID: 051_requester_accounts
Revises: 045_donor_web_sessions
"""

from collections.abc import Sequence

from alembic import op

revision: str = "051_requester_accounts"
down_revision: str | None = "045_donor_web_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SYSTEM = (
    "COALESCE(NULLIF(current_setting('app.rls_mode', true), ''), 'system') = 'system'"
)
_OWNER = (
    "current_setting('app.rls_mode', true) = 'requester' "
    "AND token_hash = current_setting('app.token_hash', true)"
)
_TABLES = (
    "requester_sessions",
    "requester_token_revocations",
    "requester_phone_changes",
    "requester_profiles",
)


def upgrade() -> None:
    op.execute("ALTER TABLE requesters ADD COLUMN phone_changed_at TIMESTAMPTZ")
    op.execute(
        "ALTER TABLE requesters "
        "ADD COLUMN signed_in_at TIMESTAMPTZ NOT NULL DEFAULT now()"
    )
    op.execute("""
        CREATE TABLE requester_sessions (
            token_digest TEXT PRIMARY KEY,
            token_hash TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL,
            revoked_at TIMESTAMPTZ
        )
    """)
    op.execute(
        "CREATE INDEX idx_requester_sessions_owner ON requester_sessions(token_hash)"
    )
    op.execute("""
        CREATE TABLE requester_token_revocations (
            token_digest TEXT PRIMARY KEY,
            revoked_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE requester_phone_changes (
            token_hash TEXT PRIMARY KEY,
            new_phone_hash TEXT NOT NULL,
            code_hash TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            expires_at TIMESTAMPTZ NOT NULL,
            send_count INTEGER NOT NULL DEFAULT 1,
            window_started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            resend_after TIMESTAMPTZ NOT NULL
        )
    """)
    op.execute(
        "CREATE INDEX idx_requester_phone_changes_phone "
        "ON requester_phone_changes(new_phone_hash)"
    )
    op.execute("""
        CREATE TABLE requester_profiles (
            token_hash TEXT PRIMARY KEY,
            nickname TEXT NOT NULL DEFAULT '' CHECK (length(nickname) <= 20),
            area TEXT CHECK (length(area) <= 40),
            main_need TEXT CHECK (
                main_need IN ('swap_bundle', 'utility', 'school_fee', 'hospital_invoice')
            ),
            consented_at TIMESTAMPTZ,
            registered_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    # The WhatsApp webhook used to store the sender's phone number in clear text.
    op.execute(
        "UPDATE idempotency_keys SET caller_id = 'redacted' WHERE scope = 'twilio_inbound'"
    )

    for tbl in _TABLES:
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tbl}_system_bypass ON {tbl} FOR ALL "
            f"USING ({_SYSTEM}) WITH CHECK ({_SYSTEM})"
        )
    op.execute(
        "CREATE POLICY requester_profiles_requester_isolation ON requester_profiles "
        f"FOR ALL USING ({_OWNER}) WITH CHECK ({_OWNER})"
    )
    # The scoped role is optional (see 032). Sessions and codes stay off limits to it.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mtc_rls_scoped') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON requester_profiles
                    TO mtc_rls_scoped;
            END IF;
        END
        $$;
    """)


def downgrade() -> None:
    for tbl in reversed(_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {tbl}")
    op.execute("ALTER TABLE requesters DROP COLUMN IF EXISTS phone_changed_at")
    op.execute("ALTER TABLE requesters DROP COLUMN IF EXISTS signed_in_at")

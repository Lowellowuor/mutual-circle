"""Bind donor web identities to verified phone numbers and opaque sessions.

Revision ID: 034_donor_web_sessions
Revises: 033_auth_otp_channel_lockdown
"""
from collections.abc import Sequence
from alembic import op

revision: str = "034_donor_web_sessions"
down_revision: str | None = "033_auth_otp_channel_lockdown"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A verified phone is a stable lookup key, but never an implicit claim
    # to a legacy donor identity.
    op.execute("ALTER TABLE donor_profiles ADD COLUMN IF NOT EXISTS phone_hash TEXT")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_donor_profiles_phone_hash "
        "ON donor_profiles(phone_hash) WHERE phone_hash IS NOT NULL"
    )

    # Sessions are opaque bearer tokens; only their SHA-256 digests are stored.
    op.execute("ALTER TABLE donor_sessions ADD COLUMN IF NOT EXISTS phone_hash TEXT")
    op.execute("ALTER TABLE donor_sessions ADD COLUMN IF NOT EXISTS token_hash TEXT")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_donor_sessions_token_hash "
        "ON donor_sessions(token_hash) WHERE token_hash IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_donor_sessions_active "
        "ON donor_sessions(token_hash, expires_at) WHERE revoked_at IS NULL"
    )

    # Separate OTP state from requester token_otp_challenges. The phone hash
    # is the primary key so concurrent requests serialize on one challenge.
    op.execute("""
        CREATE TABLE IF NOT EXISTS donor_otp_challenges (
            phone_hash TEXT PRIMARY KEY,
            code_hash TEXT NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            send_count INTEGER NOT NULL DEFAULT 1,
            window_started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            resend_after TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_donor_otp_resend "
        "ON donor_otp_challenges(resend_after)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_donor_otp_resend")
    op.execute("DROP TABLE IF EXISTS donor_otp_challenges")
    op.execute("DROP INDEX IF EXISTS idx_donor_sessions_active")
    op.execute("DROP INDEX IF EXISTS uq_donor_sessions_token_hash")
    op.execute("ALTER TABLE donor_sessions DROP COLUMN IF EXISTS token_hash")
    op.execute("ALTER TABLE donor_sessions DROP COLUMN IF EXISTS phone_hash")
    op.execute("DROP INDEX IF EXISTS uq_donor_profiles_phone_hash")
    op.execute("ALTER TABLE donor_profiles DROP COLUMN IF EXISTS phone_hash")

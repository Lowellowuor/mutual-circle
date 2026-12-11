"""Bind web donor profiles to verified phones and opaque sessions.

Revision ID: 045_donor_web_sessions
Revises: 044_restore_approval_uniqueness
"""
from collections.abc import Sequence
from alembic import op

revision: str = "045_donor_web_sessions"
down_revision: str | None = "044_restore_approval_uniqueness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # donor_sessions.phone_hash and donor_otp_challenges were created by
    # revision 013_donor_auth_tables. Extend that schema; do not recreate it.
    op.execute("ALTER TABLE donor_profiles ADD COLUMN IF NOT EXISTS phone_hash TEXT")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_donor_profiles_phone_hash "
        "ON donor_profiles(phone_hash) WHERE phone_hash IS NOT NULL"
    )

    # Only a digest of the opaque bearer token is persisted.
    op.execute("ALTER TABLE donor_sessions ADD COLUMN IF NOT EXISTS token_hash TEXT")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_donor_sessions_token_hash "
        "ON donor_sessions(token_hash) WHERE token_hash IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_donor_sessions_active "
        "ON donor_sessions(token_hash, expires_at) "
        "WHERE revoked_at IS NULL AND token_hash IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_donor_sessions_active")
    op.execute("DROP INDEX IF EXISTS uq_donor_sessions_token_hash")
    op.execute("ALTER TABLE donor_sessions DROP COLUMN IF EXISTS token_hash")
    op.execute("DROP INDEX IF EXISTS uq_donor_profiles_phone_hash")
    op.execute("ALTER TABLE donor_profiles DROP COLUMN IF EXISTS phone_hash")

"""P11 requester SMS OTP challenges for token issuance.

Revision ID: 033_auth_otp_channel_lockdown
Revises: 032_staff_mfa_and_rls
"""
from typing import Sequence, Union
from alembic import op

revision: str = "033_auth_otp_channel_lockdown"
down_revision: Union[str, None] = "032_staff_mfa_and_rls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mtc_rls_scoped') THEN
                EXECUTE format('GRANT mtc_rls_scoped TO %I', current_user);
            END IF;
        EXCEPTION
            WHEN insufficient_privilege THEN
                RAISE NOTICE 'Cannot grant mtc_rls_scoped to %: an admin must run the grant '
                    'if the role was pre-created.', current_user;
        END
        $$;
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS token_otp_challenges (
            phone_hash TEXT PRIMARY KEY,
            code_hash TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 5,
            expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX IF NOT EXISTS token_otp_challenges_expires_idx "
        "ON token_otp_challenges (expires_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS token_otp_challenges")

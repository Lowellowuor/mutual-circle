"""Block TRUNCATE on audit_log so privileged action history cannot be wiped.

Revision ID: 037_block_audit_log_truncate
Revises: 036_rls_empty_mode_is_system
"""
from typing import Sequence, Union
from alembic import op

revision: str = "037_block_audit_log_truncate"
down_revision: Union[str, None] = "036_rls_empty_mode_is_system"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_audit_log_truncate()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only and cannot be truncated';
        END;
        $$;
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_prevent_audit_log_truncate ON audit_log;")
    op.execute(
        """
        CREATE TRIGGER trg_prevent_audit_log_truncate
        BEFORE TRUNCATE ON audit_log
        FOR EACH STATEMENT
        EXECUTE FUNCTION prevent_audit_log_truncate();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_prevent_audit_log_truncate ON audit_log;")
    op.execute("DROP FUNCTION IF EXISTS prevent_audit_log_truncate();")

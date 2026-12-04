"""Treat an empty app.rls_mode as unset in the system RLS policies.

A custom setting that was set with SET LOCAL / set_config(..., true) does not
go back to NULL when the transaction ends: PostgreSQL leaves it as an empty
string for the rest of the session, and RESET ALL does not clear it. The 032
policies only mapped NULL to 'system', so one requester-scoped transaction
locked system, staff, worker and webhook queries out of that pooled connection.

Requester isolation policies are unchanged.

Revision ID: 036_rls_empty_mode_is_system
Revises: 035_paystack_expert_ops
"""

from collections.abc import Sequence

from alembic import op

revision: str = "036_rls_empty_mode_is_system"
down_revision: str | None = "035_paystack_expert_ops"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("requests", "notifications", "vouchers", "staff_sessions", "partner_keys")


def _set_system_policy(condition: str) -> None:
    for tbl in _TABLES:
        op.execute(
            f"ALTER POLICY {tbl}_system_bypass ON {tbl} "
            f"USING ({condition}) WITH CHECK ({condition})"
        )


def upgrade() -> None:
    _set_system_policy(
        "COALESCE(NULLIF(current_setting('app.rls_mode', true), ''), 'system') = 'system'"
    )


def downgrade() -> None:
    _set_system_policy(
        "COALESCE(current_setting('app.rls_mode', true), 'system') = 'system'"
    )

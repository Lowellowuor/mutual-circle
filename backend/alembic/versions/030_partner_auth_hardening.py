"""P4 partner auth hardening: per-partner rotating keys, nonces, PIN lockouts.

Revision ID: 030_partner_auth_hardening
Revises: 029_ledger_anchors
"""
from typing import Sequence, Union

from alembic import op

revision: str = "030_partner_auth_hardening"
down_revision: Union[str, None] = "029_ledger_anchors"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE partner_keys (
            id BIGSERIAL PRIMARY KEY,
            partner_id TEXT NOT NULL REFERENCES partners(id) ON DELETE CASCADE,
            key_id TEXT NOT NULL UNIQUE,
            secret_material TEXT NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            expires_at TIMESTAMPTZ,
            revoked_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX partner_keys_partner_active_idx "
        "ON partner_keys (partner_id, active)"
    )

    op.execute("""
        CREATE TABLE partner_nonces (
            partner_id TEXT NOT NULL,
            nonce TEXT NOT NULL,
            seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (partner_id, nonce)
        )
    """)
    op.execute(
        "CREATE INDEX partner_nonces_expires_idx ON partner_nonces (expires_at)"
    )

    op.execute("""
        CREATE TABLE pin_lockouts (
            scope_key TEXT PRIMARY KEY,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS pin_lockouts")
    op.execute("DROP TABLE IF EXISTS partner_nonces")
    op.execute("DROP TABLE IF EXISTS partner_keys")

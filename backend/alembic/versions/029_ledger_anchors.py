"""P3 signed ledger anchors.

Revision ID: 029_ledger_anchors
Revises: 028_category_pledge
"""
from typing import Sequence, Union

from alembic import op

revision: str = "029_ledger_anchors"
down_revision: Union[str, None] = "028_category_pledge"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE ledger_anchors (
            id BIGSERIAL PRIMARY KEY,
            scheme TEXT NOT NULL DEFAULT 'hmac-v1'
                CHECK (scheme IN ('hmac-v1', 'ed25519-v1')),
            anchored_at TIMESTAMPTZ NOT NULL,
            entry_count BIGINT NOT NULL CHECK (entry_count >= 0),
            head_hash TEXT NOT NULL,
            snapshot_sha256 CHAR(64) NOT NULL,
            signature TEXT NOT NULL,
            key_id CHAR(64) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (snapshot_sha256, entry_count)
        )
    """)
    op.execute(
        "CREATE INDEX ledger_anchors_created_idx "
        "ON ledger_anchors (anchored_at DESC, id DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ledger_anchors")

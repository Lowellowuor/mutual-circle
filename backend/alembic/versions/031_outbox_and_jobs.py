"""P5 transactional outbox and scheduled job_runs tables.

Revision ID: 031_outbox_and_jobs
Revises: 030_partner_auth_hardening
"""
from typing import Sequence, Union

from alembic import op

revision: str = "031_outbox_and_jobs"
down_revision: Union[str, None] = "030_partner_auth_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE outbox (
            id BIGSERIAL PRIMARY KEY,
            idempotency_key TEXT NOT NULL UNIQUE,
            topic TEXT NOT NULL,
            payload JSONB NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 5,
            next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_error TEXT,
            delivered_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX outbox_pending_due_idx "
        "ON outbox (next_attempt_at, id) WHERE status = 'pending'"
    )

    op.execute("""
        CREATE TABLE job_runs (
            id BIGSERIAL PRIMARY KEY,
            job_name TEXT NOT NULL,
            status TEXT NOT NULL,
            processed_count INTEGER NOT NULL DEFAULT 0,
            failed_count INTEGER NOT NULL DEFAULT 0,
            error_summary TEXT,
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            finished_at TIMESTAMPTZ
        )
    """)
    op.execute(
        "CREATE INDEX job_runs_name_started_idx "
        "ON job_runs (job_name, started_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS job_runs")
    op.execute("DROP TABLE IF EXISTS outbox")

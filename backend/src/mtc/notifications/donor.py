"""The donor inbox. Rows are written by the system and read by their owner only."""

from typing import Literal

import asyncpg


async def notify_donor(
    conn: asyncpg.Connection,
    donor_hash: str,
    kind: Literal["payment", "request", "circle"],
    title: str,
    content: str,
) -> None:
    """Add a message. A donor who deleted their account gets none."""
    await conn.execute(
        """INSERT INTO donor_notifications (donor_hash, kind, title, content)
           SELECT donor_hash, $2, $3, $4 FROM donor_profiles WHERE donor_hash = $1""",
        donor_hash,
        kind,
        title,
        content,
    )

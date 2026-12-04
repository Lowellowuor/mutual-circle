"""Public endpoints for current ledger head and signed anchors."""

import asyncpg
from fastapi import APIRouter, Depends, Query

from mtc.db.main import get_conn

router = APIRouter(prefix="/ledger", tags=["ledger-anchors"])


def _public_anchor(row):
    return {
        "id": int(row["id"]),
        "anchored_at": row["anchored_at"].isoformat(),
        "entry_count": int(row["entry_count"]),
        "head_hash": row["head_hash"],
        "snapshot_sha256": row["snapshot_sha256"],
        "signature": row["signature"],
        "key_id": row["key_id"],
    }


@router.get("/head")
async def ledger_head(conn: asyncpg.Connection = Depends(get_conn)):
    row = await conn.fetchrow(
        "SELECT entry_hash, created_at FROM ledger_entries ORDER BY created_at DESC, id DESC LIMIT 1"
    )
    count = await conn.fetchval("SELECT COUNT(*) FROM ledger_entries") or 0
    anchor = await conn.fetchrow(
        "SELECT anchored_at, entry_count, head_hash, snapshot_sha256, key_id "
        "FROM ledger_anchors ORDER BY anchored_at DESC, id DESC LIMIT 1"
    )
    return {
        "entry_count": int(count),
        "head_hash": row["entry_hash"] if row else "GENESIS",
        "head_created_at": row["created_at"].isoformat() if row else None,
        "latest_anchor": (
            {
                "anchored_at": anchor["anchored_at"].isoformat(),
                "entry_count": int(anchor["entry_count"]),
                "head_hash": anchor["head_hash"],
                "snapshot_sha256": anchor["snapshot_sha256"],
                "key_id": anchor["key_id"],
            }
            if anchor
            else None
        ),
    }


@router.get("/anchors")
async def ledger_anchors(
    limit: int = Query(100, ge=1, le=1000),
    conn: asyncpg.Connection = Depends(get_conn),
):
    rows = await conn.fetch(
        "SELECT id, anchored_at, entry_count, head_hash, snapshot_sha256, signature, key_id "
        "FROM ledger_anchors ORDER BY anchored_at DESC, id DESC LIMIT $1",
        limit,
    )
    return {"anchors": [_public_anchor(row) for row in rows]}

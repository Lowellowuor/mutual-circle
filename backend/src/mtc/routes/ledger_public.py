"""Public ledger verification -- paginated & TTL-cached against full-table scan DoS."""

import hashlib
import threading
import time
from typing import Any

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Response

from mtc.db.main import get_conn
from mtc.ledger.anchors import render_ledger_csv
from mtc.ledger.append import compute_entry_hash

router = APIRouter(prefix="/ledger", tags=["ledger-public"])

_CACHE_TTL_SECONDS = 30.0
_cache_lock = threading.Lock()
_public_ledger_cache: dict[tuple[int, int], tuple[float, dict[str, Any]]] = {}


def invalidate_public_ledger_cache() -> None:
    with _cache_lock:
        _public_ledger_cache.clear()


@router.get("/public")
async def public_ledger(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100_000),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Return paginated public ledger entries + aggregate stats + latest signed anchor (30s TTL cached)."""
    cache_key = (limit, offset)
    now_mono = time.monotonic()
    with _cache_lock:
        cached = _public_ledger_cache.get(cache_key)
        if cached and (now_mono - cached[0]) < _CACHE_TTL_SECONDS:
            return cached[1]

    agg = await conn.fetchrow(
        "SELECT COALESCE(SUM(amount_pence), 0)::bigint AS total_pence, COUNT(*)::bigint AS entry_count FROM ledger_entries"
    )
    total_pence = int(agg["total_pence"]) if agg else 0
    entry_count = int(agg["entry_count"]) if agg else 0

    rows = await conn.fetch(
        """SELECT id, object_hash, category, amount_pence, settled_by_hash,
                  previous_entry_hash, entry_hash, created_at
           FROM ledger_entries
           ORDER BY created_at DESC, id DESC
           LIMIT $1 OFFSET $2""",
        limit,
        offset,
    )

    # Verify cryptographic hash integrity of the returned page (O(limit), never full-table scan)
    chain_ok = True
    broken_at = None
    for idx, r in enumerate(rows):
        try:
            recomputed = compute_entry_hash(
                r["previous_entry_hash"],
                r["object_hash"],
                r["category"],
                r["amount_pence"],
                r["settled_by_hash"],
            )
            if recomputed != r["entry_hash"]:
                chain_ok = False
                broken_at = {
                    "index": idx,
                    "reason": "tamper detected",
                    "id": str(r["id"]),
                }
                break
        except Exception as exc:
            chain_ok = False
            broken_at = {"index": idx, "reason": f"verify error: {exc}"}
            break

    latest_anchor = await conn.fetchrow(
        """SELECT id, entry_count, snapshot_sha256, anchored_at
           FROM ledger_anchors
           ORDER BY id DESC LIMIT 1"""
    )

    payload: dict[str, Any] = {
        "total_pooled_pence": total_pence,
        "entry_count": entry_count,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(rows)) < entry_count,
        "chain_ok": chain_ok,
        "broken_at": broken_at,
        "latest_anchor": (
            {
                "id": latest_anchor["id"],
                "entry_count": latest_anchor["entry_count"],
                "snapshot_sha256_prefix": latest_anchor["snapshot_sha256"][:16],
                "anchored_at": latest_anchor["anchored_at"].isoformat(),
            }
            if latest_anchor
            else None
        ),
        "last_entries": [
            {
                "id": str(r["id"]),
                "object_hash": r["object_hash"],
                "category": r["category"],
                "amount_pence": r["amount_pence"],
                "entry_hash_prefix": r["entry_hash"][:12] + "...",
                "previous_hash_prefix": r["previous_entry_hash"][:12] + "..."
                if r["previous_entry_hash"] != "GENESIS"
                else "GENESIS",
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ],
    }

    with _cache_lock:
        if len(_public_ledger_cache) > 128:
            _public_ledger_cache.clear()
        _public_ledger_cache[cache_key] = (now_mono, payload)

    return payload


@router.get("/public.csv")
async def public_ledger_csv(
    anchor_id: int | None = Query(None, ge=1),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Download the ledger as CSV (verified against signed anchor digest when anchor_id is given)."""
    if anchor_id is not None:
        anchor = await conn.fetchrow(
            "SELECT entry_count, snapshot_sha256 FROM ledger_anchors WHERE id = $1",
            anchor_id,
        )
        if anchor is None:
            raise HTTPException(404, "Anchor not found")
        rows = await conn.fetch(
            """SELECT id, object_hash, category, amount_pence,
                      settled_by_hash, previous_entry_hash, entry_hash, created_at
               FROM ledger_entries
               ORDER BY created_at ASC, id ASC
               LIMIT $1""",
            min(int(anchor["entry_count"]), 5000),
        )
        content = render_ledger_csv(rows).decode("utf-8")
        actual_sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if actual_sha != anchor["snapshot_sha256"]:
            raise HTTPException(
                500,
                detail={
                    "reason": "anchor_mismatch",
                    "message": "Recomputed CSV does not match the anchor's snapshot.",
                    "expected_prefix": anchor["snapshot_sha256"][:16],
                    "actual_prefix": actual_sha[:16],
                },
            )
        return Response(
            content=content,
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="mutual-circle-ledger-{anchor_id}.csv"',
                "X-Anchor-Match": "true",
            },
        )
    rows = await conn.fetch(
        "SELECT id, object_hash, category, amount_pence, settled_by_hash, "
        "previous_entry_hash, entry_hash, created_at "
        "FROM ledger_entries ORDER BY created_at ASC, id ASC LIMIT 5000"
    )
    content = render_ledger_csv(rows).decode("utf-8")
    return Response(
        content=content,
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="mutual-circle-ledger.csv"'
        },
    )

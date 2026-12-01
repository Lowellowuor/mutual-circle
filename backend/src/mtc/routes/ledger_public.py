"""Public ledger verification — no auth, proves the trust claim.

What this proves: the operator published exactly this snapshot of the
ledger at (or before) the signed anchor time. Anyone holding the anchor
HMAC key (the operator + named auditors under written agreement) can
confirm this. See docs/ledger-anchoring.md for the trust model.

What this does NOT prove: that the internal HMAC chain is unforgeable
by the operator (they hold the key), or that third parties without the
shared key can verify. Ed25519 upgrade path is documented.
"""
import hashlib
from typing import Sequence

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Response

from mtc.db.main import get_conn
from mtc.ledger.append import compute_entry_hash
from mtc.ledger.anchors import render_ledger_csv

router = APIRouter(prefix="/ledger", tags=["ledger-public"])


@router.get("/public")
async def public_ledger(
    limit: int = Query(20, ge=1, le=100),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Return aggregate stats + recent entries + live chain integrity check."""
    total_pence = await conn.fetchval(
        "SELECT COALESCE(SUM(amount_pence), 0) FROM ledger_entries"
    ) or 0
    entry_count = await conn.fetchval("SELECT COUNT(*) FROM ledger_entries") or 0

    rows = await conn.fetch(
        """SELECT id, object_hash, category, amount_pence, settled_by_hash,
                  previous_entry_hash, entry_hash, created_at
           FROM ledger_entries
           ORDER BY created_at DESC, id DESC
           LIMIT $1""",
        limit,
    )

    all_rows = await conn.fetch(
        "SELECT * FROM ledger_entries ORDER BY created_at ASC, id ASC"
    )
    chain_ok = True
    broken_at = None
    expected_prev = "GENESIS"
    for i, r in enumerate(all_rows):
        if r["previous_entry_hash"] != expected_prev:
            chain_ok = False
            broken_at = {"index": i, "reason": "chain break", "id": str(r["id"])}
            break
        try:
            recomputed = compute_entry_hash(
                r["previous_entry_hash"], r["object_hash"], r["category"],
                r["amount_pence"], r["settled_by_hash"],
            )
            if recomputed != r["entry_hash"]:
                chain_ok = False
                broken_at = {"index": i, "reason": "tamper detected", "id": str(r["id"])}
                break
        except Exception as exc:
            chain_ok = False
            broken_at = {"index": i, "reason": f"verify error: {exc}"}
            break
        expected_prev = r["entry_hash"]

    return {
        "total_pooled_pence": int(total_pence),
        "entry_count": int(entry_count),
        "chain_ok": chain_ok,
        "broken_at": broken_at,
        "last_entries": [
            {
                "id": str(r["id"]),
                "object_hash": r["object_hash"],
                "category": r["category"],
                "amount_pence": r["amount_pence"],
                "entry_hash_prefix": r["entry_hash"][:12] + "…",
                "previous_hash_prefix": r["previous_entry_hash"][:12] + "…"
                    if r["previous_entry_hash"] != "GENESIS" else "GENESIS",
                "created_at": r["created_at"].isoformat(),
            }
            for r in rows
        ],
    }


@router.get("/public.csv")
async def public_ledger_csv(
    anchor_id: int | None = Query(None, ge=1),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Download the ledger as CSV.

    Without anchor_id: returns the current full ledger.
    With anchor_id=N: returns the ledger as-of anchor N - the exact rows
    whose CSV bytes were hashed into that anchor's snapshot_sha256.
    Returns HTTP 500 (anchor_mismatch) if the recomputed SHA does not
    match the anchor digest, which signals that the underlying ledger has
    been altered since the anchor was published.
    """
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
            anchor["entry_count"],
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
                "Content-Disposition": (
                    f'attachment; filename="mutual-circle-ledger-{anchor_id}.csv"'
                ),
                "X-Anchor-Match": "true",
            },
        )
    rows = await conn.fetch(
        "SELECT id, object_hash, category, amount_pence, settled_by_hash, "
        "previous_entry_hash, entry_hash, created_at "
        "FROM ledger_entries ORDER BY created_at ASC, id ASC"
    )
    content = render_ledger_csv(rows).decode("utf-8")
    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="mutual-circle-ledger.csv"'},
    )

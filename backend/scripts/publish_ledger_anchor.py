"""Create and publish a signed public ledger snapshot.

Required environment:
  DATABASE_URL_MAIN        - Postgres connection string (read-only + ledger_anchors insert)
  LEDGER_ANCHOR_HMAC_KEY   - Base64-encoded >=32-byte HMAC secret
  LEDGER_ANCHOR_REPO_DIR   - Pre-configured clean local git checkout of anchor repo
  LEDGER_ANCHOR_REPO_URL   - Expected origin URL (prevents pushing to wrong repo)
"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import asyncpg

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from mtc.config import settings
from mtc.ledger.anchors import make_anchor, render_ledger_csv, sign_anchor


def git(repo: Path, *args: str, capture: bool = False):
    if capture:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            text=True,
            capture_output=True,
        ).stdout.strip()
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
    )


async def publish() -> None:
    if not settings.database_url_main:
        raise RuntimeError("DATABASE_URL_MAIN is not configured")
    repo_value = os.getenv("LEDGER_ANCHOR_REPO_DIR", "")
    if not repo_value:
        raise RuntimeError("LEDGER_ANCHOR_REPO_DIR is not configured")
    repo = Path(repo_value).resolve()
    if not (repo / ".git").exists():
        raise RuntimeError("LEDGER_ANCHOR_REPO_DIR must be a git checkout")
    if git(repo, "status", "--porcelain", capture=True):
        raise RuntimeError("anchor repository must be clean before publishing")
    remote = git(repo, "remote", "get-url", "origin", capture=True)
    expected_remote = os.getenv("LEDGER_ANCHOR_REPO_URL", "")
    if not expected_remote or remote != expected_remote:
        raise RuntimeError(
            "origin does not match the explicitly configured LEDGER_ANCHOR_REPO_URL"
        )

    conn = await asyncpg.connect(settings.database_url_main, statement_cache_size=0)
    try:
        async with conn.transaction():
            rows = await conn.fetch(
                "SELECT id, object_hash, category, amount_pence, previous_entry_hash, entry_hash, created_at "
                "FROM ledger_entries ORDER BY created_at ASC, id ASC"
            )
            ledger_csv = render_ledger_csv(rows)
            head_hash = rows[-1]["entry_hash"] if rows else "GENESIS"
            anchor = make_anchor(ledger_csv, entry_count=len(rows), head_hash=head_hash)
            anchored_at_dt = __import__("datetime").datetime.fromisoformat(
                anchor["anchored_at"]
            )
            signature, key_id = sign_anchor(anchor)
            row = await conn.fetchrow(
                """INSERT INTO ledger_anchors
                   (scheme, anchored_at, entry_count, head_hash, snapshot_sha256, signature, key_id)
                   VALUES ($1, $2, $3, $4, $5, $6, $7)
                   ON CONFLICT (snapshot_sha256, entry_count) DO UPDATE
                     SET snapshot_sha256 = EXCLUDED.snapshot_sha256
                   RETURNING id, scheme, anchored_at, entry_count, head_hash, snapshot_sha256, signature, key_id""",
                anchor["scheme"],
                anchored_at_dt,
                anchor["entry_count"],
                anchor["head_hash"],
                anchor["snapshot_sha256"],
                signature,
                key_id,
            )
    finally:
        await conn.close()

    # Preserve exact signed anchor object when newly inserted; if conflict
    # returned an existing anchor row, reconstruct its exact signed fields.
    signed_anchor = {
        "version": 1,
        "scheme": row["scheme"],
        "anchored_at": (
            anchor["anchored_at"]
            if row["signature"] == signature
            else row["anchored_at"].isoformat()
        ),
        "entry_count": int(row["entry_count"]),
        "head_hash": row["head_hash"],
        "snapshot_sha256": row["snapshot_sha256"],
    }
    document = {
        "anchor": signed_anchor,
        "signature": row["signature"],
        "key_id": row["key_id"],
    }
    target_dir = repo / "anchors"
    target_dir.mkdir(exist_ok=True)
    target = (
        target_dir / f"{int(row['entry_count']):012d}-{row['snapshot_sha256']}.json"
    )
    serialized = json.dumps(document, sort_keys=True, indent=2) + "\n"
    if target.exists() and target.read_text(encoding="utf-8") != serialized:
        raise RuntimeError(f"Refusing to overwrite an existing anchor: {target.name}")
    target.write_text(serialized, encoding="utf-8")

    verifier_source = BACKEND / "scripts" / "verify_ledger_anchor.py"
    verifier_target = repo / "verify_ledger_anchor.py"
    verifier_target.write_text(
        verifier_source.read_text(encoding="utf-8"), encoding="utf-8"
    )

    git(repo, "add", "--", str(target.relative_to(repo)), "verify_ledger_anchor.py")
    changed = git(repo, "status", "--porcelain", capture=True)
    if changed:
        git(
            repo,
            "-c",
            "user.name=Mutual Circle Anchor Bot",
            "-c",
            "user.email=anchors@users.noreply.github.com",
            "commit",
            "-m",
            f"Anchor ledger snapshot {row['snapshot_sha256']}",
        )
        git(repo, "push", "origin", "HEAD")
    print(f"Published anchor {row['snapshot_sha256']} ({row['entry_count']} entries)")


if __name__ == "__main__":
    asyncio.run(publish())

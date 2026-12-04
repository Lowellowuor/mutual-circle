"""End-to-end tests for publish_ledger_anchor.py against real DB + bare git repo."""

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from mtc.db.main import get_pool
from mtc.ledger.append import append_entry
from mtc.main import app

BACKEND = Path(__file__).resolve().parents[1]
PUBLISH_SCRIPT = BACKEND / "scripts" / "publish_ledger_anchor.py"
VERIFY_SCRIPT = BACKEND / "scripts" / "verify_ledger_anchor.py"
SECRET = b"z" * 32
KEY_B64 = base64.b64encode(SECRET).decode()


@pytest_asyncio.fixture
async def clean_ledger():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE ledger_anchors, ledger_postings, ledger_entries "
            "RESTART IDENTITY CASCADE"
        )
    yield


def _init_bare_and_clone(tmp_path: Path) -> tuple[Path, Path]:
    bare = tmp_path / "anchors-origin.git"
    bare.mkdir()
    subprocess.run(
        ["git", "init", "--bare", "--initial-branch=main", str(bare)],
        check=True,
        capture_output=True,
    )

    clone = tmp_path / "anchors-checkout"
    subprocess.run(
        ["git", "clone", str(bare), str(clone)], check=True, capture_output=True
    )
    subprocess.run(["git", "-C", str(clone), "config", "user.name", "Test"], check=True)
    subprocess.run(
        ["git", "-C", str(clone), "config", "user.email", "test@example.com"],
        check=True,
    )
    (clone / "README.md").write_text("# Anchors\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(clone), "add", "README.md"], check=True)
    subprocess.run(
        ["git", "-C", str(clone), "commit", "-m", "init"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(clone), "push", "-u", "origin", "main"],
        check=True,
        capture_output=True,
    )
    return bare, clone


async def test_publish_and_verify_end_to_end(tmp_path, clean_ledger):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await append_entry(
            conn,
            object_hash="obj-pub-1",
            category="utility",
            amount_pence=2500,
            settled_by_hash="s-pub-1",
        )
        await append_entry(
            conn,
            object_hash="obj-pub-2",
            category="school_fee",
            amount_pence=7500,
            settled_by_hash="s-pub-2",
        )

    bare, clone = _init_bare_and_clone(tmp_path)

    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND / "src")
    env["LEDGER_ANCHOR_HMAC_KEY"] = KEY_B64
    env["LEDGER_ANCHOR_REPO_DIR"] = str(clone)
    env["LEDGER_ANCHOR_REPO_URL"] = str(bare)

    pub_res = subprocess.run(  # noqa: ASYNC221
        [sys.executable, str(PUBLISH_SCRIPT)],
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert pub_res.returncode == 0, f"stdout={pub_res.stdout}\nstderr={pub_res.stderr}"
    assert "Published anchor" in pub_res.stdout

    # Confirm commit reached bare origin and contains anchor JSON + verifier
    anchor_files = list((clone / "anchors").glob("000000000002-*.json"))
    assert len(anchor_files) == 1
    assert (clone / "verify_ledger_anchor.py").exists()

    doc = json.loads(anchor_files[0].read_text(encoding="utf-8"))
    assert doc["anchor"]["scheme"] == "hmac-v1"
    assert doc["anchor"]["entry_count"] == 2

    # Fetch CSV as-of anchor 1 from live public route and verify with published verifier
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        anchors_resp = await client.get("/ledger/anchors")
        assert anchors_resp.status_code == 200
        anchor_id = anchors_resp.json()["anchors"][0]["id"]

        csv_resp = await client.get(f"/ledger/public.csv?anchor_id={anchor_id}")
        assert csv_resp.status_code == 200
        assert csv_resp.headers.get("X-Anchor-Match") == "true"

    csv_path = tmp_path / "verified.csv"
    csv_path.write_bytes(csv_resp.content)

    ver_res = subprocess.run(  # noqa: ASYNC221
        [
            sys.executable,
            str(clone / "verify_ledger_anchor.py"),
            str(anchor_files[0]),
            str(csv_path),
            KEY_B64,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert ver_res.returncode == 0, f"stdout={ver_res.stdout}\nstderr={ver_res.stderr}"
    assert "OK: signature valid; 2 entries;" in ver_res.stdout


async def test_publish_refuses_mismatched_remote(tmp_path, clean_ledger):
    _, clone = _init_bare_and_clone(tmp_path)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND / "src")
    env["LEDGER_ANCHOR_HMAC_KEY"] = KEY_B64
    env["LEDGER_ANCHOR_REPO_DIR"] = str(clone)
    env["LEDGER_ANCHOR_REPO_URL"] = "https://github.com/wrong/repo.git"

    pub_res = subprocess.run(  # noqa: ASYNC221
        [sys.executable, str(PUBLISH_SCRIPT)],
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert pub_res.returncode != 0
    assert "LEDGER_ANCHOR_REPO_URL" in pub_res.stderr

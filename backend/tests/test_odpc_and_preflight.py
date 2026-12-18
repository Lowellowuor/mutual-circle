import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "scripts"))

from preflight_check import run_preflight_checks

from mtc.db.main import get_pool
from mtc.main import app
from mtc.tokens.hmac import issue_token
from mtc.workers.outbox_worker import run_maintenance_jobs


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def clean_p9():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "TRUNCATE requests, notifications, household_declarations, match_interests, vouchers RESTART IDENTITY CASCADE"
        )
    yield


@pytest.mark.asyncio
async def test_odpc_subject_export_and_erasure_lifecycle(client, clean_p9):
    pool = await get_pool()
    tok = issue_token("+254700888999")
    headers = {"X-Token": tok}

    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO household_declarations (token_hash, household_size) VALUES ($1, 4)",
            tok,
        )
        req_id = await conn.fetchval(
            """INSERT INTO requests (token_hash, type, category, amount_pence, metadata, tier, status)
               VALUES ($1, 'pool', 'utility', 50000, '{"raw_object_id": "12345678"}'::jsonb, 1, 'collected')
               RETURNING id""",
            tok,
        )
        await conn.execute(
            """INSERT INTO notifications (token_hash, request_id, template, content)
               VALUES ($1, $2, 'pool_collected', 'Paid')""",
            tok,
            req_id,
        )

    # 1. ODPC Right of Access (/privacy/export)
    exp = await client.get("/privacy/export", headers=headers)
    assert exp.status_code == 200
    body = exp.json()
    assert body["household"]["household_size"] == 4
    assert len(body["requests"]) == 1
    assert len(body["notifications"]) == 1

    # 2. ODPC Right to Erasure (/privacy/erase)
    erased = await client.post("/privacy/erase", headers=headers)
    assert erased.status_code == 200
    assert erased.json()["erased_notifications"] == 1
    assert erased.json()["erased_household"] == 1
    assert erased.json()["anonymized_requests"] == 1

    # Subsequent export returns empty mutable data
    exp_after = await client.get("/privacy/export", headers=headers)
    assert exp_after.json()["household"] is None
    assert exp_after.json()["requests"] == []
    assert exp_after.json()["notifications"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["verified", "disbursing", "submitted_to_partner"])
async def test_odpc_erasure_blocked_while_request_in_flight(client, clean_p9, status):
    pool = await get_pool()
    tok = issue_token("+254700888111")
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO requests (token_hash, type, category, amount_pence, tier, status)
               VALUES ($1, 'pool', 'utility', 50000, 1, $2)""",
            tok,
            status,
        )

    res = await client.post("/privacy/erase", headers={"X-Token": tok})
    assert res.status_code == 409


@pytest.mark.asyncio
async def test_maintenance_job_purges_expired_evidence_files(tmp_path):
    old_file = tmp_path / "stale_bill.jpg"
    fresh_file = tmp_path / "fresh_bill.jpg"
    old_file.write_bytes(b"old")
    fresh_file.write_bytes(b"fresh")

    stale_ts = time.time() - (45 * 86400)
    os.utime(old_file, (stale_ts, stale_ts))

    pool = await get_pool()
    with (
        patch("mtc.workers.outbox_worker.settings.evidence_storage_dir", str(tmp_path)),
        patch("mtc.workers.outbox_worker.settings.evidence_retention_days", 30),
    ):
        async with pool.acquire() as conn:
            summary = await run_maintenance_jobs(conn)
            assert summary["purged_evidence_files"] == 1

    assert not old_file.exists()
    assert fresh_file.exists()


def test_preflight_validator_blocks_weak_and_passes_production():
    bad_errors = run_preflight_checks({"ENVIRONMENT": "development"})
    assert len(bad_errors) >= 5

    valid_env = {
        "ENVIRONMENT": "production",
        "JWT_SECRET": "a" * 64,
        "LEDGER_HMAC_KEY": "b" * 64,
        "TOKEN_HMAC_KEY_CURRENT": "c" * 64,
        "PARTNER_HMAC_KEY": "d" * 64,
        "CHUI_WEBHOOK_SECRET": "e" * 64,
        "PAYSTACK_SECRET_KEY": "sk_live_" + ("f" * 40),
        "AT_API_KEY": "g" * 48,
        "AT_ENVIRONMENT": "production",
        "DATABASE_URL_MAIN": "postgresql://user:pass@ep-cool.neon.tech/mtc?sslmode=require",
        "STAFF_ENROL_ID": "ENROL-PROD-01",
        "STAFF_ENROL_PIN_HASH": "$2b$12$abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNO",
        "STAFF_FULF_ID": "FULF-PROD-01",
        "STAFF_FULF_PIN_HASH": "$2b$12$abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNP",
        "STAFF_AUDIT_ID": "AUDIT-PROD-01",
        "STAFF_AUDIT_PIN_HASH": "$2b$12$abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNQ",
    }
    assert run_preflight_checks(valid_env) == []

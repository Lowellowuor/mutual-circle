"""P12 verification: locker-scoped PINs (no cross-locker collision), magic-byte + streaming cap + encrypted evidence, and non-blocking bcrypt."""

import pytest
from httpx import ASGITransport, AsyncClient

from mtc.auth.partner_signing import sign_partner_key
from mtc.config import settings
from mtc.db.main import get_pool
from mtc.main import app
from mtc.passwords import hash_secret, verify_secret
from mtc.storage import evidence as evidence_storage
from mtc.tokens.hmac import issue_token


@pytest.mark.asyncio
async def test_locker_callback_is_scoped_by_locker_and_uses_6_digit_pin(monkeypatch):
    monkeypatch.setattr(
        settings, "partner_hmac_key", "test-partner-hmac-key-32-chars-minimum!!"
    )
    issue_token("+254799887766")
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM pin_lockouts")
        await conn.execute(
            "DELETE FROM partners WHERE id = '11111111-1111-1111-1111-111111111111'"
        )
        await conn.execute(
            """INSERT INTO partners (id, name, type, api_key, active)
               VALUES ('11111111-1111-1111-1111-111111111111', 'Chui Lockers', 'retail', 'chui-test-key', TRUE)"""
        )
        pin_hash = await hash_secret("741852")
        req_id = await conn.fetchval(
            """INSERT INTO requests (token_hash, type, category, metadata, tier, status, pin_last4)
               VALUES ('tok-locker-test', 'swap', 'swap_bundle',
                       jsonb_build_object('location', 'Kibera Hub', 'locker_id', 'KIB-01', 'pin_hash', $1::text),
                       1, 'reserved', '1852')
               RETURNING id""",
            pin_hash,
        )

    signed = sign_partner_key("chui-test-key")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Wrong locker ID with the SAME valid 6-digit PIN must be rejected (no cross-locker collision)
        wrong_locker = await client.post(
            "/api/v1/locker/collection-callback",
            headers={"X-Partner-Key": signed},
            json={"locker_id": "MAT-99", "pin": "741852"},
        )
        assert wrong_locker.status_code == 404

        # Matching locker ID + 6-digit PIN succeeds
        right_locker = await client.post(
            "/api/v1/locker/collection-callback",
            headers={"X-Partner-Key": signed},
            json={"locker_id": "KIB-01", "pin": "741852"},
        )
        assert right_locker.status_code == 200
        assert right_locker.json()["request_id"] == str(req_id)


@pytest.mark.asyncio
async def test_evidence_upload_enforces_magic_bytes_streaming_cap_and_encryption(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(evidence_storage, "_EVIDENCE_DIR", tmp_path)
    monkeypatch.setattr(settings, "evidence_max_size_mb", 1)
    tok = issue_token("+254799887766")
    pool = await get_pool()
    async with pool.acquire() as conn:
        req_id = await conn.fetchval(
            """INSERT INTO requests (token_hash, type, category, hashed_object_id, amount_pence, tier, status)
               VALUES ($1, 'pool', 'utility', '12345678', 50000, 2, 'pending_evidence')
               RETURNING id""",
            tok,
        )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Spoofed Content-Type: image/jpeg with executable MZ header must be rejected (415)
        fake_exe = b"MZ" + (b"\x00" * 2048)
        bad_magic = await client.post(
            f"/api/v1/requests/pool/{req_id}/evidence",
            headers={"X-Token": tok},
            files={"file": ("bill.jpg", fake_exe, "image/jpeg")},
        )
        assert bad_magic.status_code == 415

        # 2. Oversized file (> 1 MB) rejected while streaming (413)
        oversized = b"\xff\xd8\xff\xe0" + (b"A" * (1024 * 1024 + 4096))
        too_big = await client.post(
            f"/api/v1/requests/pool/{req_id}/evidence",
            headers={"X-Token": tok},
            files={"file": ("big.jpg", oversized, "image/jpeg")},
        )
        assert too_big.status_code == 413

        # 3. Genuine JPEG passes, is stored encrypted on disk, and decrypts cleanly on GET
        real_jpeg = b"\xff\xd8\xff\xe0" + (b"JFIF_PAYLOAD_" * 200)
        ok = await client.post(
            f"/api/v1/requests/pool/{req_id}/evidence",
            headers={"X-Token": tok},
            files={"file": ("receipt.jpg", real_jpeg, "image/jpeg")},
        )
        assert ok.status_code == 200
        fname = ok.json()["filename"]
        assert fname.endswith(".jpg.enc")

        on_disk = (tmp_path / fname).read_bytes()
        assert b"JFIF_PAYLOAD_" not in on_disk

        fetched = await client.get(
            f"/api/v1/requests/pool/{req_id}/evidence",
            headers={"X-Token": tok},
        )
        assert fetched.status_code == 200
        assert fetched.content == real_jpeg


@pytest.mark.asyncio
async def test_async_bcrypt_thread_offload():
    hashed = await hash_secret("987654")
    assert await verify_secret("987654", hashed) is True
    assert await verify_secret("000000", hashed) is False

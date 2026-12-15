"""Evidence from upload storage to the reviewer's screen, with a real PDF."""

from pathlib import Path

import pytest

from mtc.storage import evidence
from tests.console_helpers import client, conn, make_person, make_request, sign_in

__all__ = ["client", "conn"]  # pytest fixtures
PDF = (Path(__file__).parent / "fixtures" / "bill.pdf").read_bytes()


@pytest.fixture(autouse=True)
def _own_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "_EVIDENCE_DIR", tmp_path)


async def test_pdf_reaches_the_auditor_intact(conn, client, tmp_path):
    rid = await make_request(conn, amount=900_000, tier=3, status="pending_check")
    name = evidence.store_encrypted_evidence(rid, ".pdf", PDF)
    assert PDF not in (tmp_path / name).read_bytes()  # encrypted on disk
    await conn.execute(
        "UPDATE requests SET evidence_photo_path = $2, evidence_submitted_at = now() WHERE id = $1",
        rid,
        name,
    )
    auditor = await make_person(conn, "audit")
    await sign_in(conn, client, auditor)
    assert (await client.get(f"/console/requests/{rid}")).json()["has_evidence"]
    r = await client.get(f"/audit/evidence/{rid}/photo")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content == PDF
    assert await conn.fetchval(
        "SELECT actor_id FROM audit_log WHERE action = $1", f"Viewed evidence for {rid}"
    ) == auditor.id


async def test_only_audit_opens_evidence(conn, client):
    rid = await make_request(conn, status="pending_check")
    await sign_in(conn, client, await make_person(conn, "admin", "fulfilment"))
    assert (await client.get(f"/audit/evidence/{rid}/photo")).status_code == 403

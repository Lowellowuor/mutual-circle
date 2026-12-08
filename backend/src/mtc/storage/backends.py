"""Storage backends: local disk or S3-compatible bucket.

Sibling to storage/evidence.py (encryption + magic bytes) and
storage/__init__.py. Transport only — where bytes live.
"""
from __future__ import annotations

import logging
import secrets
from pathlib import Path
from typing import Protocol

from mtc.config import settings

logger = logging.getLogger(__name__)


class EvidenceBackend(Protocol):
    def upload(self, data: bytes, key: str) -> str: ...
    def signed_url(self, key: str, expires_in: int = 300) -> str: ...
    def delete(self, key: str) -> None: ...


def make_storage_key(request_id: str, suffix: str = "bin") -> str:
    ext = (suffix or "bin").lstrip(".").lower()
    if not ext.isalnum() or len(ext) > 5:
        ext = "bin"
    return f"evidence/{request_id}/{secrets.token_hex(8)}.{ext}"


class LocalBackend:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
    def upload(self, data: bytes, key: str) -> str:
        target = self.root / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return key
    def signed_url(self, key: str, expires_in: int = 300) -> str:
        return f"file://{(self.root / key).resolve()}"
    def delete(self, key: str) -> None:
        target = self.root / key
        if target.exists():
            target.unlink()


class S3Backend:
    def __init__(self, client, bucket: str):
        self.client = client
        self.bucket = bucket
    def upload(self, data: bytes, key: str) -> str:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data,
                               ContentType="application/octet-stream")
        return key
    def signed_url(self, key: str, expires_in: int = 300) -> str:
        return self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_in)
    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


def get_backend() -> EvidenceBackend:
    backend = (settings.evidence_storage_backend or "local").strip().lower()
    if backend == "local":
        return LocalBackend(Path(settings.evidence_storage_dir))
    if backend == "s3":
        for n, v in [("EVIDENCE_S3_BUCKET", settings.evidence_s3_bucket),
                     ("EVIDENCE_S3_ACCESS_KEY", settings.evidence_s3_access_key),
                     ("EVIDENCE_S3_SECRET_KEY", settings.evidence_s3_secret_key)]:
            if not v:
                raise RuntimeError(f"s3 but {n} missing")
        import boto3
        client = boto3.client("s3",
            endpoint_url=settings.evidence_s3_endpoint_url or None,
            aws_access_key_id=settings.evidence_s3_access_key,
            aws_secret_access_key=settings.evidence_s3_secret_key,
            region_name=settings.evidence_s3_region or "auto")
        return S3Backend(client, settings.evidence_s3_bucket)
    raise RuntimeError(f"Unknown backend: {backend}")
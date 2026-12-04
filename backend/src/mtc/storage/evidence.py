"""Streaming, magic-byte-validated, encrypted-at-rest evidence storage."""

import base64
import hashlib
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, UploadFile

from mtc.config import settings

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_EVIDENCE_DIR = _BACKEND_ROOT / settings.evidence_storage_dir

_MAGIC_SIGNATURES: list[tuple[bytes, str, str]] = [
    (b"\xff\xd8\xff", ".jpg", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", ".png", "image/png"),
    (b"%PDF-", ".pdf", "application/pdf"),
]


def _fernet() -> Fernet:
    raw = (
        settings.messaging_encryption_key
        or settings.jwt_secret
        or "dev-evidence-fallback-key"
    ).encode("utf-8")
    digest = hashlib.sha256(raw).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def detect_magic_type(header: bytes) -> tuple[str, str] | None:
    for sig, ext, mime in _MAGIC_SIGNATURES:
        if header.startswith(sig):
            return ext, mime
    return None


async def read_and_validate_evidence(file: UploadFile) -> tuple[bytes, str, str]:
    """Stream upload in 64 KiB chunks, enforcing max size before buffering and inspecting magic bytes."""
    max_bytes = settings.evidence_max_size_mb * 1024 * 1024
    chunks: list[bytes] = []
    total = 0

    while True:
        chunk = await file.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                413,
                f"File too large (> {max_bytes} bytes / {settings.evidence_max_size_mb} MB).",
            )
        chunks.append(chunk)

    if total < 1024:
        raise HTTPException(400, "File too small -- likely empty or corrupt")

    data = b"".join(chunks)
    detected = detect_magic_type(data[:16])
    if detected is None:
        raise HTTPException(
            415,
            "Invalid file signature. Only genuine JPEG, PNG, or PDF files are accepted.",
        )
    ext, real_mime = detected
    return data, ext, real_mime


def store_encrypted_evidence(request_id: str, ext: str, plaintext: bytes) -> str:
    """Encrypt evidence bytes with Fernet and write to configured evidence directory."""
    _EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{request_id}{ext}.enc"
    ciphertext = _fernet().encrypt(plaintext)
    (_EVIDENCE_DIR / filename).write_bytes(ciphertext)
    return filename


def load_decrypted_evidence(filename: str) -> tuple[bytes, str]:
    """Read and decrypt evidence bytes; supports legacy unencrypted files transparently."""
    full_path = _EVIDENCE_DIR / filename
    if not full_path.exists():
        raise FileNotFoundError(filename)
    raw = full_path.read_bytes()
    if filename.endswith(".enc"):
        try:
            data = _fernet().decrypt(raw)
        except InvalidToken as exc:
            raise ValueError("Evidence decryption failed") from exc
    else:
        data = raw

    detected = detect_magic_type(data[:16])
    media_type = detected[1] if detected else "application/octet-stream"
    return data, media_type

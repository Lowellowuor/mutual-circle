"""Staff credentials — bcrypt-verified. DB-backed with env fallback."""
import logging
from dataclasses import dataclass

import bcrypt
from fastapi import HTTPException

from mtc.auth import staff_db
from mtc.config import settings
from mtc.passwords import verify_secret, verify_secret_sync

logger = logging.getLogger(__name__)


def require_legacy_logins() -> None:
    """Shared-ID logins exist for development and test only."""
    if not settings.legacy_staff_logins_allowed():
        raise HTTPException(
            403, "Shared staff logins are disabled here. Sign in to the staff console."
        )


@dataclass
class StaffCredential:
    role: str
    staff_id: str
    pin_hash: str

def get_credential_for_role(role: str) -> StaffCredential | None:
    if role == "enrolment":
        return StaffCredential(role, settings.staff_enrol_id, settings.staff_enrol_pin_hash)
    if role == "fulfilment":
        return StaffCredential(role, settings.staff_fulf_id, settings.staff_fulf_pin_hash)
    if role == "audit":
        return StaffCredential(role, settings.staff_audit_id, settings.staff_audit_pin_hash)
    return None

def verify_pin(plain_pin: str, pin_hash: str) -> bool:
    if not pin_hash:
        return False
    try:
        return verify_secret_sync(plain_pin, pin_hash)
    except (ValueError, TypeError):
        return False

def hash_pin(plain_pin: str) -> str:
    return bcrypt.hashpw(plain_pin.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

async def authenticate(conn, role: str, staff_id: str, pin: str) -> StaffCredential | None:
    if not settings.legacy_staff_logins_allowed():
        return None

    # 1. Try Database first
    row = await staff_db.get_staff_by_id(conn, staff_id)
    if row:
        if row["role"] != role:
            return None
        if not row["active"]:
            return None
        if not await verify_secret(pin, row["pin_hash"]):
            return None
        return StaffCredential(row["role"], row["staff_id"], row["pin_hash"])
        
    # 2. Fallback to Env Vars (and auto-migrate if successful)
    cred = get_credential_for_role(role)
    if cred is None:
        return None
    if cred.staff_id.upper() != staff_id.strip().upper():
        return None
    if not await verify_secret(pin, cred.pin_hash):
        return None
        
    # Successful legacy login -> migrate to DB
    try:
        await staff_db.create_staff(
            conn, 
            staff_id=cred.staff_id, 
            name=cred.staff_id, 
            role=cred.role, 
            pin_hash=cred.pin_hash
        )
        logger.info(f"Auto-migrated legacy staff {cred.staff_id} to DB")
    except Exception as e:
        logger.warning(f"Failed to auto-migrate legacy staff {cred.staff_id}: {e}")
        
    return cred

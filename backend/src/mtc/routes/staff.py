"""Legacy shared-ID staff login (ID + PIN), for development and test only.

People sign in to the staff console with their own account instead; see
routes/console_auth.py.
"""

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from mtc.audit.log import append_audit
from mtc.auth.deps import get_current_session
from mtc.auth.lockout import check_lockout, clear_failures, record_failure
from mtc.auth.session import create_session, revoke_session
from mtc.auth.staff import authenticate, require_legacy_logins
from mtc.auth.totp import (
    build_provisioning_uri,
    generate_totp_secret,
    verify_totp_code,
)
from mtc.db.main import get_conn
from mtc.utils.client_ip import get_client_ip, ip_group

router = APIRouter(prefix="/staff", tags=["staff"])


class LoginBody(BaseModel):
    role: str = Field(..., pattern="^(enrolment|fulfilment|audit)$")
    staff_id: str = Field(..., min_length=1, max_length=32)
    pin: str = Field(..., min_length=4, max_length=16)
    totp_code: str | None = Field(None, min_length=6, max_length=6)


class MfaVerifyBody(BaseModel):
    totp_code: str = Field(..., min_length=6, max_length=6)


@router.post("/login")
async def login(
    body: LoginBody,
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
):
    require_legacy_logins()
    ip_scope = f"staff_login_ip:{ip_group(get_client_ip(request))}"
    id_scope = f"staff_login_id:{body.staff_id.strip().upper()}"
    await check_lockout(conn, ip_scope)
    await check_lockout(conn, id_scope)

    cred = await authenticate(conn, body.role, body.staff_id, body.pin)
    if cred is None:
        await record_failure(conn, ip_scope)
        await record_failure(conn, id_scope)
        raise HTTPException(401, "Invalid credentials")

    mfa_row = await conn.fetchrow(
        "SELECT totp_secret, enabled, last_used_step FROM staff_mfa WHERE staff_id = $1",
        cred.staff_id,
    )
    mfa_verified = False
    if mfa_row and mfa_row["enabled"]:
        if not body.totp_code:
            await record_failure(conn, id_scope)
            raise HTTPException(401, "MFA code required")
        matched_step = verify_totp_code(
            mfa_row["totp_secret"],
            body.totp_code,
            last_used_step=mfa_row["last_used_step"],
        )
        if matched_step is None:
            await record_failure(conn, id_scope)
            raise HTTPException(401, "Invalid or replayed MFA code")
        await conn.execute(
            "UPDATE staff_mfa SET last_used_step = $2 WHERE staff_id = $1",
            cred.staff_id,
            matched_step,
        )
        mfa_verified = True

    await clear_failures(conn, ip_scope, id_scope)

    session = await create_session(
        conn, staff_id=cred.staff_id, role=cred.role, mfa_verified=mfa_verified
    )
    await append_audit(
        conn,
        actor_role=cred.role,
        actor_id=cred.staff_id,
        action="Logged in" + (" (MFA)" if mfa_verified else ""),
        target_hash="system",
    )
    return session


@router.post("/mfa/enroll")
async def mfa_enroll(
    session: dict = Depends(get_current_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Generate a new TOTP secret for the authenticated staff member (pending verification)."""
    require_legacy_logins()
    staff_id = session["staff_id"]
    existing = await conn.fetchrow(
        "SELECT enabled FROM staff_mfa WHERE staff_id = $1", staff_id
    )
    if existing and existing["enabled"]:
        raise HTTPException(409, "MFA is already enabled for this staff account")

    secret = generate_totp_secret()
    await conn.execute(
        """INSERT INTO staff_mfa (staff_id, totp_secret, enabled, last_used_step, enrolled_at)
           VALUES ($1, $2, FALSE, NULL, now())
           ON CONFLICT (staff_id) DO UPDATE
             SET totp_secret = EXCLUDED.totp_secret,
                 enabled = FALSE,
                 last_used_step = NULL,
                 enrolled_at = now()""",
        staff_id,
        secret,
    )
    return {
        "staff_id": staff_id,
        "secret": secret,
        "provisioning_uri": build_provisioning_uri(secret=secret, staff_id=staff_id),
    }


@router.post("/mfa/verify")
async def mfa_verify(
    body: MfaVerifyBody,
    session: dict = Depends(get_current_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Confirm TOTP setup with a valid 6-digit code and activate MFA enforcement."""
    require_legacy_logins()
    staff_id = session["staff_id"]
    row = await conn.fetchrow(
        "SELECT totp_secret, last_used_step FROM staff_mfa WHERE staff_id = $1",
        staff_id,
    )
    if row is None:
        raise HTTPException(404, "MFA enrollment not started")

    matched_step = verify_totp_code(
        row["totp_secret"],
        body.totp_code,
        last_used_step=row["last_used_step"],
    )
    if matched_step is None:
        raise HTTPException(401, "Invalid TOTP code")

    await conn.execute(
        "UPDATE staff_mfa SET enabled = TRUE, last_used_step = $2 WHERE staff_id = $1",
        staff_id,
        matched_step,
    )
    await conn.execute(
        "UPDATE staff_sessions SET mfa_verified = TRUE WHERE id = $1",
        session["session_id"],
    )
    await append_audit(
        conn,
        actor_role=session["role"],
        actor_id=staff_id,
        action="Enabled TOTP MFA",
        target_hash="system",
    )
    return {"ok": True, "mfa_enabled": True}


@router.post("/logout")
async def logout(
    session: dict = Depends(get_current_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    await revoke_session(conn, session["session_id"])
    await append_audit(
        conn,
        actor_role=session["role"],
        actor_id=session["staff_id"],
        action="Logged out",
        target_hash="system",
    )
    return {"ok": True}


@router.get("/session")
async def current_session(session: dict = Depends(get_current_session)):
    return session

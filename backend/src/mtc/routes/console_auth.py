"""Staff console: sign-in, invitation links and "my account"."""

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Self, TypeVar
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, model_validator

from mtc.audit.log import append_audit
from mtc.auth import accounts, console_session, recovery_codes, sms_codes
from mtc.auth.deps import check_origin, get_console_session
from mtc.auth.lockout import check_lockout, clear_failures, record_failure
from mtc.db.main import get_conn
from mtc.passwords import hash_secret, verify_secret
from mtc.rate_limit.counter import RateLimitExceeded, check_ip_rate_limit
from mtc.sms.service import send_sms
from mtc.utils.client_ip import get_client_ip, ip_group

router = APIRouter(
    prefix="/console", tags=["console-auth"], dependencies=[Depends(check_origin)]
)

T = TypeVar("T")
Password = Annotated[str, Field(min_length=1, max_length=200)]
TotpCode = Annotated[str, Field(pattern=r"^\d{6}$")]
LinkToken = Annotated[str, Field(min_length=20, max_length=100)]


def _http(exc: accounts.AccountError) -> HTTPException:
    return HTTPException(exc.status, exc.reason)


def _profile(session: dict, cookie: str) -> dict:
    return {
        "account": {
            "id": session["account_id"],
            "display_name": session["display_name"],
            "roles": session["roles"],
        },
        "csrf_token": console_session.csrf_token_for(cookie),
        "expires_at": session["expires_at"],
        "idle_minutes": console_session.IDLE_MINUTES,
    }


class LoginBody(BaseModel):
    identifier: str = Field(..., min_length=3, max_length=254)
    password: Password
    totp_code: TotpCode | None = None
    recovery_code: str | None = Field(None, min_length=8, max_length=40)
    sms_code: TotpCode | None = None

    @model_validator(mode="after")
    def _one_second_factor(self) -> Self:
        given = [self.totp_code, self.recovery_code, self.sms_code]
        if sum(v is not None for v in given) != 1:
            raise ValueError("Send one sign-in code")
        return self


@router.post("/auth/login")
async def login(
    body: LoginBody,
    request: Request,
    response: Response,
    conn: asyncpg.Connection = Depends(get_conn),
):
    ip = get_client_ip(request)
    scopes = (
        f"console_login_ip:{ip_group(ip)}",
        f"console_login_id:{accounts.lockout_name(body.identifier)}",
    )
    for scope in scopes:
        await check_lockout(conn, scope)

    cookie, codes_left = "", None
    session: dict | None = None
    async with conn.transaction():
        account = await accounts.authenticate(
            conn,
            body.identifier,
            body.password,
            body.totp_code,
            body.recovery_code,
            sms_code=body.sms_code,
        )
        if account is not None:
            cookie = await console_session.create(
                conn,
                account_id=str(account["id"]),
                roles=list(account["roles"]),
                ip_address=ip,
                user_agent=request.headers.get("user-agent"),
            )
            session = await console_session.verify(conn, cookie)
            if session is None:
                raise RuntimeError("A new console session did not verify")
            if body.recovery_code is not None:
                codes_left = await recovery_codes.left(conn, session["account_id"])
            await append_audit(
                conn,
                actor_role=session["role"],
                actor_id=session["staff_id"],
                action="Signed in to the console"
                if codes_left is None
                else "Signed in with a recovery code",
                target_hash=session["staff_id"],
                metadata=None
                if codes_left is None
                else {"recovery_codes_left": codes_left},
            )
    if session is None:
        for scope in scopes:
            await record_failure(conn, scope)
        raise HTTPException(401, "Those sign-in details are not right")
    await clear_failures(conn, *scopes)
    console_session.set_cookie(response, cookie)
    return {**_profile(session, cookie), "recovery_codes_left": codes_left}


@router.get("/auth/session")
async def current_session(
    request: Request, session: dict = Depends(get_console_session)
):
    return _profile(session, request.cookies[console_session.COOKIE_NAME])


@router.post("/auth/logout")
async def logout(
    response: Response,
    session: dict = Depends(get_console_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    await conn.execute(
        "UPDATE staff_sessions SET revoked_at = now() WHERE id = $1", session["session_id"]
    )
    await append_audit(
        conn,
        actor_role=session["role"],
        actor_id=session["staff_id"],
        action="Signed out of the console",
        target_hash=session["staff_id"],
    )
    console_session.clear_cookie(response)
    return {"ok": True}


# ── Invitation and authenticator-reset links ───────────────────────────────


class LinkBody(BaseModel):
    token: LinkToken


class StartSetupBody(LinkBody):
    password: Password


class FinishSetupBody(LinkBody):
    totp_code: TotpCode


@router.post("/invites/lookup")
async def lookup_invite(
    body: LinkBody, conn: asyncpg.Connection = Depends(get_conn)
):
    try:
        return await accounts.describe_link(conn, body.token)
    except accounts.AccountError as exc:
        raise _http(exc) from exc


async def _guarded(
    conn: asyncpg.Connection, token: str, step: Callable[[], Awaitable[T]]
) -> T:
    """Run one setup step, counting wrong passwords and codes against the link."""
    scope = f"console_link:{console_session.digest(token)[:32]}"
    await check_lockout(conn, scope)
    try:
        return await step()
    except accounts.AccountError as exc:
        if exc.status == 401:
            await record_failure(conn, scope)
        raise _http(exc) from exc


@router.post("/invites/start")
async def start_invite(
    body: StartSetupBody, conn: asyncpg.Connection = Depends(get_conn)
):
    """Set the password and receive the authenticator secret, shown once."""
    return await _guarded(
        conn, body.token, lambda: accounts.start_setup(conn, body.token, body.password)
    )


@router.post("/invites/confirm")
async def confirm_invite(
    body: FinishSetupBody, conn: asyncpg.Connection = Depends(get_conn)
):
    """Prove the authenticator works. Only now does the account become active.

    The reply holds the recovery codes, shown once.
    """
    codes = await _guarded(
        conn, body.token, lambda: accounts.finish_setup(conn, body.token, body.totp_code)
    )
    return {"ok": True, "recovery_codes": codes}


# ── My account ─────────────────────────────────────────────────────────────


@router.get("/me")
async def my_account(
    session: dict = Depends(get_console_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    row = await conn.fetchrow(
        """SELECT display_name, email, phone, roles, password_changed_at, last_login_at
           FROM staff_accounts WHERE id = $1""",
        session["account_id"],
    )
    sessions = await console_session.list_active(conn, session["account_id"])
    return {
        "id": session["account_id"],
        "display_name": row["display_name"],
        "email": row["email"],
        "phone": row["phone"],
        "roles": list(row["roles"]),
        "password_changed_at": row["password_changed_at"].isoformat(),
        "recovery_codes_left": await recovery_codes.left(conn, session["account_id"]),
        "sessions": [
            {
                "id": str(s["id"]),
                "current": str(s["id"]) == session["session_id"],
                "created_at": s["created_at"].isoformat(),
                "last_seen_at": s["last_seen_at"].isoformat(),
                "ip_address": s["ip_address"],
                "user_agent": s["user_agent"],
            }
            for s in sessions
        ],
    }


class ChangePasswordBody(BaseModel):
    current_password: Password
    new_password: Password


@router.post("/me/password")
async def change_my_password(
    body: ChangePasswordBody,
    session: dict = Depends(get_console_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    scope = f"console_reauth:{session['account_id']}"
    await check_lockout(conn, scope)
    try:
        changed = await accounts.change_password(
            conn, session, current=body.current_password, new=body.new_password
        )
    except accounts.AccountError as exc:
        raise _http(exc) from exc
    if not changed:
        await record_failure(conn, scope)
        # 403, not 401: the session itself is still good.
        raise HTTPException(403, "Your current password is not right")
    await clear_failures(conn, scope)
    return {"ok": True}


class RegenerateCodesBody(BaseModel):
    password: Password
    totp_code: TotpCode


@router.post("/me/recovery-codes")
async def regenerate_my_recovery_codes(
    body: RegenerateCodesBody,
    session: dict = Depends(get_console_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Replace every recovery code. The new set is shown once."""
    scope = f"console_reauth:{session['account_id']}"
    await check_lockout(conn, scope)
    codes = await accounts.regenerate_recovery_codes(
        conn, session, password=body.password, totp_code=body.totp_code
    )
    if codes is None:
        await record_failure(conn, scope)
        raise HTTPException(403, "Your password or authenticator code is not right")
    await clear_failures(conn, scope)
    return {"recovery_codes": codes}


@router.delete("/me/sessions/{session_id}")
async def end_my_session(
    session_id: UUID,
    session: dict = Depends(get_console_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    ended = await conn.fetchval(
        """UPDATE staff_sessions SET revoked_at = now()
           WHERE id = $1 AND account_id = $2 AND revoked_at IS NULL RETURNING TRUE""",
        session_id,
        session["account_id"],
    )
    if not ended:
        raise HTTPException(404, "Session not found")
    await append_audit(
        conn,
        actor_role=session["role"],
        actor_id=session["staff_id"],
        action="Ended one of their own sessions",
        target_hash=session["staff_id"],
    )
    return {"ok": True}


class SignOutBody(BaseModel):
    include_current: bool = False


@router.post("/me/sessions/sign-out")
async def sign_out_sessions(
    body: SignOutBody,
    response: Response,
    session: dict = Depends(get_console_session),
    conn: asyncpg.Connection = Depends(get_conn),
):
    ended = await console_session.revoke_all(
        conn,
        session["account_id"],
        keep_session_id=None if body.include_current else session["session_id"],
    )
    await append_audit(
        conn,
        actor_role=session["role"],
        actor_id=session["staff_id"],
        action="Signed out everywhere"
        if body.include_current
        else "Signed out other sessions",
        target_hash=session["staff_id"],
        metadata={"sessions_ended": ended},
    )
    if body.include_current:
        console_session.clear_cookie(response)
    return {"ok": True, "sessions_ended": ended}

logger = logging.getLogger(__name__)


class SmsCodeBody(BaseModel):
    identifier: str = Field(..., min_length=3, max_length=254)
    password: Password


@router.post("/auth/sms-code")
async def request_sms_code(
    body: SmsCodeBody,
    request: Request,
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Text a sign-in code to the account's phone. The answer never says whether it worked."""
    ip = get_client_ip(request)
    scopes = (
        f"console_login_ip:{ip_group(ip)}",
        f"console_login_id:{accounts.lockout_name(body.identifier)}",
    )
    for scope in scopes:
        await check_lockout(conn, scope)
    try:
        await check_ip_rate_limit(conn, ip_address=ip, endpoint="staff_sms")
    except RateLimitExceeded as exc:
        raise HTTPException(429, exc.reason) from exc
    account = await conn.fetchrow(
        """SELECT id, phone, password_hash, status, totp_enabled, sms_enabled FROM staff_accounts
           WHERE (lower(email) = $1 OR phone = $1) AND status <> 'removed'""",
        accounts._identifier(body.identifier),
    )
    password_ok = False
    if account is None or not account["password_hash"]:
        await verify_secret(body.password, await hash_secret("not-a-real-password"))
    else:
        password_ok = await verify_secret(body.password, account["password_hash"])
    if not password_ok:
        for scope in scopes:
            await record_failure(conn, scope)
        return {"ok": True}
    if (
        account["status"] == "active"
        and (account["totp_enabled"] or account["sms_enabled"])
        and account["phone"]
    ):
        async with conn.transaction():
            code = await sms_codes.issue(conn, str(account["id"]))
        if code:
            try:
                await send_sms(
                    phone=account["phone"],
                    message=f"Mutual Circle staff sign-in code: {code}. Expires in {sms_codes.TTL_MINUTES} minutes. Do not share it.",
                )
            except Exception as exc:
                logger.warning("Staff SMS code not sent: %s", type(exc).__name__)
    return {"ok": True}


class FinishSmsSetupBody(LinkBody):
    sms_code: TotpCode


@router.post("/invites/sms-code")
async def invite_sms_code(
    body: LinkBody, conn: asyncpg.Connection = Depends(get_conn)
):
    """Text a setup code to the phone on the invitation."""
    phone, code = await _guarded(
        conn, body.token, lambda: accounts.issue_setup_sms(conn, body.token)
    )
    try:
        await send_sms(
            phone=phone,
            message=f"Mutual Circle setup code: {code}. Expires in {sms_codes.TTL_MINUTES} minutes. Do not share it.",
        )
    except Exception as exc:
        logger.warning("Setup SMS not sent: %s", type(exc).__name__)
        raise HTTPException(502, "The code could not be sent. Try again.") from exc
    return {"ok": True}


@router.post("/invites/confirm-sms")
async def confirm_invite_sms(
    body: FinishSmsSetupBody, conn: asyncpg.Connection = Depends(get_conn)
):
    """Activate with a texted code. There are no recovery codes for this kind of account."""
    await _guarded(
        conn, body.token, lambda: accounts.finish_setup_sms(conn, body.token, body.sms_code)
    )
    return {"ok": True, "recovery_codes": []}

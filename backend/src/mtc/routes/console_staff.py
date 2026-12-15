"""Staff management. Admin role on an individual account only."""

from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from mtc.auth import accounts
from mtc.auth.deps import require_console_role
from mtc.db.main import get_conn

router = APIRouter(prefix="/console/staff", tags=["console-staff"])
require_admin = require_console_role("admin")


def _http(exc: accounts.AccountError) -> HTTPException:
    return HTTPException(exc.status, exc.reason)


class InviteBody(BaseModel):
    display_name: str = Field(..., min_length=2, max_length=100, pattern=r"\S")
    email: str | None = Field(None, max_length=254)
    phone: str | None = Field(None, max_length=20)
    roles: list[str] = Field(..., min_length=1, max_length=5)


class RolesBody(BaseModel):
    roles: list[str] = Field(..., min_length=1, max_length=5)


@router.get("")
async def list_staff(
    session: dict = Depends(require_admin),
    conn: asyncpg.Connection = Depends(get_conn),
):
    return {"staff": await accounts.list_accounts(conn)}


@router.post("/invites")
async def invite_staff(
    body: InviteBody,
    session: dict = Depends(require_admin),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Returns the invite link once, for the admin to copy."""
    try:
        return await accounts.invite(
            conn,
            session,
            display_name=body.display_name,
            email=body.email,
            phone=body.phone,
            roles=body.roles,
        )
    except accounts.AccountError as exc:
        raise _http(exc) from exc


@router.post("/{account_id}/invite/resend")
async def resend_invite(
    account_id: UUID,
    session: dict = Depends(require_admin),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        return await accounts.resend_invite(conn, session, str(account_id))
    except accounts.AccountError as exc:
        raise _http(exc) from exc


@router.post("/{account_id}/invite/cancel")
async def cancel_invite(
    account_id: UUID,
    session: dict = Depends(require_admin),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        await accounts.cancel_invite(conn, session, str(account_id))
    except accounts.AccountError as exc:
        raise _http(exc) from exc
    return {"ok": True}


@router.patch("/{account_id}/roles")
async def change_roles(
    account_id: UUID,
    body: RolesBody,
    session: dict = Depends(require_admin),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        roles = await accounts.change_roles(conn, session, str(account_id), body.roles)
    except accounts.AccountError as exc:
        raise _http(exc) from exc
    return {"ok": True, "roles": roles}


@router.post("/{account_id}/suspend")
async def suspend(
    account_id: UUID,
    session: dict = Depends(require_admin),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        await accounts.suspend(conn, session, str(account_id))
    except accounts.AccountError as exc:
        raise _http(exc) from exc
    return {"ok": True}


@router.post("/{account_id}/reactivate")
async def reactivate(
    account_id: UUID,
    session: dict = Depends(require_admin),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        await accounts.reactivate(conn, session, str(account_id))
    except accounts.AccountError as exc:
        raise _http(exc) from exc
    return {"ok": True}


@router.post("/{account_id}/remove")
async def remove(
    account_id: UUID,
    session: dict = Depends(require_admin),
    conn: asyncpg.Connection = Depends(get_conn),
):
    try:
        await accounts.remove(conn, session, str(account_id))
    except accounts.AccountError as exc:
        raise _http(exc) from exc
    return {"ok": True}


@router.post("/{account_id}/reset-authenticator")
async def reset_authenticator(
    account_id: UUID,
    session: dict = Depends(require_admin),
    conn: asyncpg.Connection = Depends(get_conn),
):
    """Returns a 48-hour link for the person to set up a new authenticator."""
    try:
        return await accounts.reset_authenticator(conn, session, str(account_id))
    except accounts.AccountError as exc:
        raise _http(exc) from exc

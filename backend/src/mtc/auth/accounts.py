"""Staff accounts: invitations, activation, sign-in and admin changes.

Every function that changes something writes its own audit entry inside the same
transaction, so an action and its record succeed or fail together.
"""

import secrets

import asyncpg

from mtc.audit.log import append_audit
from mtc.auth import console_session, recovery_codes, sms_codes
from mtc.auth.passwords_policy import password_problem
from mtc.auth.totp import build_provisioning_uri, generate_totp_secret, verify_totp_code
from mtc.config import settings
from mtc.crypto import _normalize_for_hash, decrypt_totp_secret, encrypt_totp_secret
from mtc.passwords import hash_secret, verify_secret

ROLES = ("admin", "enrolment", "fulfilment", "audit", "finance")
INVITE_HOURS = 48
# Serialises every change that could affect how many active admins there are.
_ADMIN_LOCK = 0x6D74635F61646D


class AccountError(Exception):
    """An action that the account's current state does not allow."""

    def __init__(self, reason: str, status: int = 409):
        super().__init__(reason)
        self.reason = reason
        self.status = status


# ── Input ──────────────────────────────────────────────────────────────────


def normalize_email(value: str | None) -> str | None:
    email = (value or "").strip().lower()
    if not email:
        return None
    local, _, domain = email.partition("@")
    if (
        not local
        or "." not in domain
        or "@" in domain
        or any(c.isspace() for c in email)
        or len(email) > 254
    ):
        raise AccountError("Enter a valid email address", 422)
    return email


def normalize_phone(value: str | None) -> str | None:
    raw = (value or "").strip()
    if not raw:
        return None
    digits = _normalize_for_hash(raw)
    if not digits.isdigit() or not 10 <= len(digits) <= 15:
        raise AccountError("Enter a valid phone number", 422)
    return "+" + digits


def normalize_roles(roles: list[str]) -> list[str]:
    wanted = set(roles)
    if not wanted or not wanted <= set(ROLES):
        raise AccountError("Choose a valid role", 422)
    if len(wanted - {"admin"}) > 1:
        raise AccountError(
            "One person can hold one working role, plus admin. "
            "Keeping them apart separates paying from verifying.",
            422,
        )
    return [r for r in ROLES if r in wanted]


def _identifier(value: str) -> str:
    """The login name as stored. Never raises: a bad value just matches nobody."""
    try:
        found = normalize_email(value) if "@" in value else normalize_phone(value)
    except AccountError:
        found = None
    return found or value.strip().lower()


def _require_strong(password: str, account: asyncpg.Record) -> None:
    problem = password_problem(
        password,
        personal=(account["display_name"], account["email"], account["phone"]),
    )
    if problem:
        raise AccountError(problem, 422)


# ── Shared helpers ─────────────────────────────────────────────────────────


async def _locked_account(conn: asyncpg.Connection, account_id: str) -> asyncpg.Record:
    row = await conn.fetchrow(
        "SELECT * FROM staff_accounts WHERE id = $1 FOR UPDATE", account_id
    )
    if row is None:
        raise AccountError("Staff account not found", 404)
    return row


async def _lock_admins(conn: asyncpg.Connection) -> None:
    await conn.execute("SELECT pg_advisory_xact_lock($1)", _ADMIN_LOCK)


async def _keep_one_admin(conn: asyncpg.Connection, account: asyncpg.Record) -> None:
    """Call with _lock_admins held, before taking admin away from `account`."""
    if account["status"] != "active" or "admin" not in account["roles"]:
        return
    others = await conn.fetchval(
        """SELECT count(*) FROM staff_accounts
           WHERE status = 'active' AND totp_enabled AND 'admin' = ANY(roles) AND id <> $1""",
        account["id"],
    )
    if not others:
        raise AccountError("This is the last active admin. Add another admin first.")


async def _audit(
    conn: asyncpg.Connection,
    actor: dict,
    action: str,
    account_id: str,
    metadata: dict | None = None,
) -> None:
    await append_audit(
        conn,
        actor_role=actor["role"],
        actor_id=actor["staff_id"],
        action=action,
        target_hash=str(account_id),
        metadata=metadata,
    )


def _self(account: asyncpg.Record) -> dict:
    return {"role": account["roles"][0], "staff_id": str(account["id"])}


# ── Invitations ────────────────────────────────────────────────────────────


def _invite_link(token: str) -> str:
    origins = settings.console_origins()
    if not origins:
        raise AccountError("CONSOLE_ORIGIN is not configured on the server", 503)
    # After '#' so the token never reaches a server log or Referer header.
    return f"{origins[0]}/accept-invite#{token}"


async def _new_link(
    conn: asyncpg.Connection, account_id: str, *, purpose: str, created_by: str
) -> dict:
    """Create a single-use link. Any earlier open link for the account dies."""
    token = secrets.token_urlsafe(32)
    link = _invite_link(token)
    await conn.execute(
        """UPDATE staff_invites SET cancelled_at = now()
           WHERE account_id = $1 AND used_at IS NULL AND cancelled_at IS NULL""",
        account_id,
    )
    row = await conn.fetchrow(
        """INSERT INTO staff_invites (account_id, purpose, token_hash, created_by, expires_at)
           VALUES ($1, $2, $3, $4, now() + make_interval(hours => $5))
           RETURNING expires_at""",
        account_id,
        purpose,
        console_session.digest(token),
        created_by,
        INVITE_HOURS,
    )
    # TODO(email/SMS): when a provider is live, send `link` to the person's email
    # or phone here and stop returning it. Until then the admin copies it once;
    # only its hash is stored, so it cannot be shown again.
    return {"link": link, "expires_at": row["expires_at"].isoformat()}


async def invite(
    conn: asyncpg.Connection,
    actor: dict,
    *,
    display_name: str,
    email: str | None,
    phone: str | None,
    roles: list[str],
) -> dict:
    email, phone = normalize_email(email), normalize_phone(phone)
    if not email and not phone:
        raise AccountError("Enter an email address or a phone number", 422)
    roles = normalize_roles(roles)
    try:
        async with conn.transaction():
            account_id = str(
                await conn.fetchval(
                    """INSERT INTO staff_accounts (display_name, email, phone, roles, created_by)
                       VALUES ($1, $2, $3, $4, $5) RETURNING id""",
                    display_name.strip(),
                    email,
                    phone,
                    roles,
                    actor["staff_id"],
                )
            )
            link = await _new_link(
                conn, account_id, purpose="invite", created_by=actor["staff_id"]
            )
            await _audit(conn, actor, "Invited staff member", account_id, {"roles": roles})
    except asyncpg.UniqueViolationError as exc:
        raise AccountError("That email or phone already belongs to a staff member") from exc
    return {"id": account_id, **link}


async def resend_invite(conn: asyncpg.Connection, actor: dict, account_id: str) -> dict:
    async with conn.transaction():
        account = await _locked_account(conn, account_id)
        if account["status"] != "invited":
            raise AccountError("Only a pending invitation can be resent")
        # Anything half set up with the old link is void.
        await conn.execute(
            """UPDATE staff_accounts
               SET password_hash = NULL, totp_secret_encrypted = NULL, updated_at = now()
               WHERE id = $1""",
            account_id,
        )
        link = await _new_link(
            conn, account_id, purpose="invite", created_by=actor["staff_id"]
        )
        await _audit(conn, actor, "Resent staff invitation", account_id)
    return {"id": account_id, **link}


async def cancel_invite(conn: asyncpg.Connection, actor: dict, account_id: str) -> None:
    async with conn.transaction():
        account = await _locked_account(conn, account_id)
        if account["status"] != "invited":
            raise AccountError("Only a pending invitation can be cancelled")
        await _close_account(conn, account_id)
        await _audit(conn, actor, "Cancelled staff invitation", account_id)


async def _close_account(conn: asyncpg.Connection, account_id: str) -> None:
    await conn.execute(
        """UPDATE staff_accounts
           SET status = 'removed', password_hash = NULL, totp_secret_encrypted = NULL,
               totp_enabled = FALSE, updated_at = now()
           WHERE id = $1""",
        account_id,
    )
    await conn.execute(
        """UPDATE staff_invites SET cancelled_at = now()
           WHERE account_id = $1 AND used_at IS NULL AND cancelled_at IS NULL""",
        account_id,
    )
    await recovery_codes.discard(conn, account_id)
    await console_session.revoke_all(conn, account_id)


async def _open_link(conn: asyncpg.Connection, token: str) -> asyncpg.Record:
    """The invite and its account, locked. One message for every dead link."""
    row = await conn.fetchrow(
        """SELECT i.id AS invite_id, i.purpose, i.started_at, i.expires_at AS link_expires_at,
                  a.*
           FROM staff_invites i
           JOIN staff_accounts a ON a.id = i.account_id
           WHERE i.token_hash = $1 AND i.used_at IS NULL AND i.cancelled_at IS NULL
             AND i.expires_at > now()
             AND ((i.purpose = 'invite' AND a.status = 'invited')
                  OR (i.purpose = 'totp_reset' AND a.status = 'active'))
           FOR UPDATE""",
        console_session.digest(token),
    )
    if row is None:
        raise AccountError("This link has expired or has already been used", 410)
    return row


async def describe_link(conn: asyncpg.Connection, token: str) -> dict:
    async with conn.transaction():
        row = await _open_link(conn, token)
    return {
        "purpose": row["purpose"],
        "display_name": row["display_name"],
        "roles": list(row["roles"]),
        "expires_at": row["link_expires_at"].isoformat(),
        "sms_available": row["purpose"] == "invite"
        and bool(row["phone"])
        and set(row["roles"]) <= SMS_SETUP_ROLES,
    }


async def start_setup(conn: asyncpg.Connection, token: str, password: str) -> dict:
    """Step 1 of a link: set the password (or confirm it) and get a new secret.

    The secret is returned here and never again. Starting over replaces it, so
    an abandoned attempt leaves nothing usable behind.
    """
    async with conn.transaction():
        row = await _open_link(conn, token)
        if row["purpose"] == "invite":
            _require_strong(password, row)
            await conn.execute(
                """UPDATE staff_accounts
                   SET password_hash = $2, password_changed_at = now() WHERE id = $1""",
                row["id"],
                await hash_secret(password),
            )
        elif not await verify_secret(password, row["password_hash"]):
            raise AccountError("That password is not right", 401)
        secret = generate_totp_secret()
        await conn.execute(
            """UPDATE staff_accounts
               SET totp_secret_encrypted = $2, totp_enabled = FALSE,
                   totp_last_used_step = NULL, updated_at = now()
               WHERE id = $1""",
            row["id"],
            encrypt_totp_secret(secret),
        )
        await conn.execute(
            "UPDATE staff_invites SET started_at = now() WHERE id = $1", row["invite_id"]
        )
    return {
        "secret": secret,
        "provisioning_uri": build_provisioning_uri(
            secret=secret, staff_id=row["email"] or row["phone"]
        ),
    }


async def finish_setup(
    conn: asyncpg.Connection, token: str, totp_code: str
) -> list[str]:
    """Step 2 of a link: a correct code activates the account and spends the link.

    Returns the person's recovery codes, which are never shown again.
    """
    async with conn.transaction():
        row = await _open_link(conn, token)
        if row["started_at"] is None or not row["totp_secret_encrypted"]:
            raise AccountError("Set your password first")
        step = verify_totp_code(
            decrypt_totp_secret(row["totp_secret_encrypted"]), totp_code
        )
        if step is None:
            raise AccountError("That code is not right. Try the next one.", 401)
        await conn.execute(
            """UPDATE staff_accounts
               SET status = 'active', totp_enabled = TRUE, totp_last_used_step = $2,
                   activated_at = COALESCE(activated_at, now()), updated_at = now()
               WHERE id = $1""",
            row["id"],
            step,
        )
        await conn.execute(
            "UPDATE staff_invites SET used_at = now() WHERE id = $1", row["invite_id"]
        )
        await _audit(
            conn,
            _self(row),
            "Accepted invitation and set up authenticator"
            if row["purpose"] == "invite"
            else "Set up a new authenticator",
            str(row["id"]),
        )
        return await recovery_codes.replace(conn, str(row["id"]))


# ── Sign-in ────────────────────────────────────────────────────────────────

_dummy_hash: str | None = None


async def authenticate(
    conn: asyncpg.Connection,
    identifier: str,
    password: str,
    totp_code: str | None,
    recovery_code: str | None = None,
    sms_code: str | None = None,
) -> asyncpg.Record | None:
    """Password plus an authenticator code or a recovery code, or nothing.

    The caller cannot tell which part was wrong. An unknown name still costs one
    bcrypt check, so response time does not reveal who has an account.

    Call inside a transaction that also creates the session. The account row
    stays locked until then, so a suspension or password change that happens at
    the same moment either stops this sign-in or ends its session.
    """
    global _dummy_hash
    name = _identifier(identifier)
    account = await conn.fetchrow(
        """SELECT * FROM staff_accounts
           WHERE (lower(email) = $1 OR phone = $1) AND status <> 'removed'""",
        name,
    )
    if account is None or not account["password_hash"]:
        _dummy_hash = _dummy_hash or await hash_secret(secrets.token_hex(16))
        await verify_secret(password, _dummy_hash)
        return None

    password_ok = await verify_secret(password, account["password_hash"])
    can_sign_in = account["totp_enabled"] or account["sms_enabled"]
    if not password_ok or account["status"] != "active" or not can_sign_in:
        await _failed_sign_in(conn, account)
        return None

    # The password took a while to check. Lock the row and make sure nothing
    # changed meanwhile; from here two sign-ins cannot use the same code.
    current = await conn.fetchrow(
        """SELECT * FROM staff_accounts
           WHERE id = $1 AND status = 'active' AND (totp_enabled OR sms_enabled)
             AND password_hash = $2
           FOR UPDATE""",
        account["id"],
        account["password_hash"],
    )
    if current is None:
        accepted = False
    elif recovery_code is not None:
        accepted = bool(current["totp_enabled"]) and await recovery_codes.use(
            conn, str(current["id"]), recovery_code
        )
    elif sms_code is not None:
        accepted = await sms_codes.use(conn, str(current["id"]), sms_code)
    elif current["totp_enabled"]:
        accepted = await _use_totp(conn, current, totp_code or "")
    else:
        accepted = False
    if not accepted:
        await _failed_sign_in(conn, account)
        return None
    await conn.execute(
        "UPDATE staff_accounts SET last_login_at = now() WHERE id = $1", account["id"]
    )
    return current


async def _use_totp(conn: asyncpg.Connection, locked: asyncpg.Record, code: str) -> bool:
    """Accept an authenticator code once. Call with the account row locked."""
    step = verify_totp_code(
        decrypt_totp_secret(locked["totp_secret_encrypted"]),
        code,
        last_used_step=locked["totp_last_used_step"],
    )
    if step is None:
        return False
    await conn.execute(
        "UPDATE staff_accounts SET totp_last_used_step = $2 WHERE id = $1",
        locked["id"],
        step,
    )
    return True


async def _failed_sign_in(conn: asyncpg.Connection, account: asyncpg.Record) -> None:
    await append_audit(
        conn,
        actor_role="system",
        actor_id=None,
        action="Failed console sign-in",
        target_hash=str(account["id"]),
    )


def lockout_name(identifier: str) -> str:
    return console_session.digest(_identifier(identifier))[:32]


# ── My account ─────────────────────────────────────────────────────────────


async def change_password(
    conn: asyncpg.Connection, session: dict, *, current: str, new: str
) -> bool:
    """False when the current password is wrong. Signs out every other session."""
    async with conn.transaction():
        account = await _locked_account(conn, session["account_id"])
        if not await verify_secret(current, account["password_hash"]):
            return False
        _require_strong(new, account)
        if current == new:
            raise AccountError("Choose a password you have not just been using", 422)
        await conn.execute(
            """UPDATE staff_accounts
               SET password_hash = $2, password_changed_at = now(), updated_at = now()
               WHERE id = $1""",
            session["account_id"],
            await hash_secret(new),
        )
        await console_session.revoke_all(
            conn, session["account_id"], keep_session_id=session["session_id"]
        )
        await _audit(conn, session, "Changed own password", session["account_id"])
    return True


async def regenerate_recovery_codes(
    conn: asyncpg.Connection, session: dict, *, password: str, totp_code: str
) -> list[str] | None:
    """A new set of codes, or None when the password or code is wrong.

    Takes the authenticator itself: a recovery code cannot be turned into ten more.
    """
    async with conn.transaction():
        account = await _locked_account(conn, session["account_id"])
        if not await verify_secret(password, account["password_hash"]):
            return None
        if not account["totp_enabled"] or not await _use_totp(conn, account, totp_code):
            return None
        codes = await recovery_codes.replace(conn, session["account_id"])
        await _audit(
            conn, session, "Regenerated own recovery codes", session["account_id"]
        )
    return codes


# ── Admin changes ──────────────────────────────────────────────────────────


async def change_roles(
    conn: asyncpg.Connection, actor: dict, account_id: str, roles: list[str]
) -> list[str]:
    roles = normalize_roles(roles)
    async with conn.transaction():
        await _lock_admins(conn)
        account = await _locked_account(conn, account_id)
        if account["status"] == "removed":
            raise AccountError("This person has been removed")
        if "admin" not in roles:
            await _keep_one_admin(conn, account)
        await conn.execute(
            "UPDATE staff_accounts SET roles = $2, updated_at = now() WHERE id = $1",
            account_id,
            roles,
        )
        await _audit(
            conn,
            actor,
            "Changed staff role",
            account_id,
            {"from": list(account["roles"]), "to": roles},
        )
    return roles


async def suspend(conn: asyncpg.Connection, actor: dict, account_id: str) -> None:
    async with conn.transaction():
        await _lock_admins(conn)
        account = await _locked_account(conn, account_id)
        if account["status"] != "active":
            raise AccountError("Only an active account can be suspended")
        await _keep_one_admin(conn, account)
        await conn.execute(
            "UPDATE staff_accounts SET status = 'suspended', updated_at = now() WHERE id = $1",
            account_id,
        )
        ended = await console_session.revoke_all(conn, account_id)
        await _audit(
            conn, actor, "Suspended staff member", account_id, {"sessions_ended": ended}
        )


async def reactivate(conn: asyncpg.Connection, actor: dict, account_id: str) -> None:
    async with conn.transaction():
        account = await _locked_account(conn, account_id)
        if account["status"] != "suspended":
            raise AccountError("Only a suspended account can be reactivated")
        await conn.execute(
            "UPDATE staff_accounts SET status = 'active', updated_at = now() WHERE id = $1",
            account_id,
        )
        await _audit(conn, actor, "Reactivated staff member", account_id)


async def remove(conn: asyncpg.Connection, actor: dict, account_id: str) -> None:
    async with conn.transaction():
        await _lock_admins(conn)
        account = await _locked_account(conn, account_id)
        if account["status"] == "invited":
            raise AccountError("Cancel the invitation instead")
        if account["status"] == "removed":
            raise AccountError("This person has already been removed")
        await _keep_one_admin(conn, account)
        await _close_account(conn, account_id)
        await _audit(conn, actor, "Removed staff member", account_id)


async def reset_authenticator(
    conn: asyncpg.Connection, actor: dict, account_id: str
) -> dict:
    """Void the authenticator, end all sessions and return a re-enrolment link."""
    if account_id == actor["staff_id"]:
        raise AccountError("Ask another admin to reset your authenticator")
    async with conn.transaction():
        await _lock_admins(conn)
        account = await _locked_account(conn, account_id)
        if account["status"] != "active":
            raise AccountError("Only an active account has an authenticator to reset")
        await conn.execute(
            """UPDATE staff_accounts
               SET totp_enabled = FALSE, totp_secret_encrypted = NULL,
                   totp_last_used_step = NULL, updated_at = now()
               WHERE id = $1""",
            account_id,
        )
        await recovery_codes.discard(conn, account_id)
        await console_session.revoke_all(conn, account_id)
        link = await _new_link(
            conn, account_id, purpose="totp_reset", created_by=actor["staff_id"]
        )
        await _audit(conn, actor, "Reset staff authenticator", account_id)
    return {"id": account_id, **link}


async def list_accounts(conn: asyncpg.Connection) -> list[dict]:
    rows = await conn.fetch(
        """SELECT a.id, a.display_name, a.email, a.phone, a.roles, a.status, a.totp_enabled,
                  a.created_at, a.activated_at, a.last_login_at,
                  c.display_name AS created_by_name,
                  i.expires_at AS link_expires_at, i.purpose AS link_purpose,
                  i.expires_at <= now() AS link_expired
           FROM staff_accounts a
           LEFT JOIN staff_accounts c ON c.id = a.created_by
           LEFT JOIN staff_invites i
             ON i.account_id = a.id AND i.used_at IS NULL AND i.cancelled_at IS NULL
           ORDER BY a.created_at"""
    )
    return [
        {
            "id": str(r["id"]),
            "display_name": r["display_name"],
            "email": r["email"],
            "phone": r["phone"],
            "roles": list(r["roles"]),
            "status": r["status"],
            "totp_enabled": r["totp_enabled"],
            "created_at": r["created_at"].isoformat(),
            "created_by_name": r["created_by_name"],
            "activated_at": r["activated_at"].isoformat() if r["activated_at"] else None,
            "last_login_at": r["last_login_at"].isoformat() if r["last_login_at"] else None,
            "link": {
                "purpose": r["link_purpose"],
                "expires_at": r["link_expires_at"].isoformat(),
                "expired": r["link_expired"],
            }
            if r["link_expires_at"]
            else None,
        }
        for r in rows
    ]


# ── First admin (server command only) ──────────────────────────────────────


async def admin_exists(conn: asyncpg.Connection) -> bool:
    return bool(
        await conn.fetchval(
            "SELECT 1 FROM staff_accounts WHERE 'admin' = ANY(roles) AND status <> 'removed' LIMIT 1"
        )
    )


async def create_first_admin(
    conn: asyncpg.Connection,
    *,
    display_name: str,
    email: str | None,
    phone: str | None,
    password: str,
    totp_secret: str,
    totp_code: str,
) -> tuple[str, list[str]]:
    """Create the one admin nobody invited. Refuses once any admin exists.

    Returns the account id and the recovery codes, which are never shown again.
    """
    email, phone = normalize_email(email), normalize_phone(phone)
    if not email and not phone:
        raise AccountError("Enter an email address or a phone number", 422)
    problem = password_problem(password, personal=(display_name, email, phone))
    if problem:
        raise AccountError(problem, 422)
    step = verify_totp_code(totp_secret, totp_code)
    if step is None:
        raise AccountError("That authenticator code is not right", 401)
    async with conn.transaction():
        await _lock_admins(conn)
        if await admin_exists(conn):
            raise AccountError("An admin already exists. Ask them to invite you.")
        try:
            account_id = str(
                await conn.fetchval(
                    """INSERT INTO staff_accounts
                           (display_name, email, phone, roles, status, password_hash,
                            password_changed_at, totp_secret_encrypted, totp_enabled,
                            totp_last_used_step, activated_at)
                       VALUES ($1, $2, $3, ARRAY['admin'], 'active', $4, now(), $5, TRUE, $6, now())
                       RETURNING id""",
                    display_name.strip(),
                    email,
                    phone,
                    await hash_secret(password),
                    encrypt_totp_secret(totp_secret),
                    step,
                )
            )
        except asyncpg.UniqueViolationError as exc:
            raise AccountError("That email or phone already has an account") from exc
        await append_audit(
            conn,
            actor_role="system",
            actor_id="create-admin",
            action="Created the first admin from the server command",
            target_hash=account_id,
        )
        codes = await recovery_codes.replace(conn, account_id)
    return account_id, codes


# -- Texted setup codes (roles that may skip the authenticator app) --

SMS_SETUP_ROLES = frozenset({"enrolment", "fulfilment", "audit", "finance"})


def _sms_setup_problem(row: asyncpg.Record) -> str | None:
    if row["purpose"] != "invite":
        return "Text codes can only be used when you first join"
    if row["started_at"] is None:
        return "Set your password first"
    if not row["phone"]:
        return "This account has no phone number"
    if not set(row["roles"]) <= SMS_SETUP_ROLES:
        return "Your role needs an authenticator app"
    return None


async def issue_setup_sms(conn: asyncpg.Connection, token: str) -> tuple[str, str]:
    """A fresh code for the phone on the invitation. Returns (phone, code)."""
    async with conn.transaction():
        row = await _open_link(conn, token)
        problem = _sms_setup_problem(row)
        if problem:
            raise AccountError(problem, 409)
        code = await sms_codes.issue(conn, str(row["id"]))
        if code is None:
            raise AccountError("Wait a minute before asking for another code", 429)
        return row["phone"], code


async def finish_setup_sms(conn: asyncpg.Connection, token: str, sms_code: str) -> None:
    """Activate the account with a texted code instead of an authenticator."""
    accepted = False
    async with conn.transaction():
        row = await _open_link(conn, token)
        problem = _sms_setup_problem(row)
        if problem:
            raise AccountError(problem, 409)
        # A wrong try is counted and committed; do not raise inside this block.
        if await sms_codes.use(conn, str(row["id"]), sms_code):
            accepted = True
            await conn.execute(
                """UPDATE staff_accounts
                   SET status = 'active', sms_enabled = TRUE,
                       activated_at = COALESCE(activated_at, now()), updated_at = now()
                   WHERE id = $1""",
                row["id"],
            )
            await conn.execute(
                "UPDATE staff_invites SET used_at = now() WHERE id = $1", row["invite_id"]
            )
            await _audit(
                conn,
                _self(row),
                "Accepted invitation and set up SMS sign-in",
                str(row["id"]),
            )
    if not accepted:
        raise AccountError("That code is not right. Ask for a new one.", 401)

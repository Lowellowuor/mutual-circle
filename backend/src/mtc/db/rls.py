"""PostgreSQL Row-Level Security (RLS) transaction scoping helpers.

Three modes, read by the policies from `app.rls_mode`:

  system     Staff, worker, webhook and maintenance work. This is the default
             when no scope is active, so a plain connection is in system mode.
  requester  Only rows whose token_hash equals `app.token_hash` can be read or
             written. Requester code must use `requester_rls_scope`.
  donor      The same for a signed-in donor's plan and notifications, with the
             donor hash in `app.token_hash`. Use `donor_rls_scope`.

Every setting is transaction-local, so nothing leaks to the next user of a
pooled connection (this also holds behind PgBouncer in transaction mode).
Scopes may be opened inside an existing transaction: the previous settings are
restored on exit, because SET LOCAL would otherwise outlive the savepoint.

Keep scopes short. Do not make HTTP calls inside one, and touch only the
RLS-protected tables in a requester scope: `mtc_rls_scoped` has no privileges
on any other table.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

SCOPED_ROLE = "mtc_rls_scoped"

# The role is optional (creating it needs CREATEROLE). Switch to it only when it
# exists, we may SET ROLE to it, and it has its table grants. Otherwise FORCE ROW
# LEVEL SECURITY still applies the policies to a normal application user. A table
# that is missing or not granted counts as "no grant" (to_regclass gives NULL).
# PostgreSQL 16 split SET out of MEMBER; older versions reject 'SET' here.
_ENTER_OWNER_SQL = """
    SELECT set_config('app.rls_mode', $1, true),
           set_config('app.token_hash', $2, true),
           (SELECT set_config('role', r.rolname, true)
              FROM pg_roles r
             WHERE r.rolname = $3
               AND CASE WHEN current_setting('server_version_num')::int >= 160000
                        THEN pg_has_role(r.oid, 'SET')
                        ELSE pg_has_role(r.oid, 'MEMBER')
                   END
               AND NOT EXISTS (
                   SELECT 1 FROM unnest($4::text[]) AS t(name)
                   WHERE has_table_privilege(r.oid, to_regclass(t.name), 'INSERT')
                         IS NOT TRUE))
"""
_REQUESTER_TABLES = [
    "requests",
    "request_status_history",
    "requester_profiles",
    "pickup_pins",
]
_DONOR_TABLES = ["donor_monthly_plans", "donor_notifications"]

_ENTER_SYSTEM_SQL = """
    SELECT set_config('app.rls_mode', 'system', true),
           set_config('app.token_hash', '', true),
           set_config('role', 'none', true)
"""

_READ_SQL = """
    SELECT current_setting('app.rls_mode', true) AS mode,
           current_setting('app.token_hash', true) AS token_hash,
           current_setting('role') AS role
"""

_RESTORE_SQL = """
    SELECT set_config('app.rls_mode', $1, true),
           set_config('app.token_hash', $2, true),
           set_config('role', $3, true)
"""


@asynccontextmanager
async def _rls_scope(
    conn: asyncpg.Connection, enter_sql: str, *args: str | list[str]
) -> AsyncIterator[asyncpg.Connection]:
    nested = conn.is_in_transaction()
    async with conn.transaction():
        previous = await conn.fetchrow(_READ_SQL) if nested else None
        await conn.execute(enter_sql, *args)
        yield conn
        # An exception skips this: the rollback restores the settings itself.
        if previous is not None:
            await conn.execute(
                _RESTORE_SQL,
                previous["mode"] or "system",
                previous["token_hash"] or "",
                previous["role"],
            )


@asynccontextmanager
async def requester_rls_scope(
    conn: asyncpg.Connection,
    token_hash: str,
) -> AsyncIterator[asyncpg.Connection]:
    """Run queries that can only see and write rows owned by `token_hash`."""
    if not token_hash:
        raise ValueError("requester_rls_scope needs a token_hash")
    async with _rls_scope(
        conn, _ENTER_OWNER_SQL, "requester", token_hash, SCOPED_ROLE, _REQUESTER_TABLES
    ):
        yield conn


@asynccontextmanager
async def donor_rls_scope(
    conn: asyncpg.Connection,
    donor_hash: str,
) -> AsyncIterator[asyncpg.Connection]:
    """Run queries that can only see and write this donor's plan and notifications."""
    if not donor_hash:
        raise ValueError("donor_rls_scope needs a donor_hash")
    async with _rls_scope(
        conn, _ENTER_OWNER_SQL, "donor", donor_hash, SCOPED_ROLE, _DONOR_TABLES
    ):
        yield conn


@asynccontextmanager
async def system_rls_scope(
    conn: asyncpg.Connection,
) -> AsyncIterator[asyncpg.Connection]:
    """Run queries in explicit system mode.

    For the few steps of a requester flow that must cross requesters, such as
    the shared-bill cooldown. Never return another requester's data from here.
    """
    async with _rls_scope(conn, _ENTER_SYSTEM_SQL):
        yield conn

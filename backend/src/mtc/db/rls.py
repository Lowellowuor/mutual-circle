"""PostgreSQL Row-Level Security (RLS) transaction scoping helpers."""
from contextlib import asynccontextmanager
from typing import AsyncIterator

import asyncpg


@asynccontextmanager
async def requester_rls_scope(
    conn: asyncpg.Connection,
    token_hash: str,
) -> AsyncIterator[asyncpg.Connection]:
    """Execute queries under non-superuser `mtc_rls_scoped` with requester RLS active."""
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE mtc_rls_scoped")
        await conn.execute("SELECT set_config('app.rls_mode', 'requester', true)")
        await conn.execute("SELECT set_config('app.token_hash', $1, true)", token_hash)
        yield conn

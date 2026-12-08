"""Database operations for staff accounts."""
import asyncpg


async def get_staff_by_id(conn: asyncpg.Connection, staff_id: str) -> asyncpg.Record | None:
    return await conn.fetchrow(
        "SELECT * FROM staff WHERE upper(staff_id) = upper($1)",
        staff_id.strip(),
    )

async def create_staff(conn: asyncpg.Connection, staff_id: str, name: str, role: str, pin_hash: str) -> asyncpg.Record:
    return await conn.fetchrow(
        """INSERT INTO staff (staff_id, name, role, pin_hash)
           VALUES ($1, $2, $3, $4) RETURNING *""",
        staff_id.strip(), name, role, pin_hash,
    )

async def update_staff(conn: asyncpg.Connection, id: str, *, name: str | None = None, pin_hash: str | None = None, active: bool | None = None) -> asyncpg.Record:
    sets = []
    args: list[str | bool] = []
    i = 1
    if name is not None:
        sets.append(f"name = ${i}")
        args.append(name)
        i += 1
    if pin_hash is not None:
        sets.append(f"pin_hash = ${i}")
        args.append(pin_hash)
        i += 1
    if active is not None:
        sets.append(f"active = ${i}")
        args.append(active)
        i += 1
    if not sets:
        return await conn.fetchrow("SELECT * FROM staff WHERE id = $1", id)
    
    sets.append("updated_at = now()")
    args.append(id)
    query = f"UPDATE staff SET {', '.join(sets)} WHERE id = ${i} RETURNING *"
    return await conn.fetchrow(query, *args)

async def list_staff(conn: asyncpg.Connection) -> list[asyncpg.Record]:
    return await conn.fetch("SELECT * FROM staff ORDER BY created_at DESC")

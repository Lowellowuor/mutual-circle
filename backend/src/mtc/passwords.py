"""Non-blocking bcrypt helpers offloaded to a worker thread."""

import asyncio

import bcrypt


def hash_secret_sync(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_secret_sync(plain: str, hashed: str) -> bool:
    if not plain or not hashed:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


async def hash_secret(plain: str) -> str:
    return await asyncio.to_thread(hash_secret_sync, plain)


async def verify_secret(plain: str, hashed: str) -> bool:
    return await asyncio.to_thread(verify_secret_sync, plain, hashed)

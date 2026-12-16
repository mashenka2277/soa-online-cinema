"""PostgreSQL: власна база в кожного сервісу."""
import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

from . import config

pool: asyncpg.Pool | None = None


async def _init(conn: asyncpg.Connection) -> None:
    # JSONB <-> dict/list
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def connect(schema_sql: str) -> None:
    global pool
    # Повтори, поки Postgres стартує
    for _ in range(30):
        try:
            pool = await asyncpg.create_pool(config.DATABASE_URL, min_size=1, max_size=10, init=_init)
            break
        except (OSError, asyncpg.PostgresError):
            await asyncio.sleep(2)
    else:
        raise RuntimeError("PostgreSQL is unavailable")

    # Схема під advisory lock: репліки не створюють таблиці одночасно
    async with pool.acquire() as conn:
        await conn.execute("SELECT pg_advisory_lock(1)")
        try:
            await conn.execute(schema_sql)
        finally:
            await conn.execute("SELECT pg_advisory_unlock(1)")


@asynccontextmanager
async def transaction() -> AsyncIterator[asyncpg.Connection]:
    async with pool.acquire() as conn, conn.transaction():
        yield conn

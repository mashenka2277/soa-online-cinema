"""Read models з подій інших контекстів: каталог фільмів і права доступу."""
import asyncio
import logging
import uuid

import asyncpg
import httpx
from cinema_common import db
from cinema_common.generated.events import (
    MoviePublished,
    MovieUpdated,
    SubscriptionActivated,
    SubscriptionCancelled,
)

from ..infrastructure import catalog_client, repository

log = logging.getLogger("projections")


async def on_movie(conn: asyncpg.Connection, event: MoviePublished | MovieUpdated) -> None:
    await repository.upsert_movie(conn, event.data.movie_id, event.data.title, str(event.data.access_tier))


async def on_subscription_activated(conn: asyncpg.Connection, event: SubscriptionActivated) -> None:
    d = event.data
    await repository.grant(conn, d.user_id, d.subscription_id, str(d.tier), d.period_end)
    log.info("entitlement granted: %s tier until %s", d.tier, d.period_end.date())


async def on_subscription_cancelled(conn: asyncpg.Connection, event: SubscriptionCancelled) -> None:
    await repository.revoke(conn, event.data.user_id, event.data.subscription_id)
    log.info("entitlement revoked for subscription %s", event.data.subscription_id)


async def sync_catalog() -> None:
    """Read model каталогу порожня (події сіду пройшли до старту сервісу) -> завантаження через REST каталогу."""
    while True:
        async with db.pool.acquire() as conn:
            if await repository.movie_count(conn):
                return
        try:
            count = 0
            async with db.transaction() as conn:
                async for movie in catalog_client.all_movies():
                    await repository.upsert_movie(conn, uuid.UUID(movie["movie_id"]), movie["title"],
                                                  movie["access_tier"])
                    count += 1
            if count:
                log.info("catalog read model loaded via REST: %d movies", count)
                return
        except httpx.HTTPError as exc:
            log.warning("catalog unavailable: %r, retrying", exc)
        await asyncio.sleep(5)

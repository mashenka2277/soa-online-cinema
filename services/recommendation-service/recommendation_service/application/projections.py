"""Події інших контекстів -> смаковий профіль і read models; кожна зміна планує перерахунок."""
import asyncio
import logging
import uuid

import asyncpg
import httpx
from cinema_common import db
from cinema_common.generated.events import (
    MoviePublished,
    MovieRated,
    MovieUpdated,
    MovieWatched,
    ProfileCreated,
    ProfileUpdated,
    SubscriptionActivated,
    SubscriptionCancelled,
)

from ..infrastructure import catalog_client, repository

DEBOUNCE_SECONDS = 2.0

log = logging.getLogger("projections")


async def on_profile(conn: asyncpg.Connection, event: ProfileCreated | ProfileUpdated) -> None:
    d = event.data
    await repository.save_favorites(conn, d.user_id, [str(g) for g in d.favorite_genres])
    await repository.mark_dirty(conn, d.user_id, 0)  # cold start одразу після реєстрації


async def on_movie(conn: asyncpg.Connection, event: MoviePublished | MovieUpdated) -> None:
    d = event.data
    await repository.upsert_movie(conn, d.movie_id, d.title, [str(g) for g in d.genres], str(d.access_tier))
    await repository.mark_all_dirty(conn, DEBOUNCE_SECONDS)


async def on_watched(conn: asyncpg.Connection, event: MovieWatched) -> None:
    d = event.data
    await repository.add_view(conn, d.user_id, d.movie_id, d.watched_at)
    await repository.mark_dirty(conn, d.user_id, DEBOUNCE_SECONDS)


async def on_rated(conn: asyncpg.Connection, event: MovieRated) -> None:
    d = event.data
    await repository.save_rating(conn, d.user_id, d.movie_id, d.stars, d.rated_at)
    await repository.mark_dirty(conn, d.user_id, DEBOUNCE_SECONDS)


async def on_subscription_activated(conn: asyncpg.Connection, event: SubscriptionActivated) -> None:
    d = event.data
    await repository.grant(conn, d.user_id, d.subscription_id, str(d.tier), d.period_end)
    await repository.mark_dirty(conn, d.user_id, 0)


async def on_subscription_cancelled(conn: asyncpg.Connection, event: SubscriptionCancelled) -> None:
    await repository.revoke(conn, event.data.user_id, event.data.subscription_id)
    await repository.mark_dirty(conn, event.data.user_id, 0)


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
                                                  movie["genres"], movie["access_tier"])
                    count += 1
                await repository.mark_all_dirty(conn, 0)
            if count:
                log.info("catalog read model loaded via REST: %d movies", count)
                return
        except httpx.HTTPError as exc:
            log.warning("catalog unavailable: %r, retrying", exc)
        await asyncio.sleep(5)

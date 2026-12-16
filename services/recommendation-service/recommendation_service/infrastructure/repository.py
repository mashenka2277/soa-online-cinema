"""Сховище recommendation_db: смакові профілі, готові списки й read models інших контекстів."""
import uuid
from datetime import datetime

import asyncpg

from ..domain.recommendation import Movie, Recommendation, RecommendationList
from ..domain.taste import UserTasteProfile
from ..generated.models import Strategy

SCHEMA = """
CREATE TABLE IF NOT EXISTS taste_profiles (
    user_id         UUID PRIMARY KEY,
    favorite_genres TEXT[] NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Факти з viewing (movie.rated / movie.watched): основа смаку й популярності
CREATE TABLE IF NOT EXISTS ratings (
    user_id  UUID NOT NULL,
    movie_id UUID NOT NULL,
    stars    INT NOT NULL,
    rated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (user_id, movie_id)
);
CREATE TABLE IF NOT EXISTS views (
    user_id    UUID NOT NULL,
    movie_id   UUID NOT NULL,
    watched_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (user_id, movie_id)
);

CREATE TABLE IF NOT EXISTS recommendation_lists (
    user_id      UUID PRIMARY KEY,
    strategy     TEXT NOT NULL,
    generated_at TIMESTAMPTZ NOT NULL,
    items        JSONB NOT NULL
);

-- Дебаунс перерахунку: події за кілька секунд дають один перерахунок
CREATE TABLE IF NOT EXISTS pending_recomputes (
    user_id UUID PRIMARY KEY,
    due_at  TIMESTAMPTZ NOT NULL
);

-- Read model каталогу (movie.published / movie.updated)
CREATE TABLE IF NOT EXISTS movies (
    movie_id    UUID PRIMARY KEY,
    title       TEXT NOT NULL,
    genres      TEXT[] NOT NULL,
    access_tier TEXT NOT NULL
);

-- Read model прав доступу (subscription.activated / subscription.cancelled)
CREATE TABLE IF NOT EXISTS entitlements (
    user_id         UUID PRIMARY KEY,
    subscription_id UUID NOT NULL,
    tier            TEXT NOT NULL,
    active          BOOLEAN NOT NULL,
    period_end      TIMESTAMPTZ NOT NULL
);
"""

POPULAR_DAYS = 7


# Смаковий профіль

async def save_favorites(conn: asyncpg.Connection, user_id: uuid.UUID, genres: list[str]) -> None:
    await conn.execute(
        "INSERT INTO taste_profiles (user_id, favorite_genres) VALUES ($1, $2) "
        "ON CONFLICT (user_id) DO UPDATE SET favorite_genres = EXCLUDED.favorite_genres, updated_at = now()",
        user_id, genres)


async def save_rating(conn: asyncpg.Connection, user_id: uuid.UUID, movie_id: uuid.UUID, stars: int,
                      rated_at: datetime) -> None:
    await conn.execute(
        "INSERT INTO ratings (user_id, movie_id, stars, rated_at) VALUES ($1, $2, $3, $4) "
        "ON CONFLICT (user_id, movie_id) DO UPDATE SET stars = EXCLUDED.stars, rated_at = EXCLUDED.rated_at",
        user_id, movie_id, stars, rated_at)


async def add_view(conn: asyncpg.Connection, user_id: uuid.UUID, movie_id: uuid.UUID, watched_at: datetime) -> None:
    await conn.execute(
        "INSERT INTO views (user_id, movie_id, watched_at) VALUES ($1, $2, $3) "
        "ON CONFLICT (user_id, movie_id) DO UPDATE SET watched_at = EXCLUDED.watched_at",
        user_id, movie_id, watched_at)


async def taste(conn: asyncpg.Connection, user_id: uuid.UUID) -> UserTasteProfile | None:
    genres = await conn.fetchval("SELECT favorite_genres FROM taste_profiles WHERE user_id = $1", user_id)
    if genres is None:
        return None
    ratings = await conn.fetch("SELECT movie_id, stars FROM ratings WHERE user_id = $1", user_id)
    views = await conn.fetch("SELECT movie_id FROM views WHERE user_id = $1", user_id)
    return UserTasteProfile(user_id, list(genres), {r["movie_id"]: r["stars"] for r in ratings},
                            {r["movie_id"] for r in views})


async def popularity(conn: asyncpg.Connection) -> dict[uuid.UUID, int]:
    """Кількість різних користувачів, що дивилися або оцінили фільм за тиждень."""
    rows = await conn.fetch(f"""
        SELECT movie_id, count(DISTINCT user_id) AS users FROM (
            SELECT user_id, movie_id FROM views WHERE watched_at > now() - interval '{POPULAR_DAYS} days'
            UNION ALL
            SELECT user_id, movie_id FROM ratings WHERE rated_at > now() - interval '{POPULAR_DAYS} days') a
        GROUP BY movie_id""")
    return {r["movie_id"]: r["users"] for r in rows}


# Готові списки

async def save_list(conn: asyncpg.Connection, rl: RecommendationList) -> None:
    items = [{"movie_id": str(i.movie_id), "title": i.title, "genres": i.genres, "score": i.score,
              "reason": i.reason, "requires_upgrade": i.requires_upgrade} for i in rl.items]
    await conn.execute(
        "INSERT INTO recommendation_lists (user_id, strategy, generated_at, items) VALUES ($1, $2, $3, $4) "
        "ON CONFLICT (user_id) DO UPDATE SET strategy = EXCLUDED.strategy, generated_at = EXCLUDED.generated_at, "
        "items = EXCLUDED.items",
        rl.user_id, str(rl.strategy), rl.generated_at, items)


async def load_list(conn: asyncpg.Connection, user_id: uuid.UUID) -> RecommendationList | None:
    row = await conn.fetchrow("SELECT strategy, generated_at, items FROM recommendation_lists WHERE user_id = $1",
                              user_id)
    if row is None:
        return None
    items = [Recommendation(**{**i, "movie_id": uuid.UUID(i["movie_id"])}) for i in row["items"]]
    return RecommendationList(user_id, Strategy(row["strategy"]), row["generated_at"], items)


async def mark_dirty(conn: asyncpg.Connection, user_id: uuid.UUID, delay: float) -> None:
    # Перша подія задає час перерахунку, наступні до нього лише чекають
    await conn.execute("INSERT INTO pending_recomputes (user_id, due_at) "
                       "VALUES ($1, now() + make_interval(secs => $2)) ON CONFLICT (user_id) DO NOTHING",
                       user_id, delay)


async def mark_all_dirty(conn: asyncpg.Connection, delay: float) -> None:
    await conn.execute("INSERT INTO pending_recomputes (user_id, due_at) "
                       "SELECT user_id, now() + make_interval(secs => $1) FROM taste_profiles "
                       "ON CONFLICT (user_id) DO NOTHING", delay)


async def take_due(conn: asyncpg.Connection, limit: int) -> list[uuid.UUID]:
    """Забрати користувачів, чий час перерахунку настав (репліки не беруть тих самих)."""
    rows = await conn.fetch(
        "DELETE FROM pending_recomputes WHERE user_id IN (SELECT user_id FROM pending_recomputes "
        "WHERE due_at <= now() ORDER BY due_at LIMIT $1 FOR UPDATE SKIP LOCKED) RETURNING user_id", limit)
    return [r["user_id"] for r in rows]


# Read models

async def upsert_movie(conn: asyncpg.Connection, movie_id: uuid.UUID, title: str, genres: list[str],
                       access_tier: str) -> None:
    await conn.execute(
        "INSERT INTO movies (movie_id, title, genres, access_tier) VALUES ($1, $2, $3, $4) "
        "ON CONFLICT (movie_id) DO UPDATE SET title = EXCLUDED.title, genres = EXCLUDED.genres, "
        "access_tier = EXCLUDED.access_tier",
        movie_id, title, genres, access_tier)


async def movies(conn: asyncpg.Connection) -> list[Movie]:
    return [Movie(r["movie_id"], r["title"], list(r["genres"]), r["access_tier"])
            for r in await conn.fetch("SELECT movie_id, title, genres, access_tier FROM movies")]


async def movie_count(conn: asyncpg.Connection) -> int:
    return await conn.fetchval("SELECT count(*) FROM movies")


async def plan_tier(conn: asyncpg.Connection, user_id: uuid.UUID) -> str | None:
    """Рівень плану активної підписки або None."""
    return await conn.fetchval("SELECT tier FROM entitlements WHERE user_id = $1 AND active AND period_end > now()",
                               user_id)


async def grant(conn: asyncpg.Connection, user_id: uuid.UUID, subscription_id: uuid.UUID, tier: str,
                period_end: datetime) -> None:
    await conn.execute(
        "INSERT INTO entitlements (user_id, subscription_id, tier, active, period_end) VALUES ($1, $2, $3, true, $4) "
        "ON CONFLICT (user_id) DO UPDATE SET subscription_id = EXCLUDED.subscription_id, tier = EXCLUDED.tier, "
        "active = true, period_end = EXCLUDED.period_end",
        user_id, subscription_id, tier, period_end)


async def revoke(conn: asyncpg.Connection, user_id: uuid.UUID, subscription_id: uuid.UUID) -> None:
    await conn.execute("UPDATE entitlements SET active = false WHERE user_id = $1 AND subscription_id = $2",
                       user_id, subscription_id)

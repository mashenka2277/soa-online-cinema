"""Сховище viewing_db: сеанси, оцінки й read models (каталог, права доступу)."""
import uuid
from datetime import datetime

import asyncpg

from ..domain.viewing import Entitlement, Rating, ViewingSession
from ..generated.models import SessionStatus

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id UUID PRIMARY KEY,
    user_id    UUID NOT NULL,
    movie_id   UUID NOT NULL,
    progress   INT NOT NULL,
    status     TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions (user_id, movie_id);

CREATE TABLE IF NOT EXISTS ratings (
    user_id  UUID NOT NULL,
    movie_id UUID NOT NULL,
    stars    INT NOT NULL CHECK (stars BETWEEN 1 AND 5),
    rated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (user_id, movie_id)
);

-- Read model каталогу (movie.published / movie.updated)
CREATE TABLE IF NOT EXISTS movies (
    movie_id    UUID PRIMARY KEY,
    title       TEXT NOT NULL,
    access_tier TEXT NOT NULL
);

-- Read model прав доступу (subscription.activated / subscription.cancelled)
CREATE TABLE IF NOT EXISTS entitlements (
    user_id         UUID PRIMARY KEY,
    subscription_id UUID NOT NULL,
    tier            TEXT NOT NULL,
    active          BOOLEAN NOT NULL,
    period_end      TIMESTAMPTZ NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""

_SESSION = "session_id, user_id, movie_id, progress, status, started_at, updated_at"


async def add_session(conn: asyncpg.Connection, s: ViewingSession) -> None:
    await conn.execute(f"INSERT INTO sessions ({_SESSION}) VALUES ($1, $2, $3, $4, $5, $6, $7)",
                       s.session_id, s.user_id, s.movie_id, s.progress, str(s.status), s.started_at, s.updated_at)


async def save_session(conn: asyncpg.Connection, s: ViewingSession) -> None:
    await conn.execute("UPDATE sessions SET progress = $2, status = $3, updated_at = $4 WHERE session_id = $1",
                       s.session_id, s.progress, str(s.status), s.updated_at)


async def session_of(conn: asyncpg.Connection, user_id: uuid.UUID, session_id: uuid.UUID) -> ViewingSession | None:
    """Сеанс користувача під блокуванням; чужий - None."""
    row = await conn.fetchrow(f"SELECT {_SESSION} FROM sessions WHERE session_id = $1 AND user_id = $2 FOR UPDATE",
                              session_id, user_id)
    return ViewingSession(**{**dict(row), "status": SessionStatus(row["status"])}) if row else None


async def save_rating(conn: asyncpg.Connection, r: Rating) -> None:
    await conn.execute(
        "INSERT INTO ratings (user_id, movie_id, stars, rated_at) VALUES ($1, $2, $3, $4) "
        "ON CONFLICT (user_id, movie_id) DO UPDATE SET stars = EXCLUDED.stars, rated_at = EXCLUDED.rated_at",
        r.user_id, r.movie_id, r.stars, r.rated_at)


async def history(conn: asyncpg.Connection, user_id: uuid.UUID) -> list[asyncpg.Record]:
    """Переглянуті або оцінені фільми, від останньої активності."""
    return await conn.fetch("""
        WITH s AS (SELECT movie_id, max(progress) AS progress, bool_or(status = 'COMPLETED') AS completed,
                          max(updated_at) AS at
                   FROM sessions WHERE user_id = $1 GROUP BY movie_id),
             r AS (SELECT movie_id, stars, rated_at FROM ratings WHERE user_id = $1)
        SELECT m.movie_id, m.title, coalesce(s.progress, 0) AS progress, coalesce(s.completed, false) AS completed,
               r.stars, greatest(s.at, r.rated_at) AS last_activity_at
        FROM s FULL JOIN r USING (movie_id) JOIN movies m USING (movie_id)
        ORDER BY last_activity_at DESC""", user_id)


# Read models

async def movie_tier(conn: asyncpg.Connection, movie_id: uuid.UUID) -> str | None:
    return await conn.fetchval("SELECT access_tier FROM movies WHERE movie_id = $1", movie_id)


async def upsert_movie(conn: asyncpg.Connection, movie_id: uuid.UUID, title: str, access_tier: str) -> None:
    await conn.execute(
        "INSERT INTO movies (movie_id, title, access_tier) VALUES ($1, $2, $3) "
        "ON CONFLICT (movie_id) DO UPDATE SET title = EXCLUDED.title, access_tier = EXCLUDED.access_tier",
        movie_id, title, access_tier)


async def movie_count(conn: asyncpg.Connection) -> int:
    return await conn.fetchval("SELECT count(*) FROM movies")


async def entitlement(conn: asyncpg.Connection, user_id: uuid.UUID) -> Entitlement | None:
    row = await conn.fetchrow("SELECT tier, active, period_end FROM entitlements WHERE user_id = $1", user_id)
    return Entitlement(**row) if row else None


async def grant(conn: asyncpg.Connection, user_id: uuid.UUID, subscription_id: uuid.UUID, tier: str,
                period_end: datetime) -> None:
    await conn.execute(
        "INSERT INTO entitlements (user_id, subscription_id, tier, active, period_end) VALUES ($1, $2, $3, true, $4) "
        "ON CONFLICT (user_id) DO UPDATE SET subscription_id = EXCLUDED.subscription_id, tier = EXCLUDED.tier, "
        "active = true, period_end = EXCLUDED.period_end, updated_at = now()",
        user_id, subscription_id, tier, period_end)


async def revoke(conn: asyncpg.Connection, user_id: uuid.UUID, subscription_id: uuid.UUID) -> None:
    # Лише якщо скасовано саме ту підписку, що дала право
    await conn.execute("UPDATE entitlements SET active = false, updated_at = now() "
                       "WHERE user_id = $1 AND subscription_id = $2", user_id, subscription_id)

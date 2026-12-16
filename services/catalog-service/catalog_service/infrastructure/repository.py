"""Сховище фільмів у catalog_db."""
import uuid

import asyncpg

from ..domain.movie import Movie
from ..generated.models import AccessTier, AgeRating, Genre

SCHEMA = """
CREATE TABLE IF NOT EXISTS movies (
    movie_id         UUID PRIMARY KEY,
    title            TEXT NOT NULL,
    description      TEXT NOT NULL,
    release_year     INT NOT NULL,
    genres           TEXT[] NOT NULL,
    duration_minutes INT NOT NULL,
    age_rating       TEXT NOT NULL,
    access_tier      TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL,
    updated_at       TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS movies_genres ON movies USING GIN (genres);
"""

_COLUMNS = ("movie_id, title, description, release_year, genres, duration_minutes, age_rating, access_tier, "
            "created_at, updated_at")


def _values(movie: Movie) -> tuple:
    return (movie.movie_id, movie.title, movie.description, movie.release_year, [str(g) for g in movie.genres],
            movie.duration_minutes, str(movie.age_rating), str(movie.access_tier), movie.created_at, movie.updated_at)


def _movie(row: asyncpg.Record) -> Movie:
    return Movie(**{**dict(row), "genres": [Genre(g) for g in row["genres"]], "age_rating": AgeRating(row["age_rating"]),
                    "access_tier": AccessTier(row["access_tier"])})


async def add(conn: asyncpg.Connection, movie: Movie) -> None:
    await conn.execute(f"INSERT INTO movies ({_COLUMNS}) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
                       *_values(movie))


async def save(conn: asyncpg.Connection, movie: Movie) -> None:
    *values, _created_at, updated_at = _values(movie)
    await conn.execute(
        "UPDATE movies SET title = $2, description = $3, release_year = $4, genres = $5, duration_minutes = $6, "
        "age_rating = $7, access_tier = $8, updated_at = $9 WHERE movie_id = $1", *values, updated_at)


async def get(conn: asyncpg.Connection, movie_id: uuid.UUID, *, for_update: bool = False) -> Movie | None:
    lock = " FOR UPDATE" if for_update else ""
    row = await conn.fetchrow(f"SELECT {_COLUMNS} FROM movies WHERE movie_id = $1{lock}", movie_id)
    return _movie(row) if row else None


async def count(conn: asyncpg.Connection) -> int:
    return await conn.fetchval("SELECT count(*) FROM movies")


async def search(conn: asyncpg.Connection, genre: Genre | None, q: str | None, tier: AccessTier | None,
                 page: int, size: int) -> tuple[list[Movie], int]:
    # strpos замість LIKE: символи % і _ у запиті не працюють як шаблон
    where = ("($1::text IS NULL OR $1 = ANY (genres)) "
             "AND ($2::text IS NULL OR strpos(lower(title || ' ' || description), lower($2)) > 0) "
             "AND ($3::text IS NULL OR access_tier = $3)")
    args = (genre and str(genre), q, tier and str(tier))
    total = await conn.fetchval(f"SELECT count(*) FROM movies WHERE {where}", *args)
    rows = await conn.fetch(f"SELECT {_COLUMNS} FROM movies WHERE {where} ORDER BY title, movie_id "
                            "LIMIT $4 OFFSET $5", *args, size, (page - 1) * size)
    return [_movie(r) for r in rows], total


async def genre_counts(conn: asyncpg.Connection) -> list[tuple[Genre, int]]:
    rows = await conn.fetch("SELECT g, count(*) AS n FROM movies, unnest(genres) AS g GROUP BY g ORDER BY n DESC, g")
    return [(Genre(r["g"]), r["n"]) for r in rows]

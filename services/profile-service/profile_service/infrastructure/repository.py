"""Сховище профілів у profile_db."""
import uuid

import asyncpg

from ..domain.profile import Profile
from ..generated.models import Genre, Language

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    user_id         UUID PRIMARY KEY,
    email           TEXT NOT NULL,
    display_name    TEXT NOT NULL,
    favorite_genres TEXT[] NOT NULL,
    language        TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL
);
"""

_COLUMNS = "user_id, email, display_name, favorite_genres, language, created_at, updated_at"


def _profile(row: asyncpg.Record) -> Profile:
    return Profile(**{**dict(row), "favorite_genres": [Genre(g) for g in row["favorite_genres"]],
                      "language": Language(row["language"])})


async def add(conn: asyncpg.Connection, profile: Profile) -> bool:
    """False, якщо профіль цього користувача вже є."""
    status = await conn.execute(
        f"INSERT INTO profiles ({_COLUMNS}) VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT (user_id) DO NOTHING",
        profile.user_id, profile.email, profile.display_name, [str(g) for g in profile.favorite_genres],
        str(profile.language), profile.created_at, profile.updated_at)
    return status == "INSERT 0 1"


async def save(conn: asyncpg.Connection, profile: Profile) -> None:
    await conn.execute(
        "UPDATE profiles SET display_name = $2, favorite_genres = $3, language = $4, updated_at = $5 "
        "WHERE user_id = $1", profile.user_id, profile.display_name, [str(g) for g in profile.favorite_genres],
        str(profile.language), profile.updated_at)


async def get(conn: asyncpg.Connection, user_id: uuid.UUID, *, for_update: bool = False) -> Profile | None:
    lock = " FOR UPDATE" if for_update else ""
    row = await conn.fetchrow(f"SELECT {_COLUMNS} FROM profiles WHERE user_id = $1{lock}", user_id)
    return _profile(row) if row else None


async def page(conn: asyncpg.Connection, page: int, size: int) -> tuple[list[Profile], int]:
    total = await conn.fetchval("SELECT count(*) FROM profiles")
    rows = await conn.fetch(f"SELECT {_COLUMNS} FROM profiles ORDER BY created_at, user_id LIMIT $1 OFFSET $2",
                            size, (page - 1) * size)
    return [_profile(r) for r in rows], total

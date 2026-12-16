"""Сценарії каталогу: зміна агрегату і подія в outbox - одна транзакція."""
import json
import logging
import uuid
from importlib.resources import files

from cinema_common import db, outbox
from cinema_common.errors import NotFound, Unprocessable
from cinema_common.generated.events import MovieData

from ..domain.movie import InvalidMovie, Movie
from ..generated.models import AccessTier, Genre, MovieInput
from ..infrastructure import repository

log = logging.getLogger("catalog")

SEED_NAMESPACE = uuid.UUID("6f1c2b9e-3d4a-4f8e-9b7c-1a2d3e4f5a6b")  # стабільні id фільмів сіду


def _event(movie: Movie) -> MovieData:
    return MovieData(movie_id=movie.movie_id, title=movie.title, description=movie.description,
                     release_year=movie.release_year, genres=movie.genres, duration_minutes=movie.duration_minutes,
                     age_rating=movie.age_rating, access_tier=movie.access_tier)


async def publish_movie(data: MovieInput) -> Movie:
    try:
        movie = Movie.publish(**data.model_dump())
    except InvalidMovie as exc:
        raise Unprocessable("invalid_movie", str(exc)) from exc
    async with db.transaction() as conn:
        await repository.add(conn, movie)
        await outbox.add(conn, "movie.published", _event(movie))
    log.info("movie published", extra={"movie_id": str(movie.movie_id)})
    return movie


async def revise_movie(movie_id: uuid.UUID, data: MovieInput) -> Movie:
    async with db.transaction() as conn:
        movie = await repository.get(conn, movie_id, for_update=True)
        if movie is None:
            raise NotFound("movie_not_found", f"Movie {movie_id} not found")
        try:
            movie.revise(**data.model_dump())
        except InvalidMovie as exc:
            raise Unprocessable("invalid_movie", str(exc)) from exc
        await repository.save(conn, movie)
        await outbox.add(conn, "movie.updated", _event(movie))
    log.info("movie updated", extra={"movie_id": str(movie_id)})
    return movie


async def get_movie(movie_id: uuid.UUID) -> Movie:
    async with db.pool.acquire() as conn:
        movie = await repository.get(conn, movie_id)
    if movie is None:
        raise NotFound("movie_not_found", f"Movie {movie_id} not found")
    return movie


async def search_movies(genre: Genre | None, q: str | None, tier: AccessTier | None, page: int,
                        size: int) -> tuple[list[Movie], int]:
    async with db.pool.acquire() as conn:
        return await repository.search(conn, genre, q, tier, page, size)


async def genre_counts() -> list[tuple[Genre, int]]:
    async with db.pool.acquire() as conn:
        return await repository.genre_counts(conn)


async def seed() -> None:
    """Сід при першому старті: фільми й події movie.published."""
    items = json.loads(files("catalog_service.infrastructure").joinpath("seed_movies.json").read_text())
    async with db.transaction() as conn:
        await conn.execute("SELECT pg_advisory_xact_lock(2)")  # репліки не сідять одночасно
        if await repository.count(conn):
            return
        for item in items:
            data = MovieInput.model_validate(item)
            movie_id = uuid.uuid5(SEED_NAMESPACE, f"{data.title}:{data.release_year}")
            movie = Movie.publish(movie_id, **data.model_dump())
            await repository.add(conn, movie)
            await outbox.add(conn, "movie.published", _event(movie))
    log.info("catalog seeded with %d movies", len(items))

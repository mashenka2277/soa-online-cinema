"""Сценарії переглядів: сеанс, прогрес, оцінка, історія."""
import logging
import secrets
import uuid

from cinema_common import db, outbox
from cinema_common.errors import Forbidden, NotFound
from cinema_common.generated.events import MovieRatedData, MovieWatchedData

from ..domain.viewing import AccessDenied, Rating, ViewingSession
from ..infrastructure import repository

CDN_URL = "https://cdn.cinema.example/play"  # зовнішній CDN: лише посилання

log = logging.getLogger("viewing")


def playback_url(session: ViewingSession) -> str:
    return f"{CDN_URL}/{session.movie_id}?session={session.session_id}&token={secrets.token_urlsafe(16)}"


def _movie_not_found(movie_id: uuid.UUID) -> NotFound:
    return NotFound("movie_not_found", f"Movie {movie_id} not found")


async def start_session(user_id: uuid.UUID, movie_id: uuid.UUID) -> ViewingSession:
    async with db.transaction() as conn:
        tier = await repository.movie_tier(conn, movie_id)
        if tier is None:
            raise _movie_not_found(movie_id)
        try:
            session = ViewingSession.start(user_id, movie_id, await repository.entitlement(conn, user_id), tier)
        except AccessDenied as exc:
            raise Forbidden(exc.code, str(exc)) from exc
        await repository.add_session(conn, session)
    log.info("session %s started for movie %s", session.session_id, movie_id)
    return session


async def report_progress(user_id: uuid.UUID, session_id: uuid.UUID, progress: int) -> ViewingSession:
    async with db.transaction() as conn:
        session = await repository.session_of(conn, user_id, session_id)
        if session is None:
            raise NotFound("session_not_found", f"Session {session_id} not found")
        watched = session.report_progress(progress)
        await repository.save_session(conn, session)
        if watched:
            await outbox.add(conn, "movie.watched", MovieWatchedData(
                user_id=user_id, movie_id=session.movie_id, session_id=session_id, progress=progress,
                watched_at=session.updated_at))
    return session


async def rate(user_id: uuid.UUID, movie_id: uuid.UUID, stars: int) -> Rating:
    rating = Rating.give(user_id, movie_id, stars)
    async with db.transaction() as conn:
        if await repository.movie_tier(conn, movie_id) is None:
            raise _movie_not_found(movie_id)
        await repository.save_rating(conn, rating)
        await outbox.add(conn, "movie.rated", MovieRatedData(user_id=user_id, movie_id=movie_id, stars=stars,
                                                             rated_at=rating.rated_at))
    return rating


async def history(user_id: uuid.UUID) -> list[dict]:
    async with db.pool.acquire() as conn:
        return [dict(r) for r in await repository.history(conn, user_id)]

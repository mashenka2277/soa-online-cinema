"""Агрегат Movie."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from ..generated.models import AccessTier, AgeRating, Genre

MAX_GENRES = 3


class InvalidMovie(ValueError):
    """Порушено інваріант фільму."""


@dataclass
class Movie:
    movie_id: uuid.UUID
    title: str
    description: str
    release_year: int
    genres: list[Genre]  # перший жанр - основний
    duration_minutes: int
    age_rating: AgeRating
    access_tier: AccessTier
    created_at: datetime
    updated_at: datetime

    @classmethod
    def publish(cls, movie_id: uuid.UUID | None = None, **details) -> Movie:
        now = datetime.now(UTC)
        movie = cls(movie_id=movie_id or uuid.uuid4(), created_at=now, updated_at=now, **details)
        movie._check()
        return movie

    def revise(self, **details) -> None:
        replace(self, **details)._check()  # спершу перевірка копії: агрегат не лишається невалідним
        for name, value in details.items():
            setattr(self, name, value)
        self.updated_at = datetime.now(UTC)

    @property
    def primary_genre(self) -> Genre:
        return self.genres[0]

    def _check(self) -> None:
        if not self.title.strip():
            raise InvalidMovie("title must not be blank")
        if not 1 <= len(self.genres) <= MAX_GENRES or len(set(self.genres)) != len(self.genres):
            raise InvalidMovie(f"a movie has 1 to {MAX_GENRES} distinct genres")

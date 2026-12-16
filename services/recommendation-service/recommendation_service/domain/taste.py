"""Смаковий профіль користувача: улюблені жанри з профілю, оцінки й перегляди."""
from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field

FAVORITE_WEIGHT = 1.0
WATCHED_WEIGHT = 0.25
STAR_WEIGHT = {1: -1.0, 2: -0.5, 3: 0.0, 4: 0.5, 5: 1.0}  # 4-5 підсилюють жанр, 1-2 послаблюють
LIKED_FROM = 4


@dataclass
class UserTasteProfile:
    user_id: uuid.UUID
    favorite_genres: list[str]
    ratings: dict[uuid.UUID, int] = field(default_factory=dict)
    watched: set[uuid.UUID] = field(default_factory=set)

    @property
    def is_cold(self) -> bool:
        """Немає ні оцінок, ні переглядів: лише жанри з профілю (cold start)."""
        return not self.ratings and not self.watched

    def seen(self) -> set[uuid.UUID]:
        return self.watched | set(self.ratings)

    def liked(self) -> dict[uuid.UUID, int]:
        return {movie_id: stars for movie_id, stars in self.ratings.items() if stars >= LIKED_FROM}

    def genre_affinity(self, movie_genres: dict[uuid.UUID, list[str]]) -> dict[str, float]:
        """GenreAffinity 0..1: сума ваг жанру, поділена на найбільшу; від'ємні відкидаються."""
        raw: dict[str, float] = defaultdict(float)
        for genre in self.favorite_genres:
            raw[genre] += FAVORITE_WEIGHT
        for movie_id in self.watched:
            for genre in movie_genres.get(movie_id, ()):
                raw[genre] += WATCHED_WEIGHT
        for movie_id, stars in self.ratings.items():
            for genre in movie_genres.get(movie_id, ()):
                raw[genre] += STAR_WEIGHT[stars]
        top = max(raw.values(), default=0.0)
        if top <= 0:
            return {}
        return {genre: value / top for genre, value in raw.items() if value > 0}

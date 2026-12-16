"""Список рекомендацій: гібридний контентний скоринг, різноманітність, пояснення."""
from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from ..generated.models import Strategy
from .taste import UserTasteProfile

W_GENRE, W_SIMILAR, W_POPULAR = 0.5, 0.3, 0.2
TOP = 10
MAX_PER_GENRE = 3  # на основний жанр у топ-10
SIZE = 50  # зберігається стільки, скільки дозволяє limit
TIER_RANK = {"basic": 1, "standard": 2, "premium": 3}


def genre_title(genre: str) -> str:
    return "-".join(part.capitalize() for part in genre.split("-"))


def jaccard(a: list[str], b: list[str]) -> float:
    return len(set(a) & set(b)) / len(set(a) | set(b))


@dataclass(frozen=True)
class Movie:
    """Фільм з read model каталогу."""
    movie_id: uuid.UUID
    title: str
    genres: list[str]
    access_tier: str


@dataclass(frozen=True)
class Recommendation:
    movie_id: uuid.UUID
    title: str
    genres: list[str]
    score: float
    reason: str
    requires_upgrade: bool


@dataclass
class RecommendationList:
    user_id: uuid.UUID
    strategy: Strategy
    generated_at: datetime
    items: list[Recommendation]

    @classmethod
    def build(cls, taste: UserTasteProfile, movies: list[Movie], popularity: dict[uuid.UUID, int],
              plan_tier: str | None) -> RecommendationList:
        """score = 0.5*genre_affinity + 0.3*similarity_to_liked + 0.2*popularity."""
        by_id = {m.movie_id: m for m in movies}
        affinity = taste.genre_affinity({m.movie_id: m.genres for m in movies})
        liked = [(by_id[m], stars) for m, stars in taste.liked().items() if m in by_id]
        top_popularity = max(popularity.values(), default=0)
        plan_rank = TIER_RANK.get(plan_tier, 0)
        seen = taste.seen()

        scored = []
        for movie in movies:
            if movie.movie_id in seen:
                continue
            genre_score = sum(affinity.get(g, 0.0) for g in movie.genres) / len(movie.genres)
            similar, source = max(((jaccard(movie.genres, m.genres), (m, stars)) for m, stars in liked),
                                  default=(0.0, None), key=lambda pair: pair[0])
            popular = popularity.get(movie.movie_id, 0) / top_popularity if top_popularity else 0.0
            parts = {"genre": W_GENRE * genre_score, "similar": W_SIMILAR * similar, "popular": W_POPULAR * popular}
            scored.append(Recommendation(
                movie_id=movie.movie_id, title=movie.title, genres=movie.genres, score=round(sum(parts.values()), 3),
                reason=_reason(parts, movie, affinity, taste.favorite_genres, source),
                requires_upgrade=plan_rank < TIER_RANK[movie.access_tier]))
        scored.sort(key=lambda r: (-r.score, r.title))
        strategy = Strategy.COLD_START if taste.is_cold else Strategy.PERSONALIZED
        return cls(taste.user_id, strategy, datetime.now(UTC), _diversify(scored)[:SIZE])

    def with_reasons(self, reasons: list[str]) -> RecommendationList:
        """Нові пояснення для перших позицій (LLM), решта без змін."""
        items = [replace(item, reason=reason) for item, reason in zip(self.items, reasons, strict=False)]
        return replace(self, items=items + self.items[len(items):])


def _reason(parts: dict[str, float], movie: Movie, affinity: dict[str, float], favorites: list[str],
            source: tuple[Movie, int] | None) -> str:
    """Пояснення за найбільшою складовою score."""
    main = max(parts, key=parts.get)
    if parts[main] == 0:
        return f"Something new for you: {genre_title(movie.genres[0])}"
    if main == "similar":
        liked, stars = source
        return f"Because you rated {liked.title} {stars}★"
    if main == "genre":
        genre = max(movie.genres, key=lambda g: affinity.get(g, 0.0))
        if genre in favorites:
            return f"Matches your favourite genre: {genre_title(genre)}"
        return f"Because you enjoy {genre_title(genre)} movies"
    return "Popular this week"


def _diversify(ranked: list[Recommendation]) -> list[Recommendation]:
    """У топ-10 не більше MAX_PER_GENRE фільмів одного основного жанру; відкладені йдуть після."""
    top, deferred, per_genre = [], [], Counter()
    for item in ranked:
        if len(top) < TOP and per_genre[item.genres[0]] < MAX_PER_GENRE:
            top.append(item)
            per_genre[item.genres[0]] += 1
        else:
            deferred.append(item)
    return top + sorted(deferred, key=lambda r: (-r.score, r.title))

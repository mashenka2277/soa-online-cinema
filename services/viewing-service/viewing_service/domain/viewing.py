"""Перегляди: право доступу (read model), сеанс перегляду, оцінка."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from ..generated.models import SessionStatus

TIER_RANK = {"basic": 1, "standard": 2, "premium": 3}
COMPLETED_AT = 90  # %, після цього фільм вважається переглянутим


class AccessDenied(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


@dataclass(frozen=True)
class Entitlement:
    """Право доступу з подій subscription.*: найвищий рівень фільмів плану."""
    tier: str
    active: bool
    period_end: datetime

    @staticmethod
    def check(entitlement: Entitlement | None, movie_tier: str) -> None:
        """Дивитися можна, якщо підписка активна і rank(план) >= rank(фільм)."""
        if entitlement is None or not entitlement.active or entitlement.period_end <= datetime.now(UTC):
            raise AccessDenied("subscription_required", "An active subscription is required to watch movies")
        if TIER_RANK[entitlement.tier] < TIER_RANK[movie_tier]:
            raise AccessDenied("plan_upgrade_required",
                               f"Your {entitlement.tier} plan does not include {movie_tier} movies")


@dataclass
class ViewingSession:
    session_id: uuid.UUID
    user_id: uuid.UUID
    movie_id: uuid.UUID
    progress: int
    status: SessionStatus
    started_at: datetime
    updated_at: datetime

    @classmethod
    def start(cls, user_id: uuid.UUID, movie_id: uuid.UUID, entitlement: Entitlement | None,
              movie_tier: str) -> ViewingSession:
        Entitlement.check(entitlement, movie_tier)
        now = datetime.now(UTC)
        return cls(uuid.uuid4(), user_id, movie_id, 0, SessionStatus.IN_PROGRESS, now, now)

    def report_progress(self, progress: int) -> bool:
        """True, якщо фільм щойно переглянуто (movie.watched - один раз на сеанс)."""
        self.progress = progress
        self.updated_at = datetime.now(UTC)
        if self.status == SessionStatus.IN_PROGRESS and progress >= COMPLETED_AT:
            self.status = SessionStatus.COMPLETED
            return True
        return False


@dataclass
class Rating:
    """Одна оцінка на (користувач, фільм); повторна замінює попередню."""
    user_id: uuid.UUID
    movie_id: uuid.UUID
    stars: int
    rated_at: datetime

    @classmethod
    def give(cls, user_id: uuid.UUID, movie_id: uuid.UUID, stars: int) -> Rating:
        if not 1 <= stars <= 5:
            raise ValueError("stars must be between 1 and 5")
        return cls(user_id, movie_id, stars, datetime.now(UTC))

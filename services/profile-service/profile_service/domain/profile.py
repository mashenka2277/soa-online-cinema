"""Агрегат Profile: ідентифікується sub з Keycloak."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from ..generated.models import Genre, Language

MAX_GENRES = 5


class InvalidProfile(ValueError):
    """Порушено інваріант профілю."""


@dataclass
class Profile:
    user_id: uuid.UUID
    email: str
    display_name: str
    favorite_genres: list[Genre]
    language: Language
    created_at: datetime
    updated_at: datetime

    @classmethod
    def create(cls, user_id: uuid.UUID, email: str, display_name: str, favorite_genres: list[Genre],
               language: Language) -> Profile:
        now = datetime.now(UTC)
        profile = cls(user_id, email, display_name.strip(), favorite_genres, language, now, now)
        profile._check()
        return profile

    def change(self, **changes) -> bool:
        """Застосовує зміни; True, якщо щось змінилося."""
        if "display_name" in changes:
            changes["display_name"] = changes["display_name"].strip()
        changed = {k: v for k, v in changes.items() if getattr(self, k) != v}
        replace(self, **changed)._check()  # спершу перевірка копії: агрегат не лишається невалідним
        for name, value in changed.items():
            setattr(self, name, value)
        if changed:
            self.updated_at = datetime.now(UTC)
        return bool(changed)

    def _check(self) -> None:
        if not self.display_name:
            raise InvalidProfile("display_name must not be blank")
        if len(self.favorite_genres) > MAX_GENRES or len(set(self.favorite_genres)) != len(self.favorite_genres):
            raise InvalidProfile(f"favorite_genres has up to {MAX_GENRES} distinct genres")

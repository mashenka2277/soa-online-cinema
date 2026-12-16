"""Сценарії профілю: зміна агрегату і подія в outbox - одна транзакція."""
import logging
import uuid

from cinema_common import db, outbox
from cinema_common.auth import Principal
from cinema_common.errors import Conflict, NotFound, Unprocessable
from cinema_common.generated.events import ProfileData
from pydantic import ValidationError

from ..domain.profile import InvalidProfile, Profile
from ..generated.models import ProfileCreate, ProfileUpdate
from ..infrastructure import repository

log = logging.getLogger("profile")


def _event(profile: Profile) -> ProfileData:
    return ProfileData(user_id=profile.user_id, email=profile.email, display_name=profile.display_name,
                       favorite_genres=profile.favorite_genres, language=profile.language)


def _not_found(user_id: uuid.UUID) -> NotFound:
    return NotFound("profile_not_found", f"Profile {user_id} not found")


async def create_profile(owner: Principal, data: ProfileCreate) -> Profile:
    """Онбординг: профіль власника токена й profile.created."""
    if not owner.email:
        raise Unprocessable("email_required", "The access token has no email claim")
    try:
        profile = Profile.create(uuid.UUID(owner.user_id), owner.email, **data.model_dump())
    except InvalidProfile as exc:
        raise Unprocessable("invalid_profile", str(exc)) from exc
    try:
        event = _event(profile)
    except ValidationError as exc:
        # Keycloak приймає адреси, які контракт події відхиляє (напр. домен .local)
        raise Unprocessable("invalid_email", f"Email {owner.email} is not accepted") from exc
    async with db.transaction() as conn:
        if not await repository.add(conn, profile):
            raise Conflict("profile_exists", "Profile already exists")
        await outbox.add(conn, "profile.created", event)
    log.info("profile created", extra={"user_id": str(profile.user_id)})
    return profile


async def update_profile(owner: Principal, data: ProfileUpdate) -> Profile:
    changes = data.model_dump(exclude_unset=True)
    if not changes or None in changes.values():
        raise Unprocessable("invalid_profile", "Provide at least one non-null field to change")
    user_id = uuid.UUID(owner.user_id)
    async with db.transaction() as conn:
        profile = await repository.get(conn, user_id, for_update=True)
        if profile is None:
            raise _not_found(user_id)
        try:
            changed = profile.change(**changes)
        except InvalidProfile as exc:
            raise Unprocessable("invalid_profile", str(exc)) from exc
        if changed:
            await repository.save(conn, profile)
            await outbox.add(conn, "profile.updated", _event(profile))
    return profile


async def get_profile(user_id: uuid.UUID) -> Profile:
    async with db.pool.acquire() as conn:
        profile = await repository.get(conn, user_id)
    if profile is None:
        raise _not_found(user_id)
    return profile


async def list_profiles(page: int, size: int) -> tuple[list[Profile], int]:
    async with db.pool.acquire() as conn:
        return await repository.page(conn, page, size)

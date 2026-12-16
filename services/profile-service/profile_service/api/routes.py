"""REST API профілю за contracts/openapi/profile.yaml."""
import uuid
from typing import Annotated

from cinema_common.auth import Principal, require_scopes
from fastapi import APIRouter, Depends, Query, Response

from ..application import profiles
from ..domain.profile import Profile as ProfileAggregate
from ..generated.models import Profile, ProfileCreate, ProfilePage, ProfileUpdate

router = APIRouter(prefix="/api/profiles")
Reader = Annotated[Principal, Depends(require_scopes("profile.read"))]
Writer = Annotated[Principal, Depends(require_scopes("profile.write"))]
ServiceAccount = Annotated[Principal, Depends(require_scopes("profiles.read.all"))]


def _dto(profile: ProfileAggregate) -> Profile:
    return Profile.model_validate(profile, from_attributes=True)


# /me оголошено раніше за /{user_id}
@router.post("/me", status_code=201, tags=["me"], operation_id="createMyProfile",
             summary="Onboarding after registration")
async def create_my_profile(body: ProfileCreate, response: Response, owner: Writer) -> Profile:
    profile = await profiles.create_profile(owner, body)
    response.headers["Location"] = "/api/profiles/me"
    return _dto(profile)


@router.get("/me", tags=["me"], operation_id="getMyProfile", summary="Profile of the authenticated user")
async def get_my_profile(owner: Reader) -> Profile:
    return _dto(await profiles.get_profile(uuid.UUID(owner.user_id)))


@router.patch("/me", tags=["me"], operation_id="updateMyProfile",
              summary="Change display name, favourite genres or language")
async def update_my_profile(body: ProfileUpdate, owner: Writer) -> Profile:
    return _dto(await profiles.update_profile(owner, body))


@router.get("", tags=["admin"], operation_id="listProfiles", summary="All profiles (service accounts)")
async def list_profiles(
    _: ServiceAccount,
    page: Annotated[int, Query(ge=1, le=10000)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ProfilePage:
    items, total = await profiles.list_profiles(page, size)
    return ProfilePage(items=[_dto(p) for p in items], page=page, size=size, total=total)


@router.get("/{user_id}", tags=["admin"], operation_id="getProfile", summary="Profile by user id (service accounts)")
async def get_profile(user_id: uuid.UUID, _: ServiceAccount) -> Profile:
    return _dto(await profiles.get_profile(user_id))

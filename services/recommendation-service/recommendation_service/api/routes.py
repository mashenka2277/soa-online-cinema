"""REST API рекомендацій за contracts/openapi/recommendation.yaml."""
import uuid
from typing import Annotated

from cinema_common.auth import Principal, require_scopes
from fastapi import APIRouter, Depends, Query

from ..application import recommendations
from ..domain.recommendation import RecommendationList as ListAggregate
from ..generated.models import Recommendation, RecommendationList

router = APIRouter(prefix="/api/recommendations")
Reader = Annotated[Principal, Depends(require_scopes("recommendations.read"))]
Service = Annotated[Principal, Depends(require_scopes("recommendations.read.all"))]
Limit = Annotated[int, Query(ge=1, le=50)]


def _dto(rl: ListAggregate) -> RecommendationList:
    return RecommendationList(user_id=rl.user_id, strategy=rl.strategy, generated_at=rl.generated_at,
                              items=[Recommendation(**vars(i)) for i in rl.items])


@router.get("/me", tags=["me"], operation_id="getMyRecommendations",
            summary="Recommendations of the authenticated user")
async def get_my_recommendations(owner: Reader, limit: Limit = 10) -> RecommendationList:
    return _dto(await recommendations.get(uuid.UUID(owner.user_id), limit))


@router.post("/me/refresh", tags=["me"], operation_id="refreshMyRecommendations",
             summary="Recompute recommendations now")
async def refresh_my_recommendations(owner: Reader, limit: Limit = 10) -> RecommendationList:
    return _dto(await recommendations.refresh(uuid.UUID(owner.user_id), limit))


@router.get("/users/{user_id}", tags=["admin"], operation_id="getUserRecommendations",
            summary="Recommendations of any user (service accounts)")
async def get_user_recommendations(user_id: uuid.UUID, _: Service, limit: Limit = 10) -> RecommendationList:
    return _dto(await recommendations.get(user_id, limit))

"""REST API підписок за contracts/openapi/subscription.yaml."""
import uuid
from typing import Annotated

from cinema_common.auth import Principal, require_scopes
from fastapi import APIRouter, Depends, Response

from ..application import orchestrator, subscriptions
from ..domain.plan import CURRENCY, PLANS
from ..domain.saga import SubscriptionSaga as SagaAggregate
from ..domain.subscription import Subscription as SubscriptionAggregate
from ..generated.models import (
    BillingPeriod,
    Money,
    Plan,
    PlanList,
    Subscription,
    SubscriptionCreate,
    SubscriptionSaga,
)

router = APIRouter(prefix="/api/subscriptions")
Reader = Annotated[Principal, Depends(require_scopes("subscription.read"))]
Writer = Annotated[Principal, Depends(require_scopes("subscription.write"))]


def _dto(sub: SubscriptionAggregate, saga: SagaAggregate) -> Subscription:
    return Subscription(
        subscription_id=sub.subscription_id, user_id=sub.user_id, plan_code=sub.plan_code,
        price=Money(amount=f"{sub.price:.2f}", currency=sub.currency), status=sub.status,
        period_start=sub.period_start, period_end=sub.period_end, failure_reason=sub.failure_reason,
        saga=SubscriptionSaga(saga_id=saga.saga_id, status=saga.status, step=saga.step, expires_at=saga.expires_at,
                              updated_at=saga.updated_at),
        created_at=sub.created_at, updated_at=sub.updated_at)


@router.get("/plans", tags=["plans"], operation_id="listPlans", summary="Available plans")
async def list_plans() -> PlanList:
    return PlanList(items=[
        Plan(code=p.code, name=p.name, rank=p.rank, price=Money(amount=f"{p.price:.2f}", currency=CURRENCY),
             billing_period=BillingPeriod.MONTHLY, tiers=p.tiers, max_quality=p.max_quality)
        for p in sorted(PLANS.values(), key=lambda p: p.rank)])


@router.post("", status_code=202, tags=["subscriptions"], operation_id="createSubscription",
             summary="Subscribe to a plan")
async def create_subscription(body: SubscriptionCreate, response: Response, owner: Writer) -> Subscription:
    sub, saga = await orchestrator.start(uuid.UUID(owner.user_id), body.plan_code, body.card_token)
    response.headers["Location"] = f"/api/subscriptions/{sub.subscription_id}"
    return _dto(sub, saga)


# /me оголошено раніше за /{subscription_id}
@router.get("/me", tags=["subscriptions"], operation_id="getMySubscription",
            summary="Latest subscription of the authenticated user")
async def get_my_subscription(owner: Reader) -> Subscription:
    return _dto(*await subscriptions.current(uuid.UUID(owner.user_id)))


@router.post("/me/cancel", tags=["subscriptions"], operation_id="cancelMySubscription",
             summary="Cancel the active subscription")
async def cancel_my_subscription(owner: Writer) -> Subscription:
    return _dto(*await subscriptions.cancel(uuid.UUID(owner.user_id)))


@router.get("/{subscription_id}", tags=["subscriptions"], operation_id="getSubscription",
            summary="Subscription of the authenticated user by id")
async def get_subscription(subscription_id: uuid.UUID, owner: Reader) -> Subscription:
    return _dto(*await subscriptions.by_id(uuid.UUID(owner.user_id), subscription_id))

"""Сценарії підписки поза SAGA: перегляд і скасування."""
import logging
import uuid
from datetime import UTC, datetime

from cinema_common import db, outbox
from cinema_common.errors import Conflict, NotFound
from cinema_common.generated.events import SubscriptionCancelledData

from ..domain.saga import SubscriptionSaga
from ..domain.subscription import InvalidTransition, Subscription
from ..infrastructure import repository

log = logging.getLogger("subscription")


def _not_found() -> NotFound:
    return NotFound("subscription_not_found", "Subscription not found")


async def current(user_id: uuid.UUID) -> tuple[Subscription, SubscriptionSaga]:
    async with db.pool.acquire() as conn:
        saga_id = await repository.latest_saga_id(conn, user_id)
        pair = saga_id and await repository.by_saga(conn, saga_id, for_update=False)
    if not pair:
        raise _not_found()
    return pair


async def by_id(user_id: uuid.UUID, subscription_id: uuid.UUID) -> tuple[Subscription, SubscriptionSaga]:
    async with db.pool.acquire() as conn:
        saga_id = await repository.saga_id_of(conn, user_id, subscription_id)  # чужа підписка -> 404
        pair = saga_id and await repository.by_saga(conn, saga_id, for_update=False)
    if not pair:
        raise _not_found()
    return pair


async def cancel(user_id: uuid.UUID) -> tuple[Subscription, SubscriptionSaga]:
    """Доступ припиняється одразу; subscription.cancelled."""
    async with db.transaction() as conn:
        saga_id = await repository.latest_saga_id(conn, user_id)
        pair = saga_id and await repository.by_saga(conn, saga_id)
        if not pair:
            raise _not_found()
        sub, saga = pair
        try:
            sub.cancel()
        except InvalidTransition as exc:
            raise Conflict("invalid_transition", str(exc)) from exc
        await repository.save(conn, sub, saga)
        await outbox.add(conn, "subscription.cancelled", SubscriptionCancelledData(
            subscription_id=sub.subscription_id, user_id=sub.user_id, plan_code=str(sub.plan_code),
            cancelled_at=datetime.now(UTC)))
    log.info("subscription %s cancelled", sub.subscription_id)
    return sub, saga

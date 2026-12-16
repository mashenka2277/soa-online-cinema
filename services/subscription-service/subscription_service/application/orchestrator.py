"""Оркестратор SAGA оформлення підписки: команди billing і реакції на його відповіді."""
import logging
import os
import uuid
from datetime import timedelta

import asyncpg
from cinema_common import db, outbox
from cinema_common.errors import Conflict
from cinema_common.generated.events import (
    BillingChargeData,
    BillingRefundData,
    Money,
    PaymentFailed,
    PaymentRefunded,
    PaymentSucceeded,
    RefundReason,
    SubscriptionActivatedData,
    SubscriptionFailureReason,
    SubscriptionPaymentFailedData,
)
from cinema_common.logs import correlation_id

from ..domain.plan import PLANS
from ..domain.saga import SubscriptionSaga
from ..domain.subscription import Subscription
from ..generated.models import PlanCode
from ..infrastructure import repository

SAGA_TIMEOUT = timedelta(seconds=float(os.getenv("SAGA_TIMEOUT_SECONDS", "20")))
PERIOD = timedelta(seconds=float(os.getenv("SUBSCRIPTION_PERIOD_SECONDS", "2592000")))

log = logging.getLogger("saga")


async def start(user_id: uuid.UUID, plan_code: PlanCode, card_token: str) -> tuple[Subscription, SubscriptionSaga]:
    """Крок 1: підписка PENDING_PAYMENT, SAGA STARTED і команда billing.charge - одна транзакція."""
    sub = Subscription.request(user_id, plan_code)
    saga = SubscriptionSaga.start(sub.subscription_id, sub.created_at, SAGA_TIMEOUT)
    command = BillingChargeData(saga_id=saga.saga_id, subscription_id=sub.subscription_id, user_id=user_id,
                                amount=Money(amount=f"{sub.price:.2f}", currency=sub.currency),
                                card_token=card_token, idempotency_key=saga.idempotency_key)
    async with db.transaction() as conn:
        try:
            await repository.add(conn, sub, saga)
        except repository.OpenSubscriptionExists as exc:
            raise Conflict("subscription_exists",
                           "User already has a pending, active or past-due subscription") from exc
        await outbox.add(conn, "billing.charge", command, correlation=str(saga.saga_id))
    log.info("saga %s started: %s plan, charge %s UAH", saga.saga_id, plan_code, command.amount.amount)
    return sub, saga


async def on_payment_succeeded(conn: asyncpg.Connection, event: PaymentSucceeded) -> None:
    """Крок 2a: оплата пройшла -> активація, SAGA COMPLETED."""
    pair = await repository.by_saga(conn, event.data.saga_id)
    if pair is None:
        log.warning("payment.succeeded for unknown saga %s", event.data.saga_id)
        return
    sub, saga = pair
    if not saga.waiting_for_payment:
        # Пізня відповідь після таймауту: billing.refund уже надіслано, billing поверне кошти
        log.info("late payment.succeeded for %s saga, refund already requested", saga.status)
        return
    sub.activate(PERIOD)
    saga.complete()
    await repository.save(conn, sub, saga)
    plan = PLANS[sub.plan_code]
    await outbox.add(conn, "subscription.activated", SubscriptionActivatedData(
        subscription_id=sub.subscription_id, user_id=sub.user_id, plan_code=str(sub.plan_code), tier=str(plan.tier),
        period_start=sub.period_start, period_end=sub.period_end))
    log.info("saga %s completed: subscription %s ACTIVE", saga.saga_id, sub.subscription_id)


async def on_payment_failed(conn: asyncpg.Connection, event: PaymentFailed) -> None:
    """Крок 2b: оплата відхилена -> PAYMENT_FAILED, SAGA COMPENSATED (списання не було)."""
    pair = await repository.by_saga(conn, event.data.saga_id)
    if pair is None:
        log.warning("payment.failed for unknown saga %s", event.data.saga_id)
        return
    sub, saga = pair
    if not saga.waiting_for_payment:
        saga.close_refund()  # після таймауту: гроші не списано, повертати нічого
        await repository.save(conn, sub, saga)
        return
    reason = SubscriptionFailureReason(event.data.reason)
    sub.fail_payment(reason)
    saga.compensate()
    await repository.save(conn, sub, saga)
    await _payment_failed_event(conn, sub)
    log.info("saga %s compensated: payment failed (%s)", saga.saga_id, reason)


async def on_payment_refunded(conn: asyncpg.Connection, event: PaymentRefunded) -> None:
    """Компенсацію виконано: пізнє списання повернено."""
    pair = await repository.by_saga(conn, event.data.saga_id)
    if pair is None:
        return
    sub, saga = pair
    saga.close_refund()
    await repository.save(conn, sub, saga)
    log.info("saga %s: late charge refunded", saga.saga_id)


async def check_timeouts() -> None:
    """Крок 2c (фонова задача): немає відповіді до expires_at -> PAYMENT_FAILED(timeout) + billing.refund."""
    async with db.pool.acquire() as conn:
        expired = await repository.expired_sagas(conn)
    for saga_id in expired:
        token = correlation_id.set(str(saga_id))
        try:
            async with db.transaction() as conn:
                sub, saga = await repository.by_saga(conn, saga_id)
                if not saga.waiting_for_payment:
                    continue  # відповідь billing встигла раніше
                sub.fail_payment(SubscriptionFailureReason.TIMEOUT)
                saga.time_out()
                await repository.save(conn, sub, saga)
                await outbox.add(conn, "billing.refund", BillingRefundData(
                    saga_id=saga.saga_id, subscription_id=sub.subscription_id, user_id=sub.user_id,
                    idempotency_key=saga.idempotency_key, reason=RefundReason.TIMEOUT))
                await _payment_failed_event(conn, sub)
            log.info("saga %s timed out: compensating with billing.refund", saga_id)
        finally:
            correlation_id.reset(token)


async def _payment_failed_event(conn: asyncpg.Connection, sub: Subscription) -> None:
    await outbox.add(conn, "subscription.payment_failed", SubscriptionPaymentFailedData(
        subscription_id=sub.subscription_id, user_id=sub.user_id, plan_code=str(sub.plan_code),
        reason=sub.failure_reason))

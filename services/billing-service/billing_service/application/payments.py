"""Сценарії оплати: команди SAGA приймаються транзакційно, виклики провайдера - окремою фоновою задачею."""
import logging
import uuid
from decimal import Decimal

import asyncpg
from cinema_common import db, outbox
from cinema_common.generated.events import (
    BillingCharge,
    BillingRefund,
    Money,
    PaymentFailedData,
    PaymentRefundedData,
    PaymentSucceededData,
)
from cinema_common.logs import correlation_id

from ..domain.payment import Payment
from ..generated.models import PaymentStatus
from ..infrastructure import provider_acl, repository

log = logging.getLogger("billing")


def _ids(p: Payment) -> dict:
    return {"saga_id": p.saga_id, "subscription_id": p.subscription_id, "user_id": p.user_id,
            "payment_id": p.payment_id, "amount": Money(amount=f"{p.amount:.2f}", currency=p.currency)}


async def on_charge(conn: asyncpg.Connection, command: BillingCharge) -> None:
    """billing.charge: платіж PENDING; списання виконає process_payments."""
    data = command.data
    payment = Payment.start(data.saga_id, data.subscription_id, data.user_id, Decimal(data.amount.amount),
                            str(data.amount.currency), data.card_token, data.idempotency_key)
    if await repository.add(conn, payment):
        log.info("payment %s pending", payment.payment_id, extra={"idempotency_key": data.idempotency_key})
    else:
        log.info("charge %s already received, not charging twice", data.idempotency_key)


async def on_refund(conn: asyncpg.Connection, command: BillingRefund) -> None:
    """billing.refund (компенсація SAGA): повернення, якщо гроші списано або ще можуть списатися."""
    payment = await repository.by_key(conn, command.data.idempotency_key)
    if payment is None:
        log.warning("refund for unknown charge %s ignored", command.data.idempotency_key)
        return
    if payment.request_refund():
        await repository.save(conn, payment)
        log.info("refund requested for payment %s (%s)", payment.payment_id, payment.status)
    else:
        log.info("payment %s is %s, nothing to refund", payment.payment_id, payment.status)


async def process_payments() -> None:
    """Фонова задача: списання PENDING-платежів і повернення за запитом SAGA."""
    async with db.pool.acquire() as conn:
        payments = await repository.open_payments(conn)
    for payment in payments:
        token = correlation_id.set(str(payment.saga_id))  # кореляція SAGA в логах і подіях
        try:
            if payment.status == PaymentStatus.PENDING:
                await _charge(payment)
            else:
                await _refund(payment)
        finally:
            correlation_id.reset(token)


async def _charge(snapshot: Payment) -> None:
    # Виклик провайдера поза транзакцією БД; ключ ідемпотентності захищає від подвійного списання
    result = await provider_acl.charge(snapshot.payment_id, snapshot.amount, snapshot.currency,
                                       snapshot.card_token, snapshot.idempotency_key)
    if result.succeeded is None:
        return
    async with db.transaction() as conn:
        payment = await repository.get(conn, snapshot.payment_id)
        if payment.status != PaymentStatus.PENDING:
            return
        if result.succeeded:
            payment.succeed(result.charge_id)
            await outbox.add(conn, "payment.succeeded", PaymentSucceededData(**_ids(payment)))
        else:
            payment.fail(result.reason)
            await outbox.add(conn, "payment.failed", PaymentFailedData(**_ids(payment), reason=result.reason))
        await repository.save(conn, payment)
    log.info("payment %s %s", payment.payment_id, payment.status)


async def _refund(snapshot: Payment) -> None:
    if not await provider_acl.refund(snapshot.payment_id, snapshot.provider_charge_id):
        return
    async with db.transaction() as conn:
        payment = await repository.get(conn, snapshot.payment_id)
        if payment.status != PaymentStatus.SUCCEEDED:
            return
        payment.refund()
        await repository.save(conn, payment)
        await outbox.add(conn, "payment.refunded", PaymentRefundedData(**_ids(payment)))
    log.info("payment %s refunded", payment.payment_id)


async def payments_of(user_id: uuid.UUID) -> list[Payment]:
    async with db.pool.acquire() as conn:
        return await repository.of_user(conn, user_id)

"""Сценарії сповіщень: подія -> лист у журналі (транзакційно), відправка - окремою фоновою задачею."""
import logging
import uuid

import asyncpg
from cinema_common import db
from cinema_common.generated.events import (
    PaymentRefunded,
    ProfileCreated,
    ProfileUpdated,
    SubscriptionActivated,
    SubscriptionCancelled,
    SubscriptionPaymentFailed,
)
from cinema_common.logs import correlation_id

from ..domain import templates
from ..domain.notification import Notification
from ..generated.models import Template
from ..infrastructure import repository, smtp_sender

log = logging.getLogger("notifications")


async def _notify(conn: asyncpg.Connection, user_id: uuid.UUID, template: Template, **context: str) -> None:
    """Лист за шаблоном; одержувач - з read model профілів."""
    recipient = await repository.recipient(conn, user_id)
    if recipient is None:
        log.warning("no profile for user %s, %s email skipped", user_id, template)
        return
    subject, body = templates.render(template, name=recipient["display_name"], **context)
    notification = Notification.create(user_id, recipient["email"], template, subject, body, correlation_id.get())
    await repository.add(conn, notification)
    log.info("%s email queued for %s", template, recipient["email"])


async def on_profile_created(conn: asyncpg.Connection, event: ProfileCreated) -> None:
    d = event.data
    await repository.upsert_recipient(conn, d.user_id, str(d.email), d.display_name)
    await _notify(conn, d.user_id, Template.WELCOME)


async def on_profile_updated(conn: asyncpg.Connection, event: ProfileUpdated) -> None:
    d = event.data
    await repository.upsert_recipient(conn, d.user_id, str(d.email), d.display_name)


async def on_subscription_activated(conn: asyncpg.Connection, event: SubscriptionActivated) -> None:
    d = event.data
    await _notify(conn, d.user_id, Template.SUBSCRIPTION_ACTIVATED, plan=str(d.plan_code),
                  period_end=d.period_end.strftime("%d %B %Y"))


async def on_subscription_payment_failed(conn: asyncpg.Connection, event: SubscriptionPaymentFailed) -> None:
    d = event.data
    await _notify(conn, d.user_id, Template.SUBSCRIPTION_PAYMENT_FAILED, plan=str(d.plan_code),
                  failure=templates.FAILURE_TEXT[str(d.reason)], advice=templates.RETRY_ADVICE[str(d.reason)])


async def on_subscription_cancelled(conn: asyncpg.Connection, event: SubscriptionCancelled) -> None:
    d = event.data
    await _notify(conn, d.user_id, Template.SUBSCRIPTION_CANCELLED, plan=str(d.plan_code))


async def on_payment_refunded(conn: asyncpg.Connection, event: PaymentRefunded) -> None:
    d = event.data
    await _notify(conn, d.user_id, Template.PAYMENT_REFUNDED, amount=f"{d.amount.amount} {d.amount.currency}")


async def deliver() -> None:
    """Фонова задача: відправка листів через ACL SMTP поза транзакцією БД, з повторами."""
    async with db.pool.acquire() as conn:
        pending = await repository.due(conn)
    for notification in pending:
        token = correlation_id.set(notification.correlation_id)
        try:
            try:
                await smtp_sender.send(notification.recipient, notification.subject, notification.body,
                                       str(notification.notification_id))
                notification.mark_sent()
                log.info("%s email sent to %s", notification.template, notification.recipient)
            except smtp_sender.SendFailed as exc:
                notification.mark_attempt_failed()
                log.warning("%s email to %s failed (attempt %d, %s): %s", notification.template,
                            notification.recipient, notification.attempts, notification.status, exc)
            async with db.pool.acquire() as conn:
                await repository.save(conn, notification)
        finally:
            correlation_id.reset(token)


async def of_user(user_id: uuid.UUID) -> list[Notification]:
    async with db.pool.acquire() as conn:
        return await repository.of_user(conn, user_id)

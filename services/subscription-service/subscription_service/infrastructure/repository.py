"""Сховище підписок і SAGA у subscription_db."""
import uuid

import asyncpg
from cinema_common.generated.events import SubscriptionFailureReason

from ..domain.saga import SubscriptionSaga
from ..domain.subscription import Subscription
from ..generated.models import PlanCode, SagaStatus, SagaStep, SubscriptionStatus

SCHEMA = """
CREATE TABLE IF NOT EXISTS subscriptions (
    subscription_id UUID PRIMARY KEY,
    user_id         UUID NOT NULL,
    plan_code       TEXT NOT NULL,
    price           NUMERIC(10, 2) NOT NULL,
    currency        TEXT NOT NULL,
    status          TEXT NOT NULL,
    period_start    TIMESTAMPTZ,
    period_end      TIMESTAMPTZ,
    failure_reason  TEXT,
    created_at      TIMESTAMPTZ NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL
);
-- Інваріант: не більше однієї незавершеної підписки на користувача
CREATE UNIQUE INDEX IF NOT EXISTS subscriptions_one_open ON subscriptions (user_id)
    WHERE status IN ('PENDING_PAYMENT', 'ACTIVE', 'PAST_DUE');
CREATE INDEX IF NOT EXISTS subscriptions_user ON subscriptions (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS sagas (
    saga_id         UUID PRIMARY KEY,
    subscription_id UUID NOT NULL UNIQUE REFERENCES subscriptions (subscription_id),
    status          TEXT NOT NULL,
    step            TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS sagas_waiting ON sagas (expires_at) WHERE status = 'STARTED';
"""

_SUB = ("subscription_id, user_id, plan_code, price, currency, status, period_start, period_end, failure_reason, "
        "created_at, updated_at")
_SAGA = "saga_id, subscription_id, status, step, idempotency_key, expires_at, created_at, updated_at"


class OpenSubscriptionExists(Exception):
    """Порушено частковий унікальний індекс subscriptions_one_open."""


def _subscription(row: asyncpg.Record) -> Subscription:
    reason = row["failure_reason"]
    return Subscription(**{**dict(row), "plan_code": PlanCode(row["plan_code"]),
                           "status": SubscriptionStatus(row["status"]),
                           "failure_reason": SubscriptionFailureReason(reason) if reason else None})


def _saga(row: asyncpg.Record) -> SubscriptionSaga:
    return SubscriptionSaga(**{**dict(row), "status": SagaStatus(row["status"]), "step": SagaStep(row["step"])})


async def add(conn: asyncpg.Connection, sub: Subscription, saga: SubscriptionSaga) -> None:
    try:
        await conn.execute(
            f"INSERT INTO subscriptions ({_SUB}) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)",
            sub.subscription_id, sub.user_id, str(sub.plan_code), sub.price, sub.currency, str(sub.status),
            sub.period_start, sub.period_end, None, sub.created_at, sub.updated_at)
    except asyncpg.UniqueViolationError as exc:
        raise OpenSubscriptionExists from exc
    await conn.execute(f"INSERT INTO sagas ({_SAGA}) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
                       saga.saga_id, saga.subscription_id, str(saga.status), str(saga.step), saga.idempotency_key,
                       saga.expires_at, saga.created_at, saga.updated_at)


async def save(conn: asyncpg.Connection, sub: Subscription, saga: SubscriptionSaga) -> None:
    await conn.execute(
        "UPDATE subscriptions SET status = $2, period_start = $3, period_end = $4, failure_reason = $5, "
        "updated_at = $6 WHERE subscription_id = $1", sub.subscription_id, str(sub.status), sub.period_start,
        sub.period_end, sub.failure_reason and str(sub.failure_reason), sub.updated_at)
    await conn.execute("UPDATE sagas SET status = $2, step = $3, updated_at = $4 WHERE saga_id = $1",
                       saga.saga_id, str(saga.status), str(saga.step), saga.updated_at)


async def by_saga(conn: asyncpg.Connection, saga_id: uuid.UUID,
                  *, for_update: bool = True) -> tuple[Subscription, SubscriptionSaga] | None:
    """Підписка і її SAGA (за замовчуванням - під блокуванням рядків)."""
    lock = " FOR UPDATE" if for_update else ""
    saga = await conn.fetchrow(f"SELECT {_SAGA} FROM sagas WHERE saga_id = $1{lock}", saga_id)
    if saga is None:
        return None
    sub = await conn.fetchrow(f"SELECT {_SUB} FROM subscriptions WHERE subscription_id = $1{lock}",
                              saga["subscription_id"])
    return _subscription(sub), _saga(saga)


async def expired_sagas(conn: asyncpg.Connection, limit: int = 20) -> list[uuid.UUID]:
    rows = await conn.fetch("SELECT saga_id FROM sagas WHERE status = 'STARTED' AND expires_at < now() "
                            "ORDER BY expires_at LIMIT $1", limit)
    return [r["saga_id"] for r in rows]


async def latest_saga_id(conn: asyncpg.Connection, user_id: uuid.UUID) -> uuid.UUID | None:
    """SAGA останньої підписки користувача."""
    return await conn.fetchval("SELECT g.saga_id FROM subscriptions s JOIN sagas g USING (subscription_id) "
                               "WHERE s.user_id = $1 ORDER BY s.created_at DESC LIMIT 1", user_id)


async def saga_id_of(conn: asyncpg.Connection, user_id: uuid.UUID, subscription_id: uuid.UUID) -> uuid.UUID | None:
    """SAGA підписки, якщо вона належить користувачу."""
    return await conn.fetchval("SELECT g.saga_id FROM subscriptions s JOIN sagas g USING (subscription_id) "
                               "WHERE s.subscription_id = $1 AND s.user_id = $2", subscription_id, user_id)

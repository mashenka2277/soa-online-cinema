"""Сховище платежів у billing_db."""
import uuid

import asyncpg
from cinema_common.generated.events import PaymentFailureReason

from ..domain.payment import Payment
from ..generated.models import PaymentStatus

SCHEMA = """
CREATE TABLE IF NOT EXISTS payments (
    payment_id         UUID PRIMARY KEY,
    saga_id            UUID NOT NULL,
    subscription_id    UUID NOT NULL,
    user_id            UUID NOT NULL,
    amount             NUMERIC(10, 2) NOT NULL,
    currency           TEXT NOT NULL,
    card_token         TEXT NOT NULL,
    idempotency_key    TEXT NOT NULL UNIQUE,
    status             TEXT NOT NULL,
    failure_reason     TEXT,
    provider_charge_id TEXT,
    refund_requested   BOOLEAN NOT NULL,
    created_at         TIMESTAMPTZ NOT NULL,
    updated_at         TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS payments_user ON payments (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS payments_open ON payments (created_at)
    WHERE status = 'PENDING' OR (status = 'SUCCEEDED' AND refund_requested);
"""

_COLUMNS = ("payment_id, saga_id, subscription_id, user_id, amount, currency, card_token, idempotency_key, status, "
            "failure_reason, provider_charge_id, refund_requested, created_at, updated_at")


def _payment(row: asyncpg.Record) -> Payment:
    reason = row["failure_reason"]
    return Payment(**{**dict(row), "status": PaymentStatus(row["status"]),
                      "failure_reason": PaymentFailureReason(reason) if reason else None})


async def add(conn: asyncpg.Connection, p: Payment) -> bool:
    """False, якщо платіж з таким ключем ідемпотентності вже є."""
    status = await conn.execute(
        f"INSERT INTO payments ({_COLUMNS}) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14) "
        "ON CONFLICT (idempotency_key) DO NOTHING",
        p.payment_id, p.saga_id, p.subscription_id, p.user_id, p.amount, p.currency, p.card_token, p.idempotency_key,
        str(p.status), None, None, p.refund_requested, p.created_at, p.updated_at)
    return status == "INSERT 0 1"


async def save(conn: asyncpg.Connection, p: Payment) -> None:
    await conn.execute(
        "UPDATE payments SET status = $2, failure_reason = $3, provider_charge_id = $4, refund_requested = $5, "
        "updated_at = $6 WHERE payment_id = $1",
        p.payment_id, str(p.status), p.failure_reason and str(p.failure_reason), p.provider_charge_id,
        p.refund_requested, p.updated_at)


async def get(conn: asyncpg.Connection, payment_id: uuid.UUID) -> Payment | None:
    row = await conn.fetchrow(f"SELECT {_COLUMNS} FROM payments WHERE payment_id = $1 FOR UPDATE", payment_id)
    return _payment(row) if row else None


async def by_key(conn: asyncpg.Connection, idempotency_key: str) -> Payment | None:
    row = await conn.fetchrow(f"SELECT {_COLUMNS} FROM payments WHERE idempotency_key = $1 FOR UPDATE",
                              idempotency_key)
    return _payment(row) if row else None


async def open_payments(conn: asyncpg.Connection, limit: int = 20) -> list[Payment]:
    """Платежі, що чекають на провайдера: списання або повернення."""
    rows = await conn.fetch(
        f"SELECT {_COLUMNS} FROM payments WHERE status = 'PENDING' OR (status = 'SUCCEEDED' AND refund_requested) "
        "ORDER BY created_at LIMIT $1", limit)
    return [_payment(r) for r in rows]


async def of_user(conn: asyncpg.Connection, user_id: uuid.UUID) -> list[Payment]:
    rows = await conn.fetch(f"SELECT {_COLUMNS} FROM payments WHERE user_id = $1 ORDER BY created_at DESC", user_id)
    return [_payment(r) for r in rows]

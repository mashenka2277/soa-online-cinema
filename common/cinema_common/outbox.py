"""Transactional outbox: повідомлення пишеться в тій самій транзакції, що й зміна стану."""
import asyncio
import logging
import uuid
from datetime import UTC, datetime

import asyncpg
from pydantic import BaseModel

from . import config, db
from .generated.events import CinemaMessage
from .logs import correlation_id
from .messaging import broker

log = logging.getLogger("outbox")

SCHEMA = """
CREATE TABLE IF NOT EXISTS outbox (
    id           BIGSERIAL PRIMARY KEY,
    message_id   UUID NOT NULL UNIQUE,
    type         TEXT NOT NULL,
    envelope     JSONB NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS outbox_pending ON outbox (id) WHERE published_at IS NULL;
"""


async def add(conn: asyncpg.Connection, message_type: str, data: BaseModel | dict,
              correlation: str | None = None) -> uuid.UUID:
    """Подія чи команда в outbox у поточній транзакції."""
    message_id = uuid.uuid4()
    envelope = {
        "message_id": str(message_id),
        "type": message_type,
        "source": config.SERVICE_NAME,
        "occurred_at": datetime.now(UTC).isoformat(),
        "correlation_id": correlation or correlation_id.get(),
        "data": data.model_dump(mode="json") if isinstance(data, BaseModel) else data,
    }
    CinemaMessage.model_validate(envelope)  # повідомлення не за контрактом AsyncAPI не публікується
    await conn.execute("INSERT INTO outbox (message_id, type, envelope) VALUES ($1, $2, $3)",
                       message_id, message_type, envelope)
    return message_id


async def relay(interval: float = 0.5) -> None:
    """Фонова пересилка з outbox у RabbitMQ (at-least-once)."""
    while True:
        try:
            sent = await _publish_batch()
        except Exception as exc:  # noqa: BLE001 - relay не зупиняється
            log.warning("outbox relay paused: %r", exc)
            sent = 0
            await asyncio.sleep(2)
        if not sent:
            await asyncio.sleep(interval)


async def _publish_batch(limit: int = 100) -> int:
    # SKIP LOCKED: репліки не публікують один рядок двічі
    async with db.transaction() as conn:
        rows = await conn.fetch(
            "SELECT id, envelope FROM outbox WHERE published_at IS NULL ORDER BY id LIMIT $1 FOR UPDATE SKIP LOCKED",
            limit)
        for row in rows:
            token = correlation_id.set(row["envelope"].get("correlation_id"))  # ланцюжок у логах
            try:
                await asyncio.wait_for(broker.publish(row["envelope"]), timeout=5)
            finally:
                correlation_id.reset(token)
            await conn.execute("UPDATE outbox SET published_at = now() WHERE id = $1", row["id"])
    return len(rows)

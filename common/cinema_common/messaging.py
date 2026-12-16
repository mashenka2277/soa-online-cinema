"""RabbitMQ: події (topic), команди (direct), ідемпотентні консьюмери, повтори й DLQ."""
import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping

import aio_pika
import asyncpg
from aio_pika.abc import AbstractIncomingMessage, AbstractQueue
from pydantic import ValidationError

from . import config, db
from .generated.events import CinemaMessage, Envelope
from .logs import correlation_id

EVENTS = "cinema.events"      # подія: усім підписникам
COMMANDS = "cinema.commands"  # команда: рівно одному виконавцю
DLX = "cinema.dlx"
COMMAND_TYPES = frozenset({"billing.charge", "billing.refund"})  # команди з AsyncAPI
MAX_ATTEMPTS = 3
RETRY_DELAY = 2  # с

log = logging.getLogger("messaging")

# Inbox: оброблені повідомлення (ідемпотентність консьюмера)
SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_messages (
    message_id   UUID PRIMARY KEY,
    type         TEXT NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""

Handler = Callable[[asyncpg.Connection, Envelope], Awaitable[None]]


def exchange_for(message_type: str) -> str:
    return COMMANDS if message_type in COMMAND_TYPES else EVENTS


class Broker:
    def __init__(self) -> None:
        self.connection: aio_pika.abc.AbstractRobustConnection | None = None
        self.channel: aio_pika.abc.AbstractChannel | None = None
        self.exchanges: dict[str, aio_pika.abc.AbstractExchange] = {}

    async def connect(self) -> None:
        # Повтори, поки RabbitMQ стартує
        for _ in range(60):
            try:
                self.connection = await aio_pika.connect_robust(config.RABBITMQ_URL)
                break
            except (OSError, aio_pika.exceptions.AMQPError):
                await asyncio.sleep(2)
        else:
            raise RuntimeError("RabbitMQ is unavailable")

        self.channel = await self.connection.channel()  # publisher confirms увімкнені
        await self.channel.set_qos(prefetch_count=10)
        for name, kind in ((EVENTS, aio_pika.ExchangeType.TOPIC), (COMMANDS, aio_pika.ExchangeType.DIRECT),
                           (DLX, aio_pika.ExchangeType.DIRECT)):
            self.exchanges[name] = await self.channel.declare_exchange(name, kind, durable=True)

    async def close(self) -> None:
        if self.connection:
            await self.connection.close()

    async def publish(self, envelope: dict) -> None:
        """Конверт у свій exchange; routing key = тип."""
        message = aio_pika.Message(
            body=json.dumps(envelope).encode(),
            content_type="application/json",
            message_id=envelope["message_id"],
            correlation_id=envelope.get("correlation_id"),
            type=envelope["type"],
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await self.exchanges[exchange_for(envelope["type"])].publish(message, routing_key=envelope["type"])
        log.info("published %s", envelope["type"], extra={"message_id": envelope["message_id"]})

    async def subscribe(self, queue_name: str, handlers: Mapping[str, Handler]) -> None:
        """Черга сервісу, прив'язана до типів повідомлень, для яких є обробники."""
        queue = await self._declare(queue_name)
        for message_type in handlers:
            await queue.bind(self.exchanges[exchange_for(message_type)], routing_key=message_type)
        await queue.consume(self._consumer(queue_name, dict(handlers)))

    async def _declare(self, queue_name: str) -> AbstractQueue:
        # DLQ для повідомлень після вичерпання спроб
        dlq = await self.channel.declare_queue(f"{queue_name}.dlq", durable=True)
        await dlq.bind(self.exchanges[DLX], routing_key=queue_name)
        return await self.channel.declare_queue(queue_name, durable=True, arguments={
            "x-dead-letter-exchange": DLX,
            "x-dead-letter-routing-key": queue_name,
        })

    def _consumer(self, queue_name: str, handlers: dict[str, Handler]):
        async def on_message(message: AbstractIncomingMessage) -> None:
            fields = {"queue": queue_name, "message_id": message.message_id, "event_type": message.type}
            # Конверт за контрактом AsyncAPI; невалідний повторювати марно - одразу в DLQ
            try:
                parsed = CinemaMessage.model_validate_json(message.body).root
                handler = handlers[parsed.type]
            except (ValidationError, KeyError) as exc:
                reason = str(exc).splitlines()[0] if isinstance(exc, ValidationError) else f"no handler for {exc}"
                log.error("invalid message moved to %s.dlq: %s", queue_name, reason, extra=fields)
                await message.reject(requeue=False)
                return

            attempt = _attempt(message, queue_name)
            token = correlation_id.set(parsed.correlation_id or str(parsed.message_id))
            try:
                log.info("received %s (attempt %d)", parsed.type, attempt, extra=fields)
                await _handle_once(parsed, handler)
                await message.ack()
            except Exception as exc:  # noqa: BLE001 - будь-яка помилка обробника -> повтор
                if attempt < MAX_ATTEMPTS:
                    log.warning("processing failed (attempt %d/%d): %r, retrying",
                                attempt, MAX_ATTEMPTS, exc, extra=fields)
                    await asyncio.sleep(RETRY_DELAY)
                    await self._requeue(message, queue_name, attempt + 1)
                    await message.ack()
                else:
                    log.error("processing failed (attempt %d/%d): %r, moved to %s.dlq",
                              attempt, MAX_ATTEMPTS, exc, queue_name, extra=fields)
                    await message.reject(requeue=False)
            finally:
                correlation_id.reset(token)

        return on_message

    async def _requeue(self, message: AbstractIncomingMessage, queue_name: str, attempt: int) -> None:
        """Повтор у ту саму чергу з лічильником спроб."""
        retry = aio_pika.Message(
            body=message.body,
            content_type=message.content_type,
            message_id=message.message_id,
            correlation_id=message.correlation_id,
            type=message.type,
            headers={"x-attempt": attempt, "x-queue": queue_name},
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await self.channel.default_exchange.publish(retry, routing_key=queue_name)


def _attempt(message: AbstractIncomingMessage, queue_name: str) -> int:
    headers = message.headers or {}
    source = headers.get("x-queue")
    if isinstance(source, bytes):
        source = source.decode()
    return int(headers.get("x-attempt", 1)) if source == queue_name else 1


async def _handle_once(message: Envelope, handler: Handler) -> None:
    """Обробник і запис в inbox в одній транзакції: дубль пропускається."""
    async with db.transaction() as conn:
        is_new = await conn.fetchval(
            "INSERT INTO processed_messages (message_id, type) VALUES ($1, $2) ON CONFLICT DO NOTHING RETURNING true",
            message.message_id, message.type)
        if not is_new:
            log.info("duplicate %s skipped", message.message_id)
            return
        await handler(conn, message)


broker = Broker()

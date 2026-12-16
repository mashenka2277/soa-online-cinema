"""Сховище notification_db: журнал листів і read model одержувачів."""
import uuid

import asyncpg

from ..domain.notification import Notification
from ..generated.models import Channel, NotificationStatus, Template

SCHEMA = """
CREATE TABLE IF NOT EXISTS notifications (
    notification_id UUID PRIMARY KEY,
    user_id         UUID NOT NULL,
    channel         TEXT NOT NULL,
    recipient       TEXT NOT NULL,
    template        TEXT NOT NULL,
    subject         TEXT NOT NULL,
    body            TEXT NOT NULL,
    status          TEXT NOT NULL,
    attempts        INT NOT NULL,
    correlation_id  TEXT,
    next_attempt_at TIMESTAMPTZ NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL,
    sent_at         TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS notifications_user ON notifications (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS notifications_pending ON notifications (next_attempt_at) WHERE status = 'PENDING';

-- Read model одержувачів (profile.created / profile.updated)
CREATE TABLE IF NOT EXISTS recipients (
    user_id      UUID PRIMARY KEY,
    email        TEXT NOT NULL,
    display_name TEXT NOT NULL
);
"""

_COLUMNS = ("notification_id, user_id, channel, recipient, template, subject, body, status, attempts, "
            "correlation_id, next_attempt_at, created_at, sent_at")


def _from_row(row: asyncpg.Record) -> Notification:
    return Notification(**{**dict(row), "channel": Channel(row["channel"]), "template": Template(row["template"]),
                           "status": NotificationStatus(row["status"])})


async def add(conn: asyncpg.Connection, n: Notification) -> None:
    await conn.execute(
        f"INSERT INTO notifications ({_COLUMNS}) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)",
        n.notification_id, n.user_id, str(n.channel), n.recipient, str(n.template), n.subject, n.body,
        str(n.status), n.attempts, n.correlation_id, n.next_attempt_at, n.created_at, n.sent_at)


async def save(conn: asyncpg.Connection, n: Notification) -> None:
    await conn.execute("UPDATE notifications SET status = $2, attempts = $3, next_attempt_at = $4, sent_at = $5 "
                       "WHERE notification_id = $1",
                       n.notification_id, str(n.status), n.attempts, n.next_attempt_at, n.sent_at)


async def due(conn: asyncpg.Connection, limit: int = 20) -> list[Notification]:
    rows = await conn.fetch(f"SELECT {_COLUMNS} FROM notifications WHERE status = 'PENDING' "
                            "AND next_attempt_at <= now() ORDER BY next_attempt_at LIMIT $1", limit)
    return [_from_row(r) for r in rows]


async def of_user(conn: asyncpg.Connection, user_id: uuid.UUID) -> list[Notification]:
    rows = await conn.fetch(f"SELECT {_COLUMNS} FROM notifications WHERE user_id = $1 ORDER BY created_at DESC",
                            user_id)
    return [_from_row(r) for r in rows]


async def upsert_recipient(conn: asyncpg.Connection, user_id: uuid.UUID, email: str, display_name: str) -> None:
    await conn.execute(
        "INSERT INTO recipients (user_id, email, display_name) VALUES ($1, $2, $3) "
        "ON CONFLICT (user_id) DO UPDATE SET email = EXCLUDED.email, display_name = EXCLUDED.display_name",
        user_id, email, display_name)


async def recipient(conn: asyncpg.Connection, user_id: uuid.UUID) -> asyncpg.Record | None:
    return await conn.fetchrow("SELECT email, display_name FROM recipients WHERE user_id = $1", user_id)

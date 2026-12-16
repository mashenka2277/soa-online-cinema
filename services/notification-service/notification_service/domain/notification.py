"""Агрегат Notification: PENDING -> SENT | FAILED (після MAX_ATTEMPTS невдалих спроб)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ..generated.models import Channel, NotificationStatus, Template

MAX_ATTEMPTS = 5
RETRY_AFTER = timedelta(seconds=5)


class InvalidTransition(ValueError):
    """Лист уже відправлено або відмовлено."""


@dataclass
class Notification:
    notification_id: uuid.UUID
    user_id: uuid.UUID
    channel: Channel
    recipient: str
    template: Template
    subject: str
    body: str
    status: NotificationStatus
    attempts: int
    correlation_id: str | None
    next_attempt_at: datetime
    created_at: datetime
    sent_at: datetime | None

    @classmethod
    def create(cls, user_id: uuid.UUID, recipient: str, template: Template, subject: str, body: str,
               correlation_id: str | None) -> Notification:
        now = datetime.now(UTC)
        return cls(uuid.uuid4(), user_id, Channel.EMAIL, recipient, template, subject, body,
                   NotificationStatus.PENDING, 0, correlation_id, now, now, None)

    def _check_pending(self) -> None:
        if self.status != NotificationStatus.PENDING:
            raise InvalidTransition(f"notification is {self.status}")

    def mark_sent(self) -> None:
        self._check_pending()
        self.attempts += 1
        self.status = NotificationStatus.SENT
        self.sent_at = datetime.now(UTC)

    def mark_attempt_failed(self) -> None:
        """Невдала спроба: повтор через RETRY_AFTER, після MAX_ATTEMPTS - FAILED."""
        self._check_pending()
        self.attempts += 1
        if self.attempts >= MAX_ATTEMPTS:
            self.status = NotificationStatus.FAILED
        else:
            self.next_attempt_at = datetime.now(UTC) + RETRY_AFTER

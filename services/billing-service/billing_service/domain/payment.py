"""Агрегат Payment: PENDING -> SUCCEEDED | FAILED, SUCCEEDED -> REFUNDED."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from cinema_common.generated.events import PaymentFailureReason

from ..generated.models import PaymentStatus


class InvalidTransition(ValueError):
    """Недопустимий перехід стану платежу."""


@dataclass
class Payment:
    payment_id: uuid.UUID
    saga_id: uuid.UUID
    subscription_id: uuid.UUID
    user_id: uuid.UUID
    amount: Decimal
    currency: str
    card_token: str
    idempotency_key: str  # subscription_id:period_start
    status: PaymentStatus
    failure_reason: PaymentFailureReason | None
    provider_charge_id: str | None
    refund_requested: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def start(cls, saga_id: uuid.UUID, subscription_id: uuid.UUID, user_id: uuid.UUID, amount: Decimal,
              currency: str, card_token: str, idempotency_key: str) -> Payment:
        now = datetime.now(UTC)
        return cls(uuid.uuid4(), saga_id, subscription_id, user_id, amount, currency, card_token, idempotency_key,
                   PaymentStatus.PENDING, None, None, False, now, now)

    def succeed(self, provider_charge_id: str) -> None:
        self._move(PaymentStatus.PENDING, PaymentStatus.SUCCEEDED)
        self.provider_charge_id = provider_charge_id

    def fail(self, reason: PaymentFailureReason) -> None:
        self._move(PaymentStatus.PENDING, PaymentStatus.FAILED)
        self.failure_reason = reason

    def request_refund(self) -> bool:
        """Компенсація SAGA; True, якщо повернення ще треба виконати."""
        if self.status in (PaymentStatus.FAILED, PaymentStatus.REFUNDED) or self.refund_requested:
            return False  # гроші не списано або вже повернено
        self.refund_requested = True
        self.updated_at = datetime.now(UTC)
        return True

    def refund(self) -> None:
        if not self.refund_requested:
            raise InvalidTransition("refund was not requested")
        self._move(PaymentStatus.SUCCEEDED, PaymentStatus.REFUNDED)

    def _move(self, expected: PaymentStatus, target: PaymentStatus) -> None:
        if self.status != expected:
            raise InvalidTransition(f"{self.status} -> {target} is not allowed")
        self.status = target
        self.updated_at = datetime.now(UTC)

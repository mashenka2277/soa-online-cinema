"""Агрегат Subscription: стани змінюються лише методами агрегату."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from cinema_common.generated.events import SubscriptionFailureReason

from ..generated.models import PlanCode, SubscriptionStatus
from .plan import CURRENCY, PLANS

S = SubscriptionStatus
OPEN_STATUSES = (S.PENDING_PAYMENT, S.ACTIVE, S.PAST_DUE)  # не більше однієї на користувача


class InvalidTransition(ValueError):
    """Недопустимий перехід стану підписки."""


@dataclass
class Subscription:
    subscription_id: uuid.UUID
    user_id: uuid.UUID
    plan_code: PlanCode
    price: Decimal
    currency: str
    status: SubscriptionStatus
    period_start: datetime | None
    period_end: datetime | None
    failure_reason: SubscriptionFailureReason | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def request(cls, user_id: uuid.UUID, plan_code: PlanCode) -> Subscription:
        now = datetime.now(UTC)
        return cls(uuid.uuid4(), user_id, plan_code, PLANS[plan_code].price, CURRENCY, S.PENDING_PAYMENT,
                   None, None, None, now, now)

    def activate(self, period: timedelta) -> None:
        self._move((S.PENDING_PAYMENT,), S.ACTIVE)
        self.period_start = self.updated_at
        self.period_end = self.period_start + period

    def fail_payment(self, reason: SubscriptionFailureReason) -> None:
        self._move((S.PENDING_PAYMENT,), S.PAYMENT_FAILED)
        self.failure_reason = reason

    def cancel(self) -> None:
        self._move((S.ACTIVE, S.PAST_DUE), S.CANCELLED)

    def _move(self, allowed: tuple[SubscriptionStatus, ...], target: SubscriptionStatus) -> None:
        if self.status not in allowed:
            raise InvalidTransition(f"Cannot move subscription from {self.status} to {target}")
        self.status = target
        self.updated_at = datetime.now(UTC)

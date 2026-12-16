"""Агрегат SubscriptionSaga: стан оркестрованої SAGA оформлення підписки."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ..generated.models import SagaStatus, SagaStep


@dataclass
class SubscriptionSaga:
    saga_id: uuid.UUID
    subscription_id: uuid.UUID
    status: SagaStatus
    step: SagaStep
    idempotency_key: str  # subscription_id:period_start - ключ списання в billing
    expires_at: datetime  # дедлайн відповіді billing
    created_at: datetime
    updated_at: datetime

    @classmethod
    def start(cls, subscription_id: uuid.UUID, requested_at: datetime, timeout: timedelta) -> SubscriptionSaga:
        now = datetime.now(UTC)
        return cls(uuid.uuid4(), subscription_id, SagaStatus.STARTED, SagaStep.CHARGE,
                   f"{subscription_id}:{requested_at.isoformat()}", now + timeout, now, now)

    @property
    def waiting_for_payment(self) -> bool:
        return self.status == SagaStatus.STARTED

    def complete(self) -> None:
        """Оплата пройшла: підписку активовано."""
        self._set(SagaStatus.COMPLETED, SagaStep.DONE)

    def compensate(self) -> None:
        """Оплата відхилена: списання не було, повертати нічого."""
        self._set(SagaStatus.COMPENSATED, SagaStep.DONE)

    def time_out(self) -> None:
        """Відповіді немає: компенсуюча команда billing.refund на випадок пізнього списання."""
        self._set(SagaStatus.COMPENSATED, SagaStep.REFUND)

    def close_refund(self) -> None:
        """Пізня відповідь billing після таймауту: повернення виконано або не знадобилося."""
        if self.step == SagaStep.REFUND:
            self.step = SagaStep.DONE
            self.updated_at = datetime.now(UTC)

    def _set(self, status: SagaStatus, step: SagaStep) -> None:
        if not self.waiting_for_payment:
            raise ValueError(f"Saga {self.saga_id} is already {self.status}")
        self.status, self.step, self.updated_at = status, step, datetime.now(UTC)

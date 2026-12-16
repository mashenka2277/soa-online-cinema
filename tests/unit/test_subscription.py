"""Підписки: плани, машина станів Subscription, SAGA."""
import uuid
from datetime import timedelta

import pytest
from cinema_common.generated.events import SubscriptionFailureReason
from subscription_service.domain.plan import PLANS
from subscription_service.domain.saga import SubscriptionSaga
from subscription_service.domain.subscription import InvalidTransition, Subscription
from subscription_service.generated.models import PlanCode, SagaStatus, SagaStep, SubscriptionStatus

S = SubscriptionStatus


def test_plans_prices_and_tiers():
    assert {p.code: str(p.price) for p in PLANS.values()} == {"basic": "149.00", "standard": "249.00",
                                                              "premium": "349.00"}
    assert PLANS[PlanCode.STANDARD].tiers == ["basic", "standard"]
    assert PLANS[PlanCode.PREMIUM].tier == "premium"


def test_request_is_pending_with_plan_price():
    sub = Subscription.request(uuid.uuid4(), PlanCode.STANDARD)
    assert sub.status == S.PENDING_PAYMENT and str(sub.price) == "249.00" and sub.currency == "UAH"


def test_activate_sets_period():
    sub = Subscription.request(uuid.uuid4(), PlanCode.BASIC)
    sub.activate(timedelta(days=30))
    assert sub.status == S.ACTIVE and sub.period_end - sub.period_start == timedelta(days=30)


def test_fail_payment_keeps_reason():
    sub = Subscription.request(uuid.uuid4(), PlanCode.BASIC)
    sub.fail_payment(SubscriptionFailureReason.TIMEOUT)
    assert sub.status == S.PAYMENT_FAILED and sub.failure_reason == "timeout"


def test_cancel_active():
    sub = Subscription.request(uuid.uuid4(), PlanCode.BASIC)
    sub.activate(timedelta(days=30))
    sub.cancel()
    assert sub.status == S.CANCELLED


@pytest.mark.parametrize("prepare, action", [
    (lambda s: None, lambda s: s.cancel()),  # PENDING_PAYMENT не скасовується
    (lambda s: s.activate(timedelta(days=1)), lambda s: s.activate(timedelta(days=1))),
    (lambda s: s.fail_payment(SubscriptionFailureReason.CARD_DECLINED), lambda s: s.activate(timedelta(days=1))),
    (lambda s: (s.activate(timedelta(days=1)), s.cancel()), lambda s: s.cancel()),
])
def test_invalid_transitions(prepare, action):
    sub = Subscription.request(uuid.uuid4(), PlanCode.BASIC)
    prepare(sub)
    with pytest.raises(InvalidTransition):
        action(sub)


def test_saga_start_sets_deadline_and_idempotency_key():
    sub_id = uuid.uuid4()
    sub = Subscription.request(uuid.uuid4(), PlanCode.BASIC)
    saga = SubscriptionSaga.start(sub_id, sub.created_at, timedelta(seconds=20))
    assert saga.status == SagaStatus.STARTED and saga.step == SagaStep.CHARGE
    assert saga.idempotency_key == f"{sub_id}:{sub.created_at.isoformat()}"
    assert timedelta(seconds=19) < saga.expires_at - saga.created_at <= timedelta(seconds=20)


@pytest.mark.parametrize("finish, status, step", [
    ("complete", SagaStatus.COMPLETED, SagaStep.DONE),
    ("compensate", SagaStatus.COMPENSATED, SagaStep.DONE),
    ("time_out", SagaStatus.COMPENSATED, SagaStep.REFUND),
])
def test_saga_outcomes(finish, status, step):
    saga = SubscriptionSaga.start(uuid.uuid4(), Subscription.request(uuid.uuid4(), PlanCode.BASIC).created_at,
                                  timedelta(seconds=20))
    getattr(saga, finish)()
    assert (saga.status, saga.step) == (status, step)
    assert not saga.waiting_for_payment


def test_saga_late_answer_after_timeout():
    saga = SubscriptionSaga.start(uuid.uuid4(), Subscription.request(uuid.uuid4(), PlanCode.BASIC).created_at,
                                  timedelta(seconds=20))
    saga.time_out()
    with pytest.raises(ValueError):
        saga.complete()  # пізній payment.succeeded не активує підписку
    saga.close_refund()
    assert (saga.status, saga.step) == (SagaStatus.COMPENSATED, SagaStep.DONE)

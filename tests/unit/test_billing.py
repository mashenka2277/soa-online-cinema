"""Оплата: машина станів Payment і переклад відповідей провайдера в ACL."""
import uuid
from decimal import Decimal
from functools import partial

import httpx
import pytest
from billing_service.domain.payment import InvalidTransition, Payment
from billing_service.generated.models import PaymentStatus
from billing_service.infrastructure import provider_acl
from cinema_common.generated.events import PaymentFailureReason


def payment() -> Payment:
    return Payment.start(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), Decimal("249.00"), "UAH", "tok_visa_ok", "key")


def test_succeed_then_refund():
    p = payment()
    p.succeed("ch_1")
    assert p.request_refund() is True
    assert p.request_refund() is False  # повторний запит нічого не додає
    p.refund()
    assert p.status == PaymentStatus.REFUNDED


def test_refund_of_failed_payment_is_not_needed():
    p = payment()
    p.fail(PaymentFailureReason.CARD_DECLINED)
    assert p.request_refund() is False and p.failure_reason == "card_declined"


def test_refund_requested_while_pending_waits_for_charge():
    p = payment()
    assert p.request_refund() is True  # таймаут SAGA: гроші можуть списатися пізніше
    with pytest.raises(InvalidTransition):
        p.refund()  # ще не списано
    p.succeed("ch_late")
    p.refund()
    assert p.status == PaymentStatus.REFUNDED


@pytest.mark.parametrize("action", [lambda p: p.refund(), lambda p: (p.succeed("a"), p.succeed("b")),
                                    lambda p: (p.fail(PaymentFailureReason.CARD_DECLINED), p.succeed("a"))])
def test_invalid_transitions(action):
    with pytest.raises(InvalidTransition):
        action(payment())


# ACL: відповідь провайдера -> результат у термінах домену

@pytest.fixture
def provider(monkeypatch):
    """Підміна HTTP-транспорту провайдера; повертає список отриманих запитів."""
    calls, answer = [], {}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if isinstance(answer.get("response"), Exception):
            raise answer["response"]
        return answer["response"]

    monkeypatch.setattr(provider_acl.httpx, "AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(handler)))
    return calls, answer


async def charge():
    return await provider_acl.charge(uuid.uuid4(), Decimal("249.00"), "UAH", "tok", "sub:2026")


async def test_acl_request_uses_minor_units(provider):
    calls, answer = provider
    answer["response"] = httpx.Response(200, json={"id": "ch_1", "status": "approved"})
    result = await charge()
    body = calls[0].read().decode()
    assert '"amount_minor":24900' in body.replace(" ", "") and '"idempotency_key":"sub:2026"' in body.replace(" ", "")
    assert result == provider_acl.ChargeResult(succeeded=True, charge_id="ch_1")


@pytest.mark.parametrize("decline_code, reason", [
    ("insufficient_funds", PaymentFailureReason.INSUFFICIENT_FUNDS),
    ("do_not_honor", PaymentFailureReason.CARD_DECLINED),
    ("invalid_card", PaymentFailureReason.CARD_DECLINED),
])
async def test_acl_decline_codes(provider, decline_code, reason):
    provider[1]["response"] = httpx.Response(200, json={"id": "ch_2", "status": "declined",
                                                        "decline_code": decline_code})
    result = await charge()
    assert result.succeeded is False and result.reason == reason


@pytest.mark.parametrize("response", [
    httpx.Response(200, json={"id": "ch_3", "status": "processing"}),
    httpx.Response(503),
    httpx.ReadTimeout("slow"),
])
async def test_acl_unknown_outcome_stays_pending(provider, response):
    provider[1]["response"] = response
    assert await charge() == provider_acl.PENDING


async def test_acl_client_error_is_provider_error(provider):
    provider[1]["response"] = httpx.Response(409, json={"error": "idempotency_key reused"})
    result = await charge()
    assert result.succeeded is False and result.reason == PaymentFailureReason.PROVIDER_ERROR

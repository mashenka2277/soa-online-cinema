"""ACL платіжного провайдера: перекладає його API і коди на мову домену Оплати."""
import logging
import os
import uuid
from dataclasses import dataclass
from decimal import Decimal

import httpx
from cinema_common.generated.events import PaymentFailureReason

PROVIDER_URL = os.getenv("PAYMENT_PROVIDER_URL", "http://payment-provider:8000")
TIMEOUT = 5.0  # с; без відповіді результат невідомий, платіж лишається PENDING

log = logging.getLogger("provider")


@dataclass(frozen=True)
class ChargeResult:
    """Результат списання в термінах домену; None у полях - відповіді ще немає."""
    succeeded: bool | None
    charge_id: str | None = None
    reason: PaymentFailureReason | None = None


PENDING = ChargeResult(succeeded=None)


def _reason(decline_code: str | None) -> PaymentFailureReason:
    # Коди відмов провайдера -> причини домену
    if decline_code == "insufficient_funds":
        return PaymentFailureReason.INSUFFICIENT_FUNDS
    return PaymentFailureReason.CARD_DECLINED


def _cause(exc: httpx.TransportError) -> str:
    return f"timeout {TIMEOUT:.0f} s" if isinstance(exc, httpx.TimeoutException) else type(exc).__name__


async def charge(payment_id: uuid.UUID, amount: Decimal, currency: str, card_token: str,
                 idempotency_key: str) -> ChargeResult:
    body = {"amount_minor": int(amount * 100), "currency": currency, "source": card_token,
            "idempotency_key": idempotency_key, "description": "Online cinema subscription"}
    try:
        async with httpx.AsyncClient(base_url=PROVIDER_URL, timeout=TIMEOUT) as client:
            response = await client.post("/v1/charges", json=body)
    except httpx.TransportError as exc:
        log.warning("payment %s: no provider response (%s), will retry", payment_id, _cause(exc))
        return PENDING  # повтор з тим самим ключем не спише вдруге
    if response.status_code >= 500:
        log.warning("payment %s: provider error %d, will retry", payment_id, response.status_code)
        return PENDING
    if response.status_code != 200:
        log.error("payment %s rejected by provider: %d %s", payment_id, response.status_code, response.text)
        return ChargeResult(succeeded=False, reason=PaymentFailureReason.PROVIDER_ERROR)

    data = response.json()
    match data["status"]:
        case "approved":
            return ChargeResult(succeeded=True, charge_id=data["id"])
        case "declined":
            return ChargeResult(succeeded=False, charge_id=data["id"], reason=_reason(data.get("decline_code")))
        case _:
            return PENDING  # processing


async def refund(payment_id: uuid.UUID, charge_id: str) -> bool:
    """True, якщо провайдер повернув кошти."""
    try:
        async with httpx.AsyncClient(base_url=PROVIDER_URL, timeout=TIMEOUT) as client:
            response = await client.post("/v1/refunds", json={"charge_id": charge_id})
    except httpx.TransportError as exc:
        log.warning("refund of payment %s: no provider response (%s), will retry", payment_id, _cause(exc))
        return False
    if response.status_code != 200:
        log.error("refund of payment %s failed: %d %s", payment_id, response.status_code, response.text)
        return False
    return response.json()["status"] == "succeeded"

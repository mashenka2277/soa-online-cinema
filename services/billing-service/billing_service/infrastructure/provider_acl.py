"""ACL платіжного провайдера: перекладає його API і коди на мову домену Оплати."""
import logging
import os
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


async def charge(amount: Decimal, currency: str, card_token: str, idempotency_key: str) -> ChargeResult:
    body = {"amount_minor": int(amount * 100), "currency": currency, "source": card_token,
            "idempotency_key": idempotency_key, "description": "Online cinema subscription"}
    try:
        async with httpx.AsyncClient(base_url=PROVIDER_URL, timeout=TIMEOUT) as client:
            response = await client.post("/v1/charges", json=body)
    except httpx.TransportError as exc:
        log.warning("no provider response for %s: %r, will retry", idempotency_key, exc)
        return PENDING  # повтор з тим самим ключем не спише вдруге
    if response.status_code >= 500:
        log.warning("provider error %d for %s", response.status_code, idempotency_key)
        return PENDING
    if response.status_code != 200:
        log.error("provider rejected %s: %d %s", idempotency_key, response.status_code, response.text)
        return ChargeResult(succeeded=False, reason=PaymentFailureReason.PROVIDER_ERROR)

    data = response.json()
    match data["status"]:
        case "approved":
            return ChargeResult(succeeded=True, charge_id=data["id"])
        case "declined":
            return ChargeResult(succeeded=False, charge_id=data["id"], reason=_reason(data.get("decline_code")))
        case _:
            return PENDING  # processing


async def refund(charge_id: str) -> bool:
    """True, якщо провайдер повернув кошти."""
    try:
        async with httpx.AsyncClient(base_url=PROVIDER_URL, timeout=TIMEOUT) as client:
            response = await client.post("/v1/refunds", json={"charge_id": charge_id})
    except httpx.TransportError as exc:
        log.warning("no provider response for refund %s: %r, will retry", charge_id, exc)
        return False
    if response.status_code != 200:
        log.error("refund %s failed: %d %s", charge_id, response.status_code, response.text)
        return False
    return response.json()["status"] == "succeeded"

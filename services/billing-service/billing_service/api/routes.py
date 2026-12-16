"""REST API оплати за contracts/openapi/billing.yaml."""
import uuid
from typing import Annotated

from cinema_common.auth import Principal, require_scopes
from fastapi import APIRouter, Depends

from ..application import payments
from ..generated.models import Money, Payment, PaymentList

router = APIRouter(prefix="/api/billing")
Reader = Annotated[Principal, Depends(require_scopes("billing.read"))]


@router.get("/payments/me", tags=["payments"], operation_id="listMyPayments",
            summary="Payments of the authenticated user, newest first")
async def list_my_payments(owner: Reader) -> PaymentList:
    items = await payments.payments_of(uuid.UUID(owner.user_id))
    return PaymentList(items=[
        Payment(payment_id=p.payment_id, subscription_id=p.subscription_id,
                amount=Money(amount=f"{p.amount:.2f}", currency=p.currency), status=p.status,
                failure_reason=p.failure_reason, provider_charge_id=p.provider_charge_id,
                created_at=p.created_at, updated_at=p.updated_at)
        for p in items])

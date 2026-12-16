"""billing-service: точка входу."""
from cinema_common.app import create_app, periodic
from cinema_common.messaging import broker

from .api.routes import router
from .application import payments
from .infrastructure.repository import SCHEMA


async def subscribe() -> None:
    # Команди SAGA від subscription-service (point-to-point)
    await broker.subscribe("billing.commands", {"billing.charge": payments.on_charge,
                                                "billing.refund": payments.on_refund})


app = create_app(title="Billing Service", api_prefix="/api/billing", routers=[router], schema_sql=SCHEMA,
                 on_startup=subscribe, background=[periodic(payments.process_payments, 1)])

"""subscription-service: точка входу."""
from cinema_common.app import create_app, periodic
from cinema_common.messaging import broker

from .api.routes import router
from .application import orchestrator
from .infrastructure.repository import SCHEMA


async def subscribe() -> None:
    # Відповіді billing для оркестратора SAGA
    await broker.subscribe("subscription.q", {"payment.succeeded": orchestrator.on_payment_succeeded,
                                              "payment.failed": orchestrator.on_payment_failed,
                                              "payment.refunded": orchestrator.on_payment_refunded})


app = create_app(title="Subscription Service", api_prefix="/api/subscriptions", routers=[router],
                 schema_sql=SCHEMA, on_startup=subscribe, background=[periodic(orchestrator.check_timeouts, 1)])
